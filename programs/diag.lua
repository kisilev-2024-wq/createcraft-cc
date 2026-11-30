-- Диагностика: какие периферии видит компьютер и какие у них методы.
-- Ничего не включает, не двигает и не стреляет: вызываются только
-- функции списка периферий и чтения свойств саб-уровня.
-- Координаты в отчёт не записываются. Отчёт: diag.log

local lines = {}
local function out(text)
  lines[#lines + 1] = text
end

out("CraftOS: " .. os.version())
out("Host: " .. tostring(_HOST))
out("Advanced: " .. tostring(term.isColor()))
out("HTTP: " .. tostring(http ~= nil))
out("Free space: " .. tostring(fs.getFreeSpace("/")))

if sublevel then
  local onShip = sublevel.isInPlotGrid()
  out("On sub-level: " .. tostring(onShip))
  if onShip then
    local ok, mass = pcall(sublevel.getMass)
    out("Mass: " .. (ok and tostring(mass) or "error: " .. tostring(mass)))
  end
else
  out("sublevel API: net")
end

local names = peripheral.getNames()
table.sort(names)
out("")
out("Peripherals: " .. #names)
for _, name in ipairs(names) do
  out("")
  out(name)
  out("  types: " .. table.concat({ peripheral.getType(name) }, ", "))
  local methods = peripheral.getMethods(name) or {}
  table.sort(methods)
  out("  methods: " .. table.concat(methods, ", "))
end

local file = fs.open("diag.log", "w")
file.write(table.concat(lines, "\n"))
file.close()

print("Najdeno periferij: " .. #names)
for _, name in ipairs(names) do
  print(" " .. name)
end
print("Polnyj otchet: diag.log (otkryt: edit diag.log)")
