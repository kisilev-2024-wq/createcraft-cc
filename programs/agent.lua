-- Udalennyj dostup k etomu kompyuteru CC:Tweaked cherez most na PK vladelca.
--   agent          zapusk (v pervyj raz sprosit adres i klyuch)
--   agent setup    zadat adres i klyuch zanovo
-- Poka programma rabotaet, vladelec klyucha i mosta vypolnyaet zdes lyuboj Lua-kod.
-- Kazhdaya komanda vidna na ekrane. Ostanovka: uderzhivat Ctrl+T.

local CONFIG = "agent.cfg"
local MAX_OUTPUT = 60000

local env_shell = shell

local function loadConfig()
  if not fs.exists(CONFIG) then return nil end
  local file = fs.open(CONFIG, "r")
  local data = textutils.unserialise(file.readAll())
  file.close()
  return data
end

local function setup()
  write("Adres mosta (https://...): ")
  local url = (read() or ""):gsub("%s", ""):gsub("/+$", "")
  write("Klyuch: ")
  local token = (read("*") or ""):gsub("%s", "")
  if not url:match("^https://") then error("nuzhen adres https://", 0) end
  if #token < 32 then error("klyuch slishkom korotkij", 0) end
  local file = fs.open(CONFIG, "w")
  file.write(textutils.serialise({ url = url, token = token }))
  file.close()
  return { url = url, token = token }
end

local function post(config, path, body)
  local response, err, failed = http.post(config.url .. path,
    textutils.serialiseJSON(body),
    { ["Content-Type"] = "application/json", ["X-Token"] = config.token })
  if not response then
    local code = failed and failed.getResponseCode()
    if failed then failed.close() end
    if code == 403 then return nil, "nevernyj klyuch (403)" end
    return nil, tostring(err)
  end
  local text = response.readAll()
  response.close()
  local data = textutils.unserialiseJSON(text)
  if type(data) ~= "table" then return nil, "otvechaet ne most, proverte adres" end
  return data
end

-- Vypolnyaet kod i sobiraet to, chto on pechataet, i to, chto vozvrashchaet.
local function execute(code, timeout)
  local chunks, size = {}, 0
  local function capture(text)
    if size < MAX_OUTPUT then
      text = text:sub(1, MAX_OUTPUT - size)
      chunks[#chunks + 1] = text
      size = size + #text
    end
  end

  local screen = term.current()
  local proxy = {}
  for name, fn in pairs(screen) do proxy[name] = fn end
  local lastLine = select(2, screen.getCursorPos())
  local function newLine()
    local line = select(2, screen.getCursorPos())
    if line ~= lastLine then capture("\n") lastLine = line end
  end
  proxy.write = function(text)
    newLine()
    capture(tostring(text))
    return screen.write(text)
  end
  proxy.blit = function(text, fg, bg)
    newLine()
    capture(text)
    return screen.blit(text, fg, bg)
  end
  proxy.scroll = function(n)
    capture("\n")
    return screen.scroll(n)
  end

  local env = setmetatable({ shell = env_shell, require = require, package = package },
    { __index = _ENV })
  local fn, compileError = load(code, "=remote", "t", env)
  if not fn then return false, "", compileError end

  local ok, result
  term.redirect(proxy)
  local ran, finished = pcall(parallel.waitForAny,
    function()
      local packed = table.pack(pcall(fn))
      ok = packed[1]
      if not ok then
        result = tostring(packed[2])
      else
        local values = {}
        for i = 2, packed.n do
          local value = packed[i]
          local good, text = pcall(textutils.serialise, value)
          values[#values + 1] = (type(value) == "table" and good) and text or tostring(value)
        end
        result = table.concat(values, ", ")
      end
    end,
    function() sleep(timeout) end
  )
  term.redirect(screen)

  -- Ctrl+T dolzhen ostanavlivat agenta, dazhe esli idet komanda
  if not ran then error(finished, 0) end
  if ok == false and result == "Terminated" then error("Terminated", 0) end

  if finished == 2 then
    return false, table.concat(chunks), "prevysheno vremya: " .. timeout .. " s"
  end
  return ok, table.concat(chunks), (result or ""):sub(1, MAX_OUTPUT)
end

if not http then error("HTTP vyklyuchen v nastroykah CC:Tweaked", 0) end

local args = { ... }
local config = loadConfig()
if args[1] == "setup" or not config then config = setup() end

print("UDALENNYJ DOSTUP VKLYUCHEN")
print("Ostanovka: uderzhivat Ctrl+T")

local info = { id = os.getComputerID(), label = os.getComputerLabel() }
local online = false

while true do
  local reply, err = post(config, "/poll", info)
  if not reply then
    online = false
    printError("Net svyazi: " .. err)
    sleep(5)
  else
    if not online then print("Svyaz s mostom est") online = true end
    if reply.command then
      local command = reply.command
      print("> " .. command.code:gsub("%s+", " "):sub(1, 150))
      local ok, output, result = execute(command.code, command.timeout or 30)
      local answer = { id = command.id, ok = ok, output = output, result = result }
      local sent, sendError
      for _ = 1, 3 do
        sent, sendError = post(config, "/result", answer)
        if sent then break end
        sleep(2)
      end
      if not sent then printError("Otvet ne otpravlen: " .. sendError) end
    end
  end
end
