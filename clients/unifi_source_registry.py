"""Fixed symbolic source registry; profiles never contain shell commands."""

KNOWN_SOURCES = frozenset({
    "unifi.cpu.temperature.ubnt_systool", "linux.proc.stat", "linux.proc.meminfo",
    "linux.proc.uptime", "linux.proc.loadavg", "unifi.cpu.cpuload",
    "linux.sys.thermal", "linux.sys.hwmon", "linux.sensors_json",
    "unifi.udw.ustd_hw_polling",
    "unifi.udw.ssd_filesystem",
})
CORE_SOURCES = frozenset({
    "unifi.cpu.temperature.ubnt_systool", "linux.proc.stat", "linux.proc.meminfo",
    "linux.proc.uptime", "linux.proc.loadavg",
})

REMOTE_CORE_SCRIPT = r'''set -eu
printf '%s\n' '__HS_CPU_TEMP__'
cpu_temp=unknown
if [ -x /sbin/ubnt-systool ]; then
  cpu_temp=$(/sbin/ubnt-systool cputemp 2>/dev/null | head -n 1) || cpu_temp=unknown
  [ -n "$cpu_temp" ] || cpu_temp=unknown
fi
printf '%s\n' "$cpu_temp"
printf '%s\n' '__HS_PROC_STAT__'
awk '/^cpu / {print; exit}' /proc/stat
printf '%s\n' '__HS_MEMINFO__'
awk '/^(MemTotal|MemAvailable|MemFree|Buffers|Cached|SwapTotal|SwapFree):/ {print}' /proc/meminfo
printf '%s\n' '__HS_UPTIME__'
cat /proc/uptime
printf '%s\n' '__HS_LOADAVG__'
cat /proc/loadavg
printf '%s\n' '__HS_LOCAL_ADDRESSES__'
if command -v ip >/dev/null 2>&1; then
  ip -o address show 2>/dev/null | awk '$3 == "inet" || $3 == "inet6" {split($4, address, "/"); print address[1]}' | head -n 64 || true
fi
printf '%s\n' '__HS_INTERFACE_MACS__'
if command -v ip >/dev/null 2>&1; then
  ip -o link show 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "link/ether") {print $(i + 1); break}}' | head -n 64 || true
fi
printf '%s\n' '__HS_END__'
'''

REMOTE_DIAGNOSTICS_SCRIPT = r'''set -eu
printf '%s\n' '__HS_THERMAL__'
for z in /sys/class/thermal/thermal_zone[0-9]*; do
  [ -d "$z" ] || continue
  n=${z##*/thermal_zone}
  printf 'zone=%s type=%s temp=%s\n' "$n" "$(cat "$z/type" 2>/dev/null || printf unknown)" "$(cat "$z/temp" 2>/dev/null || printf unknown)"
done
printf '%s\n' '__HS_HWMON__'
/usr/bin/sensors -j 2>/dev/null || true
printf '%s\n' '__HS_HW_CACHE__'
if [ -f /var/run/ustd/hw_polling.cache ] && [ -r /var/run/ustd/hw_polling.cache ]; then
  head -c 12000 /var/run/ustd/hw_polling.cache
  printf "\n"
fi
printf '%s\n' '__HS_END__'
'''

REMOTE_UDW_FILESYSTEM_SCRIPT = r'''set -eu
printf '%s\n' '__HS_UDW_SSD_FILESYSTEM__'
if df -B1 -P /ssd1 2>/dev/null; then
  :
else
  printf '%s\n' '__HS_DF_UNAVAILABLE__'
fi
printf '%s\n' '__HS_END__'
'''
