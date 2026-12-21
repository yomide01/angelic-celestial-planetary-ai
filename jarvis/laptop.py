"""Everything Jarvis knows about this laptop."""
from __future__ import annotations

import datetime
import json
import os
import subprocess
import time
import winreg
from pathlib import Path

import psutil

from .config import DATA
from .util import CREATE_NO_WINDOW, run_powershell

PROFILE_FILE = DATA / "laptop_profile.json"

PS_PROFILE = r"""
$ErrorActionPreference = 'SilentlyContinue'
$cs = Get-CimInstance Win32_ComputerSystem
$os = Get-CimInstance Win32_OperatingSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$bios = Get-CimInstance Win32_BIOS
$gpu = @(Get-CimInstance Win32_VideoController | ForEach-Object { "$($_.Name) (driver $($_.DriverVersion))" })
$disks = @(Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3" | ForEach-Object {
  [pscustomobject]@{ drive=$_.DeviceID; label=$_.VolumeName; size_gb=[math]::Round($_.Size/1GB,1); free_gb=[math]::Round($_.FreeSpace/1GB,1) } })
$phys = @(Get-PhysicalDisk | ForEach-Object { "$($_.FriendlyName) $($_.MediaType) $([math]::Round($_.Size/1GB))GB health=$($_.HealthStatus)" })
$cams = @(Get-CimInstance Win32_PnPEntity | Where-Object { $_.PNPClass -in @('Camera','Image') } | ForEach-Object { $_.Name })
$audio = @(Get-CimInstance Win32_SoundDevice | ForEach-Object { $_.Name })
$ram = @(Get-CimInstance Win32_PhysicalMemory | ForEach-Object { "$([math]::Round($_.Capacity/1GB))GB $($_.Speed)MHz $($_.Manufacturer)".Trim() })
$design = (Get-CimInstance -Namespace root\wmi -ClassName BatteryStaticData | Select-Object -First 1).DesignedCapacity
$full = (Get-CimInstance -Namespace root\wmi -ClassName BatteryFullChargedCapacity | Select-Object -First 1).FullChargedCapacity
$screens = @(Get-CimInstance Win32_VideoController | Where-Object CurrentHorizontalResolution | ForEach-Object { "$($_.CurrentHorizontalResolution)x$($_.CurrentVerticalResolution)" })
[pscustomobject]@{
  manufacturer = $cs.Manufacturer; model = $cs.Model
  os = "$($os.Caption) $($os.Version) build $($os.BuildNumber)"; os_installed = "$($os.InstallDate)"
  cpu = "$($cpu.Name.Trim()) ($($cpu.NumberOfCores) cores / $($cpu.NumberOfLogicalProcessors) threads)"
  ram_gb = [math]::Round($cs.TotalPhysicalMemory/1GB,1); ram_sticks = $ram
  gpu = $gpu; screens = $screens; disks = $disks; physical_disks = $phys
  cameras = $cams; audio = $audio
  bios = "$($bios.Manufacturer) $($bios.SMBIOSBIOSVersion)"
  battery_design_mwh = $design; battery_full_mwh = $full
  user = $env:USERNAME; computer_name = $env:COMPUTERNAME
} | ConvertTo-Json -Depth 4
"""


def get_profile(refresh: bool = False) -> dict:
    """Hardware profile, collected once a day (it takes a few seconds)."""
    if not refresh and PROFILE_FILE.exists():
        try:
            data = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
            if time.time() - data.get("collected_at", 0) < 86400:
                return data
        except Exception:
            pass
    code, out = run_powershell(PS_PROFILE, timeout=90)
    try:
        start = out.index("{")
        data = json.loads(out[start:out.rindex("}") + 1])
    except Exception:
        data = {"error": out[:500]}
    data["collected_at"] = time.time()
    PROFILE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


def _battery_health(p: dict) -> str:
    d, f = p.get("battery_design_mwh"), p.get("battery_full_mwh")
    if d and f:
        return f"{round(100 * f / d)}% of original capacity"
    return "unknown"


def summary(p: dict | None = None) -> str:
    p = p or get_profile()
    if "error" in p:
        return "Hardware profile unavailable."
    disks = ", ".join(f"{d['drive']} {d['free_gb']}GB free of {d['size_gb']}GB" for d in p.get("disks") or [])
    return (f"{p.get('manufacturer', '')} {p.get('model', '')}; {p.get('os', '')}; CPU {p.get('cpu', '')}; "
            f"RAM {p.get('ram_gb')}GB; GPU {', '.join(p.get('gpu') or [])}; screen {', '.join(p.get('screens') or [])}; "
            f"disks: {disks}; camera: {', '.join(p.get('cameras') or ['none found'])}; "
            f"battery health {_battery_health(p)}; Windows user {p.get('user')}.")


def hardware(p: dict | None = None) -> str:
    p = dict(p or get_profile())
    p.pop("collected_at", None)
    p["battery_health"] = _battery_health(p)
    return json.dumps(p, indent=2)


def live_status() -> str:
    vm = psutil.virtual_memory()
    lines = [
        f"Time: {datetime.datetime.now().strftime('%A %d %B %Y, %H:%M')}",
        f"CPU use: {psutil.cpu_percent(interval=0.5)}%",
        f"RAM: {vm.used / 2**30:.1f} of {vm.total / 2**30:.1f} GB used ({vm.percent}%)",
        f"Up since: {datetime.datetime.fromtimestamp(psutil.boot_time()).strftime('%d %b %H:%M')}",
    ]
    bat = psutil.sensors_battery()
    if bat:
        left = "" if bat.power_plugged or bat.secsleft < 0 else f", about {bat.secsleft // 3600}h{(bat.secsleft % 3600) // 60:02d}m left"
        lines.append(f"Battery: {bat.percent}% ({'plugged in' if bat.power_plugged else 'on battery'}{left})")
    lines.append(f"Wi-Fi: {wifi_name() or 'not connected / unknown'}")
    return "\n".join(lines)


def storage() -> str:
    lines = []
    for part in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        lines.append(f"{part.device} ({part.fstype}): {u.free / 2**30:.1f} GB free of {u.total / 2**30:.1f} GB ({u.percent}% used)")
    home = Path.home()
    for name in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music"):
        lines.append(f"{name}: {home / name}")
    return "\n".join(lines)


def battery() -> str:
    p = get_profile()
    bat = psutil.sensors_battery()
    now = f"{bat.percent}% {'(plugged in)' if bat.power_plugged else '(on battery)'}" if bat else "no battery found"
    return (f"Charge: {now}\nHealth: {_battery_health(p)} "
            f"(design {p.get('battery_design_mwh')} mWh, now holds {p.get('battery_full_mwh')} mWh)")


def wifi_name() -> str | None:
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True,
                             errors="replace", timeout=10, creationflags=CREATE_NO_WINDOW).stdout
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("SSID") and not line.startswith("SSID BSSID") and ":" in line:
                return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return None


def network() -> str:
    lines = [f"Wi-Fi network: {wifi_name() or 'none'}"]
    stats = psutil.net_if_stats()
    for name, addrs in psutil.net_if_addrs().items():
        st = stats.get(name)
        if not st or not st.isup:
            continue
        ips = [a.address for a in addrs if a.family.name == "AF_INET"]
        if ips:
            lines.append(f"{name}: {', '.join(ips)} ({st.speed} Mbps)")
    io = psutil.net_io_counters()
    lines.append(f"Since boot: {io.bytes_recv / 2**30:.2f} GB down, {io.bytes_sent / 2**30:.2f} GB up")
    return "\n".join(lines)


def installed_apps(filter_text: str = "") -> str:
    apps = {}
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, path in roots:
        try:
            key = winreg.OpenKey(hive, path)
        except OSError:
            continue
        for i in range(winreg.QueryInfoKey(key)[0]):
            try:
                sub = winreg.OpenKey(key, winreg.EnumKey(key, i))
                name = winreg.QueryValueEx(sub, "DisplayName")[0]
            except OSError:
                continue
            ver = _reg(sub, "DisplayVersion")
            apps[name] = f"{name} {ver}".strip()
    rows = sorted(apps.values(), key=str.lower)
    if filter_text:
        rows = [r for r in rows if filter_text.lower() in r.lower()]
    return f"{len(rows)} installed programs:\n" + "\n".join(rows)


def _reg(key, name):
    try:
        return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return ""


def processes(filter_text: str = "", top: int = 25) -> str:
    procs = []
    for p in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            mem = p.info["memory_info"].rss if p.info["memory_info"] else 0
            procs.append((mem, p.info["pid"], p.info["name"] or "?"))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if filter_text:
        procs = [x for x in procs if filter_text.lower() in x[2].lower()]
    procs.sort(reverse=True)
    return "\n".join(f"{name} (pid {pid}): {mem / 2**20:.0f} MB" for mem, pid, name in procs[:top])


def startup_items() -> str:
    rows = []
    for hive, label in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
        try:
            key = winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\Run")
            for i in range(winreg.QueryInfoKey(key)[1]):
                name, value, _ = winreg.EnumValue(key, i)
                rows.append(f"[{label}] {name}: {value}")
        except OSError:
            pass
    for folder in (Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup",
                   Path(os.environ.get("PROGRAMDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup"):
        if folder.exists():
            rows += [f"[Startup folder] {f.name}" for f in folder.iterdir() if f.name != "desktop.ini"]
    return "\n".join(rows) or "No startup programs found."
