-- scan: otchet o vsej periferii s nomerami i bezopasnymi pokazaniyami.
--   scan        otchet v scan.log
--   scan label  to zhe + sprashivaet, chto delaet kazhdoe ustrojstvo
-- Soobshcheniya translitom: shrift CC:Tweaked ne pokazyvaet kirillicu.
--
-- Bezopasnost: vyzyvayutsya TOLKO metody chteniya iz spiska SAFE nizhe.
-- Nichego ne vklyuchaetsya, ne dvigaetsya i ne strelyaet.
-- Koordinaty i niki celej ne zapisyvayutsya: ot radara beretsya tolko chislo celej.

local LOG = "scan.log"
local LABELS = "scan.labels"

-- metody bez argumentov, kotorye tolko chitayut sostoyanie
local SAFE = {
  "size", "tanks", "list",
  "getEnergy", "getEnergyCapacity", "getEnergyAmountFe", "getEnergyCapacityFe", "getCapacity", "getPercent",
  "getPower", "getCurrentThrustKN", "getObstruction", "getAirflowMs",
  "getSpeed", "getTargetSpeed", "getGeneratedSpeed", "getStress", "getStressCapacity",
  "getAngle", "getAngles", "isPowered", "isRunning",
  "getRange", "getRotation", "getRotationSpeed", "getDishCount", "getTracks",
  "getHeight", "getAirPressure", "getVelocity",
  "isWireless", "getNameLocal",
}

local function shorten(text, limit)
  if #text > limit then return text:sub(1, limit) .. "..." end
  return text
end

local function describe(method, value)
  if method == "getTracks" and type(value) == "table" then
    local n = 0
    for _ in pairs(value) do n = n + 1 end
    return "celej: " .. n
  end
  if method == "list" and type(value) == "table" then
    local slots, totals = 0, {}
    for _, item in pairs(value) do
      slots = slots + 1
      if type(item) == "table" and item.name then
        totals[item.name] = (totals[item.name] or 0) + (item.count or 1)
      end
    end
    local parts = {}
    for name, count in pairs(totals) do parts[#parts + 1] = name .. " x" .. count end
    table.sort(parts)
    return shorten(("zanyato slotov: %d  %s"):format(slots, table.concat(parts, ", ")), 400)
  end
  if type(value) == "table" then
    local ok, text = pcall(textutils.serialize, value, { compact = true })
    return shorten(ok and text or "(tablica)", 300)
  end
  return tostring(value)
end

local function load()
  if not fs.exists(LABELS) then return {} end
  local file = fs.open(LABELS, "r")
  local data = textutils.unserialize(file.readAll())
  file.close()
  return type(data) == "table" and data or {}
end

local function save(path, text)
  local file, err = fs.open(path, "w")
  if not file then error("ne zapisalsya " .. path .. ": " .. tostring(err), 0) end
  file.write(text)
  file.close()
end

local mode = ...
local labels = load()
local lines = {}
local function out(text) lines[#lines + 1] = text end

out("CraftOS: " .. os.version())
out("Host: " .. tostring(_HOST))
out("Computer ID: " .. os.getComputerID())
out("Advanced: " .. tostring(term.isColor()))
out("HTTP: " .. tostring(http ~= nil))
if sublevel then
  local onShip = sublevel.isInPlotGrid()
  out("On sub-level: " .. tostring(onShip))
  if onShip then
    local ok, mass = pcall(sublevel.getMass)
    out("Mass: " .. tostring(ok and mass or "error"))
  end
else
  out("sublevel API: net")
end

local names = peripheral.getNames()
table.sort(names)
out("Peripherals: " .. #names)

for index, name in ipairs(names) do
  local methods = peripheral.getMethods(name) or {}
  table.sort(methods)
  local has = {}
  for _, method in ipairs(methods) do has[method] = true end
  local types = table.concat({ peripheral.getType(name) }, ", ")

  local readings = {}
  for _, method in ipairs(SAFE) do
    if has[method] then
      local ok, value = pcall(peripheral.call, name, method)
      readings[#readings + 1] = "    " .. method .. " = " ..
        (ok and describe(method, value) or "oshibka: " .. shorten(tostring(value), 150))
    end
  end

  if mode == "label" then
    term.clear()
    term.setCursorPos(1, 1)
    print(("[%d/%d] %s"):format(index, #names, name))
    print("tip: " .. types)
    for i = 1, math.min(#readings, 6) do print(shorten(readings[i], 90)) end
    if labels[name] then print("seychas: " .. labels[name]) end
    print("Chto eto delaet? (translit/English, Enter - propustit)")
    write("> ")
    local answer = read()
    if answer ~= "" then
      labels[name] = answer
      save(LABELS, textutils.serialize(labels))
    end
  end

  out("")
  out(("[%d] %s"):format(index, name))
  out("  label: " .. (labels[name] or "-"))
  out("  types: " .. types)
  out("  methods: " .. table.concat(methods, ", "))
  if #readings > 0 then
    out("  readings:")
    for _, line in ipairs(readings) do out(line) end
  end
end

save(LOG, table.concat(lines, "\n"))

print("Ustrojstv: " .. #names)
for index, name in ipairs(names) do
  print(("[%d] %s %s"):format(index, name, labels[name] and ("- " .. labels[name]) or ""))
  if index % 12 == 0 and index < #names then
    write("Enter - dalshe")
    read()
  end
end
print("Otchet: " .. LOG .. "  (edit " .. LOG .. ")")
