"""Мост между этим ПК и компьютером CC:Tweaked (программа agent).

  python bridge.py serve              запустить мост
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
import secrets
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
            data = json.loads(self.rfile.read(length) or b"{}")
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
            try:
                command = STATE.commands.get(timeout=POLL_SECONDS)
            except queue.Empty:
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
        try:
            command_id = next(STATE.ids)
            timeout = int(data.get("timeout", 30))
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
                while not STATE.commands.empty():
                    STATE.commands.get_nowait()
                self.reply(200, {"error": "компьютер не ответил вовремя"})
        finally:
            STATE.waiting.pop(command_id, None)
            STATE.busy.release()


def serve():
    AgentHandler.token = load_token("agent.token")
    ControlHandler.token = load_token("control.token")
    control = ThreadingHTTPServer(("127.0.0.1", CONTROL_PORT), ControlHandler)
    agent = ThreadingHTTPServer(("127.0.0.1", AGENT_PORT), AgentHandler)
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
    sub.add_parser("serve")
    sub.add_parser("token")
    sub.add_parser("status")
    run = sub.add_parser("exec")
    run.add_argument("code", nargs="?")
    run.add_argument("-f", "--file")
    run.add_argument("-t", "--timeout", type=int, default=30)
    args = parser.parse_args()

    if args.action == "serve":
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
