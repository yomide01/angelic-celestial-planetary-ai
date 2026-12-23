"""`windows_skills`: a library of Windows know-how that works the first time.

A model that writes its own PowerShell for "join my Wi-Fi" or "why did it crash" gets it wrong half the time. These are
ready, tested recipes: the model picks one by name and fills in the options. Everything here works without administrator
rights, says what it really found or changed, and reads the setting back after changing it.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess

from . import tool

# WinRT calls (Bluetooth, hotspot, reading text in pictures) are asynchronous: this waits for them in PowerShell 5.1
WINRT = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Op($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); if (-not $t.Wait(20000)) { throw 'Windows did not answer in time' }; $t.Result }
"""
RADIO = WINRT + r"""
[void][Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime]
[void](Wait-Op ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]))
$all = Wait-Op ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$r = $all | Where-Object { $_.Kind -eq $kind } | Select-Object -First 1
if (-not $r) { "This laptop has no $kind radio."; exit }
if ($o.state -in 'on','off') { [void](Wait-Op ($r.SetStateAsync($o.state)) ([Windows.Devices.Radios.RadioAccessStatus])); Start-Sleep 1 }
"$kind is $($r.State)."
"""
EXPLORER_FLAG = r"""
$k = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced'
"""
REFRESH = r"""
$sh = New-Object -ComObject Shell.Application; $sh.Windows() | ForEach-Object { try { $_.Refresh() } catch {} }
"""

# name: (what it does, {option: meaning}, PowerShell; the options are in $o)
SKILLS: dict[str, tuple[str, dict, str]] = {
    # ── network ──
    "wifi_networks": ("Wi-Fi networks in range with signal strength, and the one in use", {}, r"""
netsh wlan show interfaces | Select-String '^\s+(SSID|State|Signal|Receive rate|Transmit rate|Channel)\s' | ForEach-Object { $_.Line.Trim() }
'--- in range'; $n = ''; netsh wlan show networks mode=bssid | ForEach-Object { if ($_ -match '^SSID \d+ : (.*)$') { $n = $Matches[1] } elseif ($_ -match 'Authentication\s+: (.*)$') { $a = $Matches[1] } elseif ($_ -match 'Signal\s+: (.*)$') { "$n  $($Matches[1])  $a" } } | Select-Object -Unique"""),
    "wifi_connect": ("join a Wi-Fi network this laptop already knows", {"name": "network name"}, r"""
$p = @(netsh wlan show profiles | Select-String ':\s(.+)$' | ForEach-Object { $_.Matches[0].Groups[1].Value.Trim() }) | Where-Object { $_ -like "*$($o.name)*" } | Select-Object -First 1
if (-not $p) { "This laptop has no saved network like '$($o.name)'. The user has to type its password once in the Wi-Fi menu."; exit }
netsh wlan connect name="$p" | Out-Null; Start-Sleep 6
netsh wlan show interfaces | Select-String '^\s+(SSID|State)\s' | ForEach-Object { $_.Line.Trim() }"""),
    "wifi_saved": ("Wi-Fi networks this laptop remembers", {}, r"""
netsh wlan show profiles | Select-String ':\s(.+)$' | ForEach-Object { $_.Matches[0].Groups[1].Value.Trim() }"""),
    "bluetooth": ("Bluetooth on / off / status", {"state": "on, off or status"}, "$kind = 'Bluetooth'\n" + RADIO),
    "wifi": ("Wi-Fi on / off / status (off cuts the internet, and with it the online models)", {"state": "on, off or status"},
             "$kind = 'WiFi'\n" + RADIO),
    "bluetooth_devices": ("paired Bluetooth devices and whether they work", {}, r"""
Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -like 'BTHENUM\DEV*' -or $_.InstanceId -like 'BTHLE\DEV*' } | ForEach-Object { "$($_.FriendlyName): $($_.Status)" }"""),
    "network_check": ("find out why the internet is slow or gone: adapter, router, DNS, internet, delay", {}, r"""
$c = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway } | Select-Object -First 1
if (-not $c) { 'Not connected to any network.'; Get-NetAdapter | ForEach-Object { "$($_.Name): $($_.Status)" }; exit }
"Connected through $($c.InterfaceAlias), address $($c.IPv4Address.IPAddress), router $($c.IPv4DefaultGateway.NextHop)"
function Test-Ping($h) { $r = @(Test-Connection $h -Count 4 -ErrorAction SilentlyContinue); if ($r.Count) { "$($r.Count) of 4 answered, $([int]($r | Measure-Object ResponseTime -Average).Average) ms" } else { 'no answer' } }
"Router: $(Test-Ping $c.IPv4DefaultGateway.NextHop)"; "Internet (1.1.1.1): $(Test-Ping '1.1.1.1')"
try { $t = Measure-Command { Resolve-DnsName www.google.com -DnsOnly -ErrorAction Stop | Out-Null }; "Names (DNS): fine, $([int]$t.TotalMilliseconds) ms" } catch { 'Names (DNS): NOT working' }
try { $w = [Net.HttpWebRequest]::Create('http://www.msftconnecttest.com/connecttest.txt'); $w.Timeout = 8000; $s = (New-Object IO.StreamReader($w.GetResponse().GetResponseStream())).ReadToEnd(); if ($s -match 'Microsoft Connect Test') { 'Web pages: open' } else { 'Web pages: a sign-in page or something else answers instead' } } catch { "Web pages: don't open" }"""),
    "data_used": ("internet data used since the laptop started, per adapter", {}, r"""
Get-NetAdapterStatistics | Where-Object { $_.ReceivedBytes } | ForEach-Object { "$($_.Name): $([math]::Round($_.ReceivedBytes/1MB)) MB down, $([math]::Round($_.SentBytes/1MB)) MB up" }
"Counted since $((Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToString('ddd d MMM HH:mm'))" """),
    "open_connections": ("which programs are using the internet now", {}, r"""
Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue | Where-Object { $_.RemoteAddress -notin '127.0.0.1','::1' } | Group-Object OwningProcess | Sort-Object Count -Descending | Select-Object -First 15 | ForEach-Object { "$((Get-Process -Id $_.Name -ErrorAction SilentlyContinue).ProcessName): $($_.Count) connections" }"""),
    "hotspot": ("share this laptop's internet (mobile hotspot) on / off / status", {"state": "on, off or status"}, WINRT + r"""
$net = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetInternetConnectionProfile()
if (-not $net) { 'There is no internet connection to share.'; exit }
$m = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]::CreateFromConnectionProfile($net)
$t = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult]
if ($o.state -eq 'on') { [void](Wait-Op ($m.StartTetheringAsync()) $t) } elseif ($o.state -eq 'off') { [void](Wait-Op ($m.StopTetheringAsync()) $t) }
"Hotspot is $($m.TetheringOperationalState), name '$($m.GetCurrentAccessPointConfiguration().Ssid)', $($m.ClientCount) connected." """),
    # ── how Windows looks and behaves ──
    "dark_mode": ("dark or light colours for Windows and apps", {"state": "on (dark), off (light) or status"}, r"""
$k = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize'
if ($o.state -in 'on','off') { $v = [int]($o.state -eq 'off'); Set-ItemProperty $k AppsUseLightTheme $v; Set-ItemProperty $k SystemUsesLightTheme $v
Add-Type -Namespace J -Name U -MemberDefinition '[DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern IntPtr SendMessageTimeout(IntPtr h,uint m,IntPtr w,string l,uint f,uint t,out IntPtr r);'
$x = [IntPtr]::Zero; [void][J.U]::SendMessageTimeout([IntPtr]0xffff, 0x1A, [IntPtr]::Zero, 'ImmersiveColorSet', 2, 3000, [ref]$x) }
if ((Get-ItemProperty $k).AppsUseLightTheme) { 'Light mode.' } else { 'Dark mode.' }"""),
    "file_extensions": ("show or hide file endings such as .pdf in File Explorer", {"state": "show, hide or status"}, EXPLORER_FLAG + r"""
if ($o.state -in 'show','hide') { Set-ItemProperty $k HideFileExt ([int]($o.state -eq 'hide'))""" + REFRESH + r"""}
if ((Get-ItemProperty $k).HideFileExt) { 'File endings are hidden.' } else { 'File endings are shown.' }"""),
    "hidden_files": ("show or hide hidden files in File Explorer", {"state": "show, hide or status"}, EXPLORER_FLAG + r"""
if ($o.state -in 'show','hide') { Set-ItemProperty $k Hidden (1 + [int]($o.state -eq 'hide'))""" + REFRESH + r"""}
if ((Get-ItemProperty $k).Hidden -eq 1) { 'Hidden files are shown.' } else { 'Hidden files stay hidden.' }"""),
    "screens": ("what the laptop shows on a second screen or projector", {"mode": "laptop, duplicate, extend, second or status"}, r"""
$m = @{laptop='/internal'; duplicate='/clone'; extend='/extend'; second='/external'}[[string]$o.mode]
if ($m) { Start-Process DisplaySwitch.exe $m; Start-Sleep 3 }
Add-Type -AssemblyName System.Windows.Forms; [Windows.Forms.Screen]::AllScreens | ForEach-Object { "$($_.DeviceName.Trim('\','.')): $($_.Bounds.Width)x$($_.Bounds.Height)$(if ($_.Primary) {' (main)'})" }"""),
    "screen_off": ("turn the screen off without sleeping (moving the mouse brings it back)", {}, r"""
Add-Type -Namespace J -Name U -MemberDefinition '[DllImport("user32.dll")] public static extern bool PostMessage(int h,int m,int w,int l);'
[void][J.U]::PostMessage(0xffff, 0x112, 0xF170, 2); 'The screen is off.'"""),
    "notify": ("show a Windows notification", {"title": "title", "text": "message"}, r"""
Add-Type -AssemblyName System.Windows.Forms; $n = New-Object Windows.Forms.NotifyIcon; $n.Icon = [Drawing.SystemIcons]::Information; $n.Visible = $true
$n.ShowBalloonTip(8000, [string]$o.title, [string]$o.text, 'Info'); Start-Sleep 6; $n.Dispose(); 'Notification shown.'"""),
    # ── power ──
    "sleep_after": ("minutes before the screen goes off or the laptop sleeps", {"screen": "minutes, 0 = never", "sleep": "minutes, 0 = never", "on": "battery, charger or both"}, r"""
$w = switch ($o.on) { 'battery' { ,'dc' } 'charger' { ,'ac' } default { 'ac','dc' } }
foreach ($x in $w) { if ($null -ne $o.screen) { powercfg /change "monitor-timeout-$x" ([int]$o.screen) }; if ($null -ne $o.sleep) { powercfg /change "standby-timeout-$x" ([int]$o.sleep) } }
foreach ($q in @(('Screen off','SUB_VIDEO','VIDEOIDLE'),('Sleep','SUB_SLEEP','STANDBYIDLE'))) { $v = @(powercfg /q SCHEME_CURRENT $q[1] $q[2] | Select-String 'Power Setting Index: 0x(\w+)' | ForEach-Object { [Convert]::ToInt32($_.Matches[0].Groups[1].Value,16)/60 }); "$($q[0]): after $($v[0]) min on the charger, $($v[1]) min on battery (0 = never)" }"""),
    "lid": ("what closing the lid does", {"action": "nothing, sleep, hibernate, shutdown or status", "on": "battery, charger or both"}, r"""
$v = @{nothing=0; sleep=1; hibernate=2; shutdown=3}[[string]$o.action]; $g = '4f971e89-eebd-4455-a8de-9e59040e7347','5ca83367-6e45-459f-a27b-476b1d01c936'
if ($null -ne $v) { if ($o.on -ne 'battery') { powercfg /setacvalueindex SCHEME_CURRENT $g[0] $g[1] $v }; if ($o.on -ne 'charger') { powercfg /setdcvalueindex SCHEME_CURRENT $g[0] $g[1] $v }; powercfg /setactive SCHEME_CURRENT }
$k = "HKLM:\SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes\$((powercfg /getactivescheme) -replace '.*GUID: (\S+).*','$1')\$($g[0])\$($g[1])"
$n = 'nothing','sleep','hibernate','shut down'; $p = Get-ItemProperty $k -ErrorAction SilentlyContinue
if ($p) { "Closing the lid: $($n[$p.ACSettingIndex]) on the charger, $($n[$p.DCSettingIndex]) on battery." } else { 'Closing the lid: sleep (the Windows default).' }"""),
    "power_plan": ("power plans: see them or switch", {"name": "balanced, power saver, high performance or empty to list"}, r"""
$all = powercfg /list | Select-String 'GUID: (\S+)\s+\((.+)\)' | ForEach-Object { [pscustomobject]@{ id=$_.Matches[0].Groups[1].Value; name=$_.Matches[0].Groups[2].Value; on=$_.Line.Trim().EndsWith('*') } }
if ($o.name) { $p = $all | Where-Object { $_.name -like "*$($o.name)*" } | Select-Object -First 1; if ($p) { powercfg /setactive $p.id; "Now: $($p.name)"; exit } else { "This laptop has no plan like '$($o.name)'." } }
$all | ForEach-Object { "$($_.name)$(if ($_.on) {'  <- in use'})" }"""),
    "battery_health": ("how worn the battery is", {}, r"""
$f = "$env:TEMP\junior_battery.xml"; powercfg /batteryreport /xml /output $f | Out-Null; [xml]$x = Get-Content $f; $x.BatteryReport.Batteries.Battery | ForEach-Object { "$($_.Id): holds $([math]::Round(100*$_.FullChargeCapacity/$_.DesignCapacity))% of what it did when new ($($_.FullChargeCapacity) of $($_.DesignCapacity) mWh), $($_.CycleCount) charge cycles" }"""),
    # ── health and problems ──
    "health_check": ("a full check-up: disk, space, memory, crashes, restart needed, antivirus, uptime", {}, r"""
$os = Get-CimInstance Win32_OperatingSystem; $up = (Get-Date) - $os.LastBootUpTime
"On for $($up.Days) days $($up.Hours) h. Memory free: $([math]::Round($os.FreePhysicalMemory/1MB,1)) of $([math]::Round($os.TotalVisibleMemorySize/1MB,1)) GB."
Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object { "Drive $($_.DeviceID) $([math]::Round($_.FreeSpace/1GB)) GB free of $([math]::Round($_.Size/1GB)) GB$(if ($_.FreeSpace/$_.Size -lt .1) {'  <- NEARLY FULL'})" }
Get-PhysicalDisk -ErrorAction SilentlyContinue | ForEach-Object { "Disk $($_.FriendlyName) ($($_.MediaType)): $($_.HealthStatus)" }
$r = (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') -or (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired'); "Restart needed for updates: $(if ($r) {'YES'} else {'no'})"
try { $d = Get-MpComputerStatus -ErrorAction Stop; "Antivirus: protection $(if ($d.RealTimeProtectionEnabled) {'on'} else {'OFF'}), definitions $($d.AntivirusSignatureAge) days old, last quick scan $($d.QuickScanEndTime)" } catch { 'Antivirus: Windows Defender gave no answer' }
$e = @(Get-WinEvent -FilterHashtable @{LogName='System'; Id=41,6008,1001; StartTime=(Get-Date).AddDays(-14)} -ErrorAction SilentlyContinue | Where-Object { $_.ProviderName -match 'Kernel-Power|EventLog|BugCheck|WER-SystemErrorReporting' }); "Sudden shutdowns or blue screens in 14 days: $($e.Count)$(if ($e.Count) { ', last ' + $e[0].TimeCreated.ToString('ddd d MMM HH:mm') })"
$a = @(Get-WinEvent -FilterHashtable @{LogName='Application'; ProviderName='Application Error','Application Hang'; StartTime=(Get-Date).AddDays(-7)} -ErrorAction SilentlyContinue); "Apps that crashed or froze in 7 days: $($a.Count)"; $a | Group-Object { $_.Properties[0].Value } | Sort-Object Count -Descending | Select-Object -First 4 | ForEach-Object { "  $($_.Name): $($_.Count)" }
'Using most memory: ' + ((Get-Process | Group-Object ProcessName | ForEach-Object { [pscustomobject]@{n=$_.Name; m=($_.Group | Measure-Object WorkingSet64 -Sum).Sum/1MB} } | Sort-Object m -Descending | Select-Object -First 5 | ForEach-Object { "$($_.n) $([int]$_.m) MB" }) -join ', ')"""),
    "recent_errors": ("what Windows logged as errors lately, grouped", {"hours": "how far back, default 24"}, r"""
$h = if ($o.hours) { [int]$o.hours } else { 24 }
Get-WinEvent -FilterHashtable @{LogName='System','Application'; Level=1,2; StartTime=(Get-Date).AddHours(-$h)} -ErrorAction SilentlyContinue | Group-Object ProviderName, Id | Sort-Object Count -Descending | Select-Object -First 12 | ForEach-Object { $g = $_.Group[0]; "$($_.Count)x $($g.ProviderName) ($($g.Id)), last $($g.TimeCreated.ToString('ddd HH:mm')): $((($g.Message -split "`n")[0]).Trim())" }"""),
    "sleep_history": ("when the laptop slept, woke up, started and shut down", {}, r"""
$n = @{1='woke up'; 42='went to sleep'; 6005='started'; 6006='shut down'; 6008='was cut off suddenly before this'; 41='restarted without shutting down properly'}
Get-WinEvent -FilterHashtable @{LogName='System'; Id=1,41,42,6005,6006,6008; StartTime=(Get-Date).AddDays(-4)} -ErrorAction SilentlyContinue | Where-Object { $_.Id -ne 1 -or $_.ProviderName -like '*Power-Troubleshooter' } | Select-Object -First 25 | ForEach-Object { "$($_.TimeCreated.ToString('ddd d MMM HH:mm'))  $($n[[int]$_.Id])" }"""),
    "virus_scan": ("Windows Defender quick scan, or scan one file or folder", {"path": "file or folder; empty = quick scan"}, r"""
$c = Get-ChildItem "$env:ProgramData\Microsoft\Windows Defender\Platform\*\MpCmdRun.exe","$env:ProgramFiles\Windows Defender\MpCmdRun.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
if (-not $c) { 'Windows Defender is not on this laptop.'; exit }
$r = if ($o.path) { & $c.FullName -Scan -ScanType 3 -File ([string]$o.path) -DisableRemediation } else { & $c.FullName -Scan -ScanType 1 }
($r | Select-Object -Last 6) -join "`n" """),
    "problem_devices": ("hardware or drivers that aren't working", {}, r"""
$b = @(Get-CimInstance Win32_PnPEntity | Where-Object { $_.ConfigManagerErrorCode -notin 0,22 }); if ($b) { $b | ForEach-Object { "$($_.Name): error $($_.ConfigManagerErrorCode)" } } else { 'Every device works.' }"""),
    # ── apps ──
    "startup_apps": ("programs that start with Windows: list, or turn one off / on", {"name": "program", "state": "on, off or empty to list"}, r"""
$ok = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run'
$run = Get-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
if ($o.name -and $o.state -in 'on','off') { $n = $run.Property | Where-Object { $_ -like "*$($o.name)*" } | Select-Object -First 1
if (-not $n) { "No startup program of yours is called '$($o.name)' (ones for all users need an administrator)."; exit }
if (-not (Test-Path $ok)) { New-Item $ok -Force | Out-Null }
$b = [byte[]]::new(12); $b[0] = if ($o.state -eq 'on') { 2 } else { 3 }; Set-ItemProperty $ok $n $b -Type Binary }
$s = Get-Item $ok -ErrorAction SilentlyContinue
foreach ($n in $run.Property) { $v = if ($s) { $s.GetValue($n) }; "$n`: $(if ($v -and ($v[0] % 2)) {'off'} else {'on'})" }
(Get-Item 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Run').Property | ForEach-Object { "$_`: for all users" }
Get-ChildItem "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup" -Filter *.lnk | ForEach-Object { "$($_.BaseName): shortcut in the Startup folder" }"""),
    "default_apps": ("which program opens web pages, PDFs, pictures, videos...", {}, r"""
foreach ($e in 'http','.pdf','.jpg','.png','.mp4','.mp3','.txt','.docx','.zip','.html') { $b = if ($e -eq 'http') { 'HKCU:\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice' } else { "HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\$e\UserChoice" }; "$e -> $((Get-ItemProperty $b -ErrorAction SilentlyContinue).ProgId)" }"""),
    "shortcut": ("put a shortcut on the Desktop (or elsewhere)", {"target": "program, file, folder or web address", "name": "shortcut name", "folder": "where, default Desktop"}, r"""
$d = if ($o.folder) { [string]$o.folder } else { [Environment]::GetFolderPath('Desktop') }; $t = [string]$o.target
if ($t -match '^https?://') { $f = Join-Path $d "$($o.name).url"; "[InternetShortcut]`r`nURL=$t" | Set-Content $f -Encoding ascii } else { if (-not (Test-Path $t)) { "Not found: $t"; exit }; $f = Join-Path $d "$($o.name).lnk"; $l = (New-Object -ComObject WScript.Shell).CreateShortcut($f); $l.TargetPath = $t; if (Test-Path $t -PathType Leaf) { $l.WorkingDirectory = Split-Path $t }; $l.Save() }
if (Test-Path $f) { "Made $f" } else { 'The shortcut was not made.' }"""),
    # ── files ──
    "search_inside": ("find files that contain some words", {"text": "words to find", "folder": "where, default Documents", "types": "e.g. *.txt,*.py (default: all text files)"}, r"""
$d = if ($o.folder) { [string]$o.folder } else { [Environment]::GetFolderPath('MyDocuments') }
$t = if ($o.types) { ([string]$o.types) -split '\s*,\s*' } else { '*.txt','*.md','*.csv','*.log','*.json','*.html','*.css','*.js','*.ts','*.py','*.ps1','*.yaml','*.yml','*.xml','*.ini','*.mq5','*.sql' }
$n = 0; Get-ChildItem $d -Recurse -File -Include $t -ErrorAction SilentlyContinue | Where-Object { $_.Length -lt 5MB -and $_.FullName -notmatch '\\(node_modules|\.venv|\.git)\\' } | Select-String -SimpleMatch ([string]$o.text) -List -ErrorAction SilentlyContinue | Select-Object -First 40 | ForEach-Object { $n++; $l = $_.Line.Trim(); "$($_.Path) (line $($_.LineNumber)): $($l.Substring(0,[math]::Min(120,$l.Length)))" }; if (-not $n) { "Nothing in $d contains '$($o.text)'." }"""),
    "recent_files": ("files and folders opened lately", {"count": "default 20"}, r"""
$s = New-Object -ComObject WScript.Shell; $n = if ($o.count) { [int]$o.count } else { 20 }
Get-ChildItem "$env:APPDATA\Microsoft\Windows\Recent" -Filter *.lnk | Sort-Object LastWriteTime -Descending | Select-Object -First $n | ForEach-Object { "$($_.LastWriteTime.ToString('ddd d MMM HH:mm'))  $($s.CreateShortcut($_.FullName).TargetPath)" }"""),
    "temp_files": ("space taken by temporary files; clean = clear the ones older than 3 days", {"action": "check or clean"}, r"""
$f = @(Get-ChildItem $env:TEMP -Recurse -File -Force -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-3) -and $_.FullName -notmatch '\\claude\\' }); $mb = [math]::Round(($f | Measure-Object Length -Sum).Sum/1MB)
if ($o.action -ne 'clean') { "$($f.Count) old temporary files, $mb MB."; exit }
$g = 0; foreach ($x in $f) { try { [IO.File]::Delete($x.FullName); $g += $x.Length } catch {} }; "Cleared $([math]::Round($g/1MB)) MB of old temporary files (files in use were left)." """),
    "recycle_bin": ("what is in the Recycle Bin; empty = delete it for good", {"action": "check or empty"}, r"""
$b = (New-Object -ComObject Shell.Application).NameSpace(10); $i = @($b.Items()); $mb = [math]::Round(($i | Measure-Object Size -Sum).Sum/1MB)
if ($o.action -eq 'empty') { Clear-RecycleBin -Force -ErrorAction SilentlyContinue; "Emptied the Recycle Bin ($($i.Count) items, $mb MB)." } else { "$($i.Count) items, $mb MB."; $i | Select-Object -Last 20 | ForEach-Object { "  $($_.Name)" } }"""),
    "restore_file": ("bring something back from the Recycle Bin", {"name": "file or folder name"}, r"""
$b = (New-Object -ComObject Shell.Application).NameSpace(10); $i = @($b.Items() | Where-Object { $_.Name -like "*$($o.name)*" }) | Select-Object -Last 1
if (-not $i) { "Nothing called '$($o.name)' is in the Recycle Bin."; exit }
$to = Join-Path $b.GetDetailsOf($i,1) $i.Name; if ([IO.Path]::GetExtension($i.Path) -and -not [IO.Path]::GetExtension($to)) { $to += [IO.Path]::GetExtension($i.Path) }
if (Test-Path $to) { "Not restored: there is already something at $to."; exit }
Move-Item -LiteralPath $i.Path -Destination $to; if (Test-Path $to) { "Restored $to" } else { 'It could not be restored.' }"""),
    "read_picture": ("read the text in a picture or screenshot, on this laptop (no internet)", {"path": "picture file"}, WINRT + r"""
$p = (Resolve-Path ([string]$o.path)).Path
[void][Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]; [void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]; [void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$f = Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile]); $s = Wait-Op ($f.OpenAsync(0)) ([Windows.Storage.Streams.IRandomAccessStream])
$d = Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder]); $b = Wait-Op ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$r = Wait-Op ([Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages().RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult]); if ($r.Lines.Count) { $r.Lines | ForEach-Object { $_.Text } } else { 'No text found in it.' }"""),
    # ── printers, tasks, services ──
    "printers": ("printers; set the default one", {"default": "printer name, or empty to list"}, r"""
if ($o.default) { $p = Get-CimInstance Win32_Printer | Where-Object { $_.Name -like "*$($o.default)*" } | Select-Object -First 1; if ($p) { Invoke-CimMethod $p SetDefaultPrinter | Out-Null } else { "No printer like '$($o.default)'." } }
Get-CimInstance Win32_Printer | ForEach-Object { "$($_.Name)$(if ($_.Default) {' (default)'})$(if ($_.WorkOffline) {' offline'})" }"""),
    "print_file": ("print a file on the default printer", {"path": "file"}, r"""
if (-not (Test-Path ([string]$o.path))) { "Not found: $($o.path)"; exit }; Start-Process -FilePath ([string]$o.path) -Verb Print -WindowStyle Hidden; "Sent $($o.path) to $((Get-CimInstance Win32_Printer -Filter 'Default=True').Name)." """),
    "scheduled_tasks": ("programs Windows starts by itself on a schedule (not Windows' own)", {}, r"""
Get-ScheduledTask | Where-Object { $_.TaskPath -notlike '\Microsoft\*' } | ForEach-Object { $i = $_ | Get-ScheduledTaskInfo -ErrorAction SilentlyContinue; "$($_.TaskName): $($_.State), last $($i.LastRunTime), next $($i.NextRunTime)" }"""),
    "services": ("Windows services by name, or automatic ones that aren't running", {"name": "part of a name, or empty"}, r"""
$s = if ($o.name) { Get-CimInstance Win32_Service | Where-Object { "$($_.Name) $($_.DisplayName)" -like "*$($o.name)*" } } else { Get-CimInstance Win32_Service | Where-Object { $_.StartMode -eq 'Auto' -and $_.State -ne 'Running' } }
$s | Select-Object -First 25 | ForEach-Object { "$($_.DisplayName) ($($_.Name)): $($_.State), starts $($_.StartMode)" }"""),
    "new_desktop": ("virtual desktops: new, next, previous, close", {"action": "new, next, previous or close"}, r"""
Add-Type -Namespace J -Name K -MemberDefinition '[DllImport("user32.dll")] public static extern void keybd_event(byte k,byte s,uint f,int e);'
$v = @{new=0x44; next=0x27; previous=0x25; close=0x73}[[string]$o.action]; if (-not $v) { 'Say new, next, previous or close.'; exit }
foreach ($k in 0x5B,0x11,$v) { [J.K]::keybd_event($k,0,1,0) }; foreach ($k in $v,0x11,0x5B) { [J.K]::keybd_event($k,0,3,0) }; "Desktop: $($o.action)." """),
}


def _match(words: str) -> list[str]:
    want = set(re.findall(r"[a-z]{3,}", words.lower().replace("wi-fi", "wifi")))
    rank = []
    for n, (about, opts, _) in SKILLS.items():
        have = set(re.findall(r"[a-z]{3,}", (n.replace("_", " ") + " " + about + " " + " ".join(opts)).lower().replace("wi-fi", "wifi")))
        rank.append((len(want & have) + 2 * len(want & set(n.split("_"))), n))
    return [n for s, n in sorted(rank, reverse=True) if s > 0][:8]


def _line(n: str) -> str:
    about, opts, _ = SKILLS[n]
    return f"{n}: {about}" + (f" [options: {'; '.join(f'{k} = {v}' for k, v in opts.items())}]" if opts else "")


@tool("windows_skills",
      "Ready, tested Windows skills. Use one before writing your own PowerShell. skill = its name, options = its settings. Skills: "
      + ", ".join(SKILLS) + ". Not sure? skill='find', options={\"text\": \"what you want to do\"}.",
      {"skill": {"type": "string"}, "options": {"type": "object"}}, ["skill"], group="windows",
      confirm=lambda a, ctx: "Empty the Recycle Bin? What's in it is then gone for good." if a.get("skill") == "recycle_bin" and
      str((a.get("options") or {}).get("action")).lower() == "empty" else None)
def windows_skills(ctx, skill: str, options: dict | None = None):
    name = re.sub(r"[^a-z]+", "_", (skill or "").lower()).strip("_")
    options = options if isinstance(options, dict) else {}
    if name not in SKILLS:
        found = _match(" ".join([skill if name != "find" else "", *map(str, options.values())]))
        return ("Skills that fit:\n" if name == "find" else f"There's no skill called {skill!r}. Closest:\n") + \
            "\n".join(_line(n) for n in found or SKILLS)
    about, opts, script = SKILLS[name]
    options = {k.lower(): (v.strip().lower() if k.lower() in ("state", "action", "mode", "on") and isinstance(v, str) else v)
               for k, v in options.items() if v not in (None, "")}
    for k in ("path", "folder", "target"):
        if isinstance(options.get(k), str) and not re.match(r"\w+://", options[k]):
            from .files import resolve
            options[k] = str(resolve(options[k]))
    unknown = [k for k in options if k not in opts]
    if unknown:
        return f"Error: {name} has no option {', '.join(unknown)}. {_line(name)}"
    full = ("$ProgressPreference='SilentlyContinue'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
            "$o = $env:JUNIOR_OPTIONS | ConvertFrom-Json\n" + script)
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand",
                            base64.b64encode(full.encode("utf-16-le")).decode()], capture_output=True, encoding="utf-8",
                           errors="replace", timeout=600 if name == "virus_scan" else 100, creationflags=0x08000000,
                           env={**os.environ, "JUNIOR_OPTIONS": json.dumps(options)})
    except subprocess.TimeoutExpired:
        return f"Error: {name} took too long."
    out, err = (r.stdout or "").strip(), (r.stderr or "").strip()
    if err:
        err = " ".join(re.sub(r"<[^>]+>|_x000D__x000A_|#< CLIXML", " ", err).split())[:500]
    if not out:
        return f"Error: {name} didn't work: {err}" if err else "Nothing found."
    return out + (f"\n(Windows also said: {err[:250]})" if err else "")
