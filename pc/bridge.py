"""Мост между этим ПК и компьютером CC:Tweaked (программа agent).

  python bridge.py start              запустить мост и туннель, получить команду для игры
  python bridge.py serve              запустить только мост
  python bridge.py token              показать ключ для игрового компьютера
  python bridge.py status             кто подключён
  python bridge.py exec "return 1+1"  выполнить Lua-код в игре
  python bridge.py exec -f file.lua   выполнить код из файла

Два порта, оба слушают только 127.0.0.1:
  8765  для игрового компьютера; в туннель направлять ТОЛЬКО этот порт
  8766  для команд с этого ПК; в туннель его не направлять
У портов разные ключи: ключ из игры не даёт отправлять команды.
"""
import argparse
import hmac
import itertools
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOME = Path(os.environ.get("CC_BRIDGE_HOME", Path.home() / ".cc-bridge"))
AGENT_PORT = 8765
CONTROL_PORT = 8766
POLL_SECONDS = 20  # меньше, чем 30-секундный тайм-аут HTTP в CC:Tweaked
ONLINE_SECONDS = 40
MAX_BODY = 1_000_000
MAX_TIMEOUT = 600
CONNECT_URL = "https://raw.githubusercontent.com/kisilev-2024-wq/createcraft-cc/main/connect.lua"


def load_token(name):
    path = HOME / name
    if not path.exists():
        HOME.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32), encoding="ascii")
    return path.read_text(encoding="ascii").strip()


class State:
    def __init__(self):
        self.commands = queue.Queue()
        self.waiting = {}  # id -> [Event, ответ]
        self.ids = itertools.count(int(time.time()))
        self.busy = threading.Lock()  # команды выполняются по одной
        self.computer = None
        self.last_seen = 0.0
        self.running = False
        self.polls = itertools.count(1)
        self.newest_poll = 0

    def next_command(self, poll):
        """Ждёт команду. Старый запрос уступает новому и команду не забирает."""
        deadline = time.time() + POLL_SECONDS
        while time.time() < deadline and poll == self.newest_poll:
            try:
                return self.commands.get(timeout=0.2)
            except queue.Empty:
                pass
        return None

    def drop_commands(self):
        while True:
            try:
                self.commands.get_nowait()
            except queue.Empty:
                return

    def online(self):
        return self.running or time.time() - self.last_seen < ONLINE_SECONDS


STATE = State()


def log(text):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}"
    print(line, flush=True)
    with open(HOME / "bridge.log", "a", encoding="utf-8") as file:
        file.write(line + "\n")


class Handler(BaseHTTPRequestHandler):
    token = ""

    def log_message(self, *args):
        pass

    def reply(self, code, data):
        body = json.dumps(data).encode("ascii")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_request(self):
        """Возвращает тело запроса или None, если запрос отклонён."""
        given = self.headers.get("X-Token", "").encode("utf-8")
        if not hmac.compare_digest(given, self.token.encode("ascii")):
            self.reply(403, {"error": "forbidden"})
            return None
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 <= length <= MAX_BODY:
                raise ValueError
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            data = json.loads(raw or "{}")
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            self.reply(400, {"error": "bad request"})
            return None
        return data


class AgentHandler(Handler):
    def do_POST(self):
        data = self.read_request()
        if data is None:
            return
        if self.path == "/poll":
            if STATE.computer is None or not STATE.online():
                log(f"подключился компьютер id={data.get('id')}")
            STATE.computer = {"id": data.get("id"), "label": data.get("label")}
            STATE.last_seen = time.time()
            STATE.running = False
            STATE.newest_poll = poll = next(STATE.polls)
            command = STATE.next_command(poll)
            if command is None:
                self.reply(200, {})
            else:
                STATE.running = True
                self.reply(200, {"command": command})
            STATE.last_seen = time.time()
        elif self.path == "/result":
            STATE.running = False
            STATE.last_seen = time.time()
            slot = STATE.waiting.get(data.get("id"))
            if slot:
                slot[1] = data
                slot[0].set()
            self.reply(200, {})
        else:
            self.reply(404, {"error": "not found"})


class ControlHandler(Handler):
    def do_POST(self):
        data = self.read_request()
        if data is None:
            return
        if self.path == "/status":
            self.reply(200, {"online": STATE.online(), "computer": STATE.computer})
        elif self.path == "/exec":
            self.execute(data)
        else:
            self.reply(404, {"error": "not found"})

    def execute(self, data):
        if not STATE.online():
            self.reply(200, {"error": "компьютер не подключён"})
            return
        if not STATE.busy.acquire(blocking=False):
            self.reply(200, {"error": "выполняется другая команда"})
            return
        command_id = next(STATE.ids)
        try:
            try:
                timeout = min(max(int(data.get("timeout", 30)), 1), MAX_TIMEOUT)
            except (TypeError, ValueError):
                self.reply(200, {"error": "тайм-аут должен быть числом"})
                return
            code = str(data.get("code", ""))
            slot = [threading.Event(), None]
            STATE.waiting[command_id] = slot
            log(f"команда {command_id}: {code[:500]!r}")
            STATE.commands.put({"id": command_id, "code": code, "timeout": timeout})
            if slot[0].wait(timeout + POLL_SECONDS + 10):
                log(f"ответ {command_id}: ok={slot[1].get('ok')}")
                self.reply(200, slot[1])
            else:
                # не оставлять команду в очереди, чтобы она не выполнилась позже
                STATE.drop_commands()
                STATE.running = False
                self.reply(200, {"error": "компьютер не ответил вовремя"})
        finally:
            STATE.waiting.pop(command_id, None)
            STATE.busy.release()


class Server(ThreadingHTTPServer):
    # в Windows повторное использование адреса позволило бы запустить два моста
    allow_reuse_address = os.name != "nt"
    daemon_threads = True


def open_servers():
    AgentHandler.token = load_token("agent.token")
    ControlHandler.token = load_token("control.token")
    try:
        control = Server(("127.0.0.1", CONTROL_PORT), ControlHandler)
        agent = Server(("127.0.0.1", AGENT_PORT), AgentHandler)
    except OSError as error:
        sys.exit(f"Порт занят. Возможно, мост уже запущен в другом окне. ({error})")
    return control, agent


def find_cloudflared():
    found = shutil.which("cloudflared")
    if found:
        return [found]
    places = [
        (os.environ.get("ProgramFiles(x86)"), "cloudflared/cloudflared.exe"),
        (os.environ.get("ProgramFiles"), "cloudflared/cloudflared.exe"),
        (os.environ.get("LOCALAPPDATA"), "Microsoft/WinGet/Links/cloudflared.exe"),
    ]
    for base, tail in places:
        if base and Path(base, tail).is_file():
            return [str(Path(base, tail))]
    return None


def game_command(url):
    return f"wget run {CONNECT_URL} {url} {load_token('agent.token')}"


def watch_tunnel(process):
    url, shown, recent = None, False, []
    for line in process.stdout:
        recent = (recent + [line.rstrip()])[-15:]
        match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
        if match and match.group(0) != "https://api.trycloudflare.com":
            url = match.group(0)
        if url and not shown and "Registered tunnel connection" in line:
            shown = True
            command = game_command(url)
            try:
                subprocess.run(["clip"], input=command.encode("ascii"), check=True)
                copied = "Она уже скопирована: в игре нажмите Ctrl+V, затем Enter."
            except (OSError, subprocess.CalledProcessError):
                copied = "Скопируйте её и вставьте в игре."
            print("\n" + "=" * 70)
            print("КОМАНДА ДЛЯ ИГРОВОГО КОМПЬЮТЕРА (содержит секретный ключ):\n")
            print(command + "\n")
            print(copied)
            print("Не закрывайте это окно. Остановка: Ctrl+C.")
            print("=" * 70 + "\n", flush=True)
    log("туннель закрылся")
    print("Последние сообщения cloudflared:", *recent, sep="\n", flush=True)
    print("Нажмите Ctrl+C и запустите снова.", flush=True)


def start():
    program = find_cloudflared()
    if not program:
        sys.exit("Не найден cloudflared. Установите: winget install --id Cloudflare.cloudflared\n"
                 "Затем откройте новое окно и запустите снова.")
    servers = open_servers()
    print("Запускаю туннель, подождите...", flush=True)
    process = subprocess.Popen(
        program + ["tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{AGENT_PORT}"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    threading.Thread(target=watch_tunnel, args=(process,), daemon=True).start()
    try:
        serve(servers)
    finally:
        process.terminate()


def serve(servers=None):
    control, agent = servers or open_servers()
    threading.Thread(target=control.serve_forever, daemon=True).start()
    log(f"мост запущен; в туннель направить только порт {AGENT_PORT}")
    try:
        agent.serve_forever()
    except KeyboardInterrupt:
        log("мост остановлен")


def call(path, data, wait):
    request = urllib.request.Request(
        f"http://127.0.0.1:{CONTROL_PORT}{path}",
        data=json.dumps(data).encode("ascii"),
        headers={"X-Token": load_token("control.token")},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=wait) as response:
            return json.load(response)
    except (urllib.error.URLError, OSError) as error:
        sys.exit(f"Мост недоступен (запущен ли serve?): {error}")


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("start")
    sub.add_parser("serve")
    sub.add_parser("token")
    sub.add_parser("status")
    run = sub.add_parser("exec")
    run.add_argument("code", nargs="?")
    run.add_argument("-f", "--file")
    run.add_argument("-t", "--timeout", type=int, default=30)
    args = parser.parse_args()

    if args.action == "start":
        start()
    elif args.action == "serve":
        serve()
    elif args.action == "token":
        print(load_token("agent.token"))
    elif args.action == "status":
        print(json.dumps(call("/status", {}, 10), ensure_ascii=False))
    else:
        if bool(args.code) == bool(args.file):
            parser.error("укажите код или -f файл")
        code = Path(args.file).read_text(encoding="utf-8-sig") if args.file else args.code
        answer = call("/exec", {"code": code, "timeout": args.timeout}, args.timeout + 60)
        print(json.dumps(answer, ensure_ascii=False, indent=2))
        sys.exit(0 if answer.get("ok") else 1)


if __name__ == "__main__":
    main()
