-- Установщик и обновление программ из репозитория createcraft-cc.
-- Запуск на компьютере CC:Tweaked:
--   wget run https://raw.githubusercontent.com/kisilev-2024-wq/createcraft-cc/main/install.lua
-- Сначала скачивает все файлы и только потом пишет их на диск.
-- Если заменяемый файл отличается, старый сохраняется рядом с расширением .bak.

local BASE = "https://raw.githubusercontent.com/kisilev-2024-wq/createcraft-cc/main/"

local function fetch(path)
  -- параметр t нужен, чтобы реже получать старую копию из кэша
  local url = BASE .. path .. "?t=" .. os.epoch("utc")
  local response, err = http.get(url, { ["Cache-Control"] = "no-cache" })
  if not response then
    error("не скачался " .. path .. ": " .. tostring(err), 0)
  end
  local body = response.readAll()
  response.close()
  return body
end

local function read(path)
  if not fs.exists(path) or fs.isDir(path) then return nil end
  local file = fs.open(path, "r")
  local body = file.readAll()
  file.close()
  return body
end

local function write(path, body)
  local file, err = fs.open(path, "w")
  if not file then error("не записался " .. path .. ": " .. tostring(err), 0) end
  file.write(body)
  file.close()
end

if not http then
  error("HTTP выключен в настройках CC:Tweaked", 0)
end

-- files.txt: в каждой строке "путь_в_репозитории путь_на_компьютере"
local downloads = {}
for line in fetch("files.txt"):gmatch("[^\r\n]+") do
  if not line:match("^%s*#") and line:match("%S") then
    local source, target = line:match("^%s*(%S+)%s+(%S+)%s*$")
    if not source then error("плохая строка в files.txt: " .. line, 0) end
    if target:find("..", 1, true) then error("недопустимый путь: " .. target, 0) end
    print("Скачиваю " .. source)
    downloads[#downloads + 1] = { target = target, body = fetch(source) }
  end
end

local changed = 0
for _, item in ipairs(downloads) do
  local old = read(item.target)
  if old ~= item.body then
    if old then write(item.target .. ".bak", old) end
    local dir = fs.getDir(item.target)
    if dir ~= "" then fs.makeDir(dir) end
    write(item.target, item.body)
    changed = changed + 1
    print((old and "Обновлён " or "Установлен ") .. item.target)
  end
end

print(("Готово. Изменено файлов: %d из %d"):format(changed, #downloads))
