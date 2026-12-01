-- Podklyuchenie odnoj komandoj. Komandu celikom pechataet most na PK:
--   py pc/bridge.py start
-- Format: wget run <etot fajl> <adres mosta> <klyuch>
-- Skachivaet agent.lua, sohranyaet nastrojki i zapuskaet agenta.

local AGENT = "https://raw.githubusercontent.com/kisilev-2024-wq/createcraft-cc/main/programs/agent.lua"

local url, token = ...
if not url or not token then
  error("nuzhny adres i klyuch: voz mite komandu iz okna mosta na PK", 0)
end
url = url:gsub("/+$", "")
if not url:match("^https://[%w%.%-]+$") then error("nepravilnyj adres mosta", 0) end
if #token < 32 or not token:match("^%x+$") then error("nepravilnyj klyuch", 0) end
if not http then error("HTTP vyklyuchen v nastroykah CC:Tweaked", 0) end

print("Skachivayu agent.lua")
local response, err = http.get(AGENT .. "?t=" .. os.epoch("utc"), { ["Cache-Control"] = "no-cache" })
if not response then error("ne skachalsya agent.lua: " .. tostring(err), 0) end
local body = response.readAll()
response.close()

local function write(path, text)
  local file, problem = fs.open(path, "w")
  if not file then error("ne zapisalsya " .. path .. ": " .. tostring(problem), 0) end
  file.write(text)
  file.close()
end

if fs.exists("/agent.lua") then
  local file = fs.open("/agent.lua", "r")
  local old = file.readAll()
  file.close()
  if old ~= body then write("/agent.lua.bak", old) end
end
write("/agent.lua", body)
write("/agent.cfg", textutils.serialise({ url = url, token = token }))

shell.run("/agent.lua")
