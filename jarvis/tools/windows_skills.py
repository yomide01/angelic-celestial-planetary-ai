"""`windows_skills`: a library of Windows know-how that works the first time.

A model that writes its own PowerShell for "join my Wi-Fi" or "why did it crash" gets it wrong half the time. These are
ready, tested recipes: the model picks one by name and fills in the options. Everything here works without administrator
rights, says what it really found or changed, and reads the setting back after changing it.
"""
from __future__ import annotations

import base64
import html
import json
import os
import re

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
if (-not $r) { "Error: this laptop has no $kind radio."; exit }
if ($o.state -in 'on','off') { $said = Wait-Op ($r.SetStateAsync($o.state)) ([Windows.Devices.Radios.RadioAccessStatus]); Start-Sleep 2
$r = (Wait-Op ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])) | Where-Object { $_.Kind -eq $kind } | Select-Object -First 1
if ("$($r.State)" -ne $o.state) { "Error: $kind didn't switch (Windows said: $said)." } }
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
if (-not $p) { "Error: this laptop has no saved network like '$($o.name)'. The user has to type its password once in the Wi-Fi menu."; exit }
$said = (netsh wlan connect name="$p") -join ' '; $now = ''
foreach ($i in 1..8) { Start-Sleep 2; $w = netsh wlan show interfaces; $now = "$($w | Select-String '^\s+Profile\s+: (.+?)\s*$' | Select-Object -First 1 | ForEach-Object { $_.Matches[0].Groups[1].Value })"; if ($now -eq $p -and ($w -match '^\s+State\s+: connected')) { "Connected to $p."; exit } }
"Error: not connected to $p (now: $(if ($now) { $now } else { 'no network' })). Windows said: $($said.Trim())" """),
    "wifi_saved": ("Wi-Fi networks this laptop remembers", {}, r"""
netsh wlan show profiles | Select-String ':\s(.+)$' | ForEach-Object { $_.Matches[0].Groups[1].Value.Trim() }"""),
    "bluetooth": ("Bluetooth on / off / status", {"state": "on, off or status"}, "$kind = 'Bluetooth'\n" + RADIO),
    "wifi": ("Wi-Fi on / off / status (off cuts the internet, and with it the online models)", {"state": "on, off or status"},
             "$kind = 'WiFi'\n" + RADIO),
    "bluetooth_devices": ("paired Bluetooth devices, which are connected now, and whether their drivers work", {}, r"""
Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -like 'BTHENUM\DEV*' -or $_.InstanceId -like 'BTHLE\DEV*' } | ForEach-Object { $c = (Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName '{83DA6326-97A6-4088-9453-A1923F573B29} 15' -ErrorAction SilentlyContinue).Data; "$($_.FriendlyName): $(if ($c) {'connected'} else {'not connected now'}), driver $($_.Status)" }"""),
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
Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue | Where-Object { $_.RemoteAddress -notin '127.0.0.1','::1' } | Group-Object { $q = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue; if ($q) { $q.ProcessName } else { 'a program that has just ended' } } | Sort-Object Count -Descending | Select-Object -First 15 | ForEach-Object { "$($_.Name): $($_.Count) connections" }"""),
    "hotspot": ("share this laptop's internet (mobile hotspot) on / off / status", {"state": "on, off or status"}, WINRT + r"""
$net = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetInternetConnectionProfile()
if (-not $net) { 'Error: there is no internet connection to share.'; exit }
$m = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]::CreateFromConnectionProfile($net)
$t = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult]
if ($o.state -eq 'on') { [void](Wait-Op ($m.StartTetheringAsync()) $t) } elseif ($o.state -eq 'off') { [void](Wait-Op ($m.StopTetheringAsync()) $t) }
if ($o.state -in 'on','off') { Start-Sleep 2; if ("$($m.TetheringOperationalState)" -ne $o.state) { "Error: the hotspot didn't switch $($o.state)." } }
"Hotspot is $($m.TetheringOperationalState), name '$($m.GetCurrentAccessPointConfiguration().Ssid)', $($m.ClientCount) connected." """),
    # ── how Windows looks and behaves ──
    "dark_mode": ("dark or light colours for Windows and apps", {"state": "on (dark), off (light) or status"}, r"""
$k = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize'
if ($o.state -in 'on','off') { $v = [int]($o.state -eq 'off'); Set-ItemProperty $k AppsUseLightTheme $v; Set-ItemProperty $k SystemUsesLightTheme $v
Add-Type -Namespace J -Name U -MemberDefinition '[DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern IntPtr SendMessageTimeout(IntPtr h,uint m,IntPtr w,string l,uint f,uint t,out IntPtr r);'
$x = [IntPtr]::Zero; [void][J.U]::SendMessageTimeout([IntPtr]0xffff, 0x1A, [IntPtr]::Zero, 'ImmersiveColorSet', 2, 3000, [ref]$x) }
if ((Get-ItemProperty $k).AppsUseLightTheme -eq 0) { 'Dark mode.' } else { 'Light mode.' }"""),
    "file_extensions": ("show or hide file endings such as .pdf in File Explorer", {"state": "show, hide or status"}, EXPLORER_FLAG + r"""
if ($o.state -in 'show','hide') { Set-ItemProperty $k HideFileExt ([int]($o.state -eq 'hide'))""" + REFRESH + r"""}
if ((Get-ItemProperty $k).HideFileExt -eq 0) { 'File endings are shown.' } else { 'File endings are hidden.' }"""),
    "hidden_files": ("show or hide hidden files in File Explorer", {"state": "show, hide or status"}, EXPLORER_FLAG + r"""
if ($o.state -in 'show','hide') { Set-ItemProperty $k Hidden (1 + [int]($o.state -eq 'hide'))""" + REFRESH + r"""}
if ((Get-ItemProperty $k).Hidden -eq 1) { 'Hidden files are shown.' } else { 'Hidden files stay hidden.' }"""),
    "screens": ("what the laptop shows on a second screen or projector", {"mode": "laptop, duplicate, extend, second or status"}, r"""
$m = @{laptop='/internal'; duplicate='/clone'; extend='/extend'; second='/external'}[[string]$o.mode]
if ($m -and $o.mode -ne 'laptop' -and @(Get-PnpDevice -Class Monitor -PresentOnly -ErrorAction SilentlyContinue).Count -lt 2) { "Error: no second screen is connected, so there's nothing to switch to." } elseif ($m) { Start-Process DisplaySwitch.exe $m; Start-Sleep 3 }
Add-Type -AssemblyName System.Windows.Forms; [Windows.Forms.Screen]::AllScreens | ForEach-Object { "$($_.DeviceName.Trim('\','.')): $($_.Bounds.Width)x$($_.Bounds.Height)$(if ($_.Primary) {' (main)'})" }"""),
    "screen_off": ("turn the screen off without sleeping (moving the mouse brings it back)", {}, r"""
Add-Type -Namespace J -Name U -MemberDefinition '[DllImport("user32.dll")] public static extern bool PostMessage(int h,int m,int w,int l);'
if ([J.U]::PostMessage(0xffff, 0x112, 0xF170, 2)) { 'Told the screen to turn off.' } else { "Error: Windows didn't take the message to turn the screen off." }"""),
    "notify": ("show a Windows notification", {"title": "title", "text": "message"}, r"""
Add-Type -AssemblyName System.Windows.Forms; $n = New-Object Windows.Forms.NotifyIcon; $n.Icon = [Drawing.SystemIcons]::Information; $n.Visible = $true
$n.ShowBalloonTip(8000, "$(if ($o.title) { $o.title } else { 'Junior' })", [string]$o.text, 'Info'); Start-Sleep 6; $n.Dispose(); 'Notification sent (Focus assist, if it is on, hides it in the notification centre).'"""),
    # ── power ──
    "sleep_after": ("minutes before the screen goes off or the laptop sleeps", {"screen": "minutes, 0 = never", "sleep": "minutes, 0 = never", "on": "battery, charger or both"}, r"""
$w = switch ($o.on) { 'battery' { ,'dc' } 'charger' { ,'ac' } default { 'ac','dc' } }
foreach ($x in $w) { if ($null -ne $o.screen) { powercfg /change "monitor-timeout-$x" ([int]$o.screen) }; if ($null -ne $o.sleep) { powercfg /change "standby-timeout-$x" ([int]$o.sleep) } }
foreach ($q in @(('Screen off','SUB_VIDEO','VIDEOIDLE',$o.screen),('Sleep','SUB_SLEEP','STANDBYIDLE',$o.sleep))) { $v = @(powercfg /q SCHEME_CURRENT $q[1] $q[2] | Select-String 'Power Setting Index: 0x(\w+)' | ForEach-Object { [Convert]::ToInt32($_.Matches[0].Groups[1].Value,16)/60 }); if ($null -ne $q[3]) { foreach ($x in $w) { if ($v[[int]($x -eq 'dc')] -ne [int]$q[3]) { "Error: '$($q[0])' wasn't changed to $($q[3]) min." } } }; "$($q[0]): after $($v[0]) min on the charger, $($v[1]) min on battery (0 = never)" }"""),
    "lid": ("what closing the lid does", {"action": "nothing, sleep, hibernate, shutdown or status", "on": "battery, charger or both"}, r"""
$v = @{nothing=0; sleep=1; hibernate=2; shutdown=3}[[string]$o.action]; $g = '4f971e89-eebd-4455-a8de-9e59040e7347','5ca83367-6e45-459f-a27b-476b1d01c936'
if ($null -ne $v) { if ($o.on -ne 'battery') { powercfg /setacvalueindex SCHEME_CURRENT $g[0] $g[1] $v }; if ($o.on -ne 'charger') { powercfg /setdcvalueindex SCHEME_CURRENT $g[0] $g[1] $v }; powercfg /setactive SCHEME_CURRENT }
$n = 'nothing','sleep','hibernate','shut down'; $p = @(powercfg /qh SCHEME_CURRENT $g[0] $g[1] | Select-String 'Power Setting Index: 0x(\w+)' | ForEach-Object { [Convert]::ToInt32($_.Matches[0].Groups[1].Value,16) })
if ($p.Count -lt 2) { "Error: Windows doesn't say what closing the lid does."; exit }
if ($null -ne $v -and (($o.on -ne 'battery' -and $p[0] -ne $v) -or ($o.on -ne 'charger' -and $p[1] -ne $v))) { "Error: the setting wasn't changed." }
"Closing the lid: $($n[$p[0]]) on the charger, $($n[$p[1]]) on battery." """),
    "power_plan": ("power plans: see them or switch", {"name": "balanced, power saver, high performance or empty to list"}, r"""
$all = powercfg /list | Select-String 'GUID: (\S+)\s+\((.+)\)' | ForEach-Object { [pscustomobject]@{ id=$_.Matches[0].Groups[1].Value; name=$_.Matches[0].Groups[2].Value; on=$_.Line.Trim().EndsWith('*') } }
if ($o.name) { $p = $all | Where-Object { $_.name -like "*$($o.name)*" } | Select-Object -First 1; if ($p) { powercfg /setactive $p.id; if ((powercfg /getactivescheme) -match [regex]::Escape($p.id)) { "Now: $($p.name)" } else { "Error: the plan didn't change to $($p.name)." }; exit } else { "Error: this laptop has no plan like '$($o.name)'." } }
$all | ForEach-Object { "$($_.name)$(if ($_.on) {'  <- in use'})" }"""),
    "battery_health": ("how worn the battery is", {}, r"""
$f = "$env:TEMP\junior_battery_$PID.xml"; powercfg /batteryreport /xml /output $f | Out-Null; if (-not (Test-Path $f)) { 'Error: Windows made no battery report.'; exit }; [xml]$x = Get-Content $f; [IO.File]::Delete($f); if (-not $x.BatteryReport.Batteries.Battery) { 'This laptop reports no battery.'; exit }; $x.BatteryReport.Batteries.Battery | ForEach-Object { "$($_.Id): holds $([math]::Round(100*$_.FullChargeCapacity/$_.DesignCapacity))% of what it did when new ($($_.FullChargeCapacity) of $($_.DesignCapacity) mWh), $(if ([int]$_.CycleCount) { "$($_.CycleCount) charge cycles" } else { 'charge cycles not counted by this battery' })" }"""),
    # ── health and problems ──
    "health_check": ("a full check-up: disk, space, memory, crashes, restart needed, antivirus, uptime", {}, r"""
$os = Get-CimInstance Win32_OperatingSystem; $up = (Get-Date) - $os.LastBootUpTime
"On for $($up.Days) days $($up.Hours) h. Memory free: $([math]::Round($os.FreePhysicalMemory/1MB,1)) of $([math]::Round($os.TotalVisibleMemorySize/1MB,1)) GB."
Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object { "Drive $($_.DeviceID) $([math]::Round($_.FreeSpace/1GB)) GB free of $([math]::Round($_.Size/1GB)) GB$(if ($_.FreeSpace/$_.Size -lt .1) {'  <- NEARLY FULL'})" }
Get-PhysicalDisk -ErrorAction SilentlyContinue | ForEach-Object { "Disk $($_.FriendlyName) ($($_.MediaType)): $($_.HealthStatus)" }
$r = (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') -or (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired'); "Restart needed for updates: $(if ($r) {'YES'} else {'no'})"
try { $d = Get-MpComputerStatus -ErrorAction Stop; "Antivirus: protection $(if ($d.RealTimeProtectionEnabled) {'on'} else {'OFF'}), definitions $($d.AntivirusSignatureAge) days old, last quick scan $($d.QuickScanEndTime)" } catch { 'Antivirus: Windows Defender gave no answer' }
$e = @(Get-WinEvent -FilterHashtable @{LogName='System'; Id=41,6008,1001; StartTime=(Get-Date).AddDays(-14)} -ErrorAction SilentlyContinue | Where-Object { $_.ProviderName -match 'Kernel-Power|EventLog|BugCheck|WER-SystemErrorReporting' }); $c = ($e | Group-Object Id | Measure-Object Count -Maximum).Maximum; "Sudden shutdowns or blue screens in 14 days: $([int]$c)$(if ($e.Count) { ', last ' + $e[0].TimeCreated.ToString('ddd d MMM HH:mm') })"
$a = @(Get-WinEvent -FilterHashtable @{LogName='Application'; ProviderName='Application Error','Application Hang'; StartTime=(Get-Date).AddDays(-7)} -ErrorAction SilentlyContinue); "Apps that crashed or froze in 7 days: $($a.Count)"; $a | Group-Object { $_.Properties[0].Value } | Sort-Object Count -Descending | Select-Object -First 4 | ForEach-Object { "  $($_.Name): $($_.Count)" }
'Using most memory: ' + ((Get-Process | Group-Object ProcessName | ForEach-Object { [pscustomobject]@{n=$_.Name; m=($_.Group | Measure-Object WorkingSet64 -Sum).Sum/1MB} } | Sort-Object m -Descending | Select-Object -First 5 | ForEach-Object { "$($_.n) $([int]$_.m) MB" }) -join ', ')"""),
    "recent_errors": ("what Windows logged as errors lately, grouped", {"hours": "how far back, default 24"}, r"""
$h = if ($o.hours) { [int]$o.hours } else { 24 }
Get-WinEvent -FilterHashtable @{LogName='System','Application'; Level=1,2; StartTime=(Get-Date).AddHours(-$h)} -ErrorAction SilentlyContinue | Group-Object ProviderName, Id | Sort-Object Count -Descending | Select-Object -First 12 | ForEach-Object { $g = $_.Group[0]; "$($_.Count)x $($g.ProviderName) ($($g.Id)), last $($g.TimeCreated.ToString('ddd HH:mm')): $((($g.Message -split "`n")[0]).Trim())" }"""),
    "sleep_history": ("when the laptop slept, woke up, started and shut down", {}, r"""
$n = @{1='woke up'; 42='went to sleep'; 6005='started'; 6006='shut down'; 6008='was cut off suddenly before this'; 41='restarted without shutting down properly'}
Get-WinEvent -FilterHashtable @{LogName='System'; Id=1,41,42,6005,6006,6008; StartTime=(Get-Date).AddDays(-4)} -ErrorAction SilentlyContinue | Where-Object { $_.ProviderName -match $(if ($_.Id -eq 1) {'Power-Troubleshooter'} elseif ($_.Id -in 41,42) {'Kernel-Power'} else {'EventLog'}) } | Select-Object -First 25 | ForEach-Object { "$($_.TimeCreated.ToString('ddd d MMM HH:mm'))  $($n[[int]$_.Id])" }"""),
    "virus_scan": ("Windows Defender quick scan, or scan one file or folder", {"path": "file or folder; empty = quick scan"}, r"""
$c = Get-ChildItem "$env:ProgramData\Microsoft\Windows Defender\Platform\*\MpCmdRun.exe","$env:ProgramFiles\Windows Defender\MpCmdRun.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
if (-not $c) { 'Error: Windows Defender is not on this laptop.'; exit }
if ($o.path -and -not (Test-Path -LiteralPath $o.path)) { "Error: not found: $($o.path)"; exit }
$r = if ($o.path) { & $c.FullName -Scan -ScanType 3 -File ([string]$o.path) -DisableRemediation } else { & $c.FullName -Scan -ScanType 1 }
if ($LASTEXITCODE -eq 2) { 'Threats were FOUND:' } elseif ($LASTEXITCODE) { "Error: the scan didn't finish (code $LASTEXITCODE)." }
($r | Select-Object -Last 6) -join "`n" """),
    "problem_devices": ("hardware or drivers that aren't working", {}, r"""
$b = @(Get-CimInstance Win32_PnPEntity | Where-Object { $_.ConfigManagerErrorCode -notin 0,22 }); if ($b) { $b | ForEach-Object { "$($_.Name): error $($_.ConfigManagerErrorCode)" } } else { 'Every device works.' }"""),
    # ── apps ──
    "startup_apps": ("programs that start with Windows: list, or turn one off / on", {"name": "program", "state": "on, off or empty to list"}, r"""
$ok = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run'
$run = Get-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
if ($o.name -and $o.state -in 'on','off') { $n = $run.Property | Where-Object { $_ -like "*$($o.name)*" } | Select-Object -First 1
if (-not $n) { "Error: no startup program of yours is called '$($o.name)' (ones for all users need an administrator)."; exit }
if (-not (Test-Path $ok)) { New-Item $ok -Force | Out-Null }
$b = [byte[]]::new(12); $b[0] = if ($o.state -eq 'on') { 2 } else { 3 }; Set-ItemProperty $ok $n $b -Type Binary }
$s = Get-Item $ok -ErrorAction SilentlyContinue
foreach ($n in $run.Property) { $v = if ($s) { $s.GetValue($n) }; "$n`: $(if ($v -and ($v[0] % 2)) {'off'} else {'on'})" }
foreach ($q in @(('HKLM:\Software\Microsoft\Windows\CurrentVersion\Run','Run'),('HKLM:\Software\Wow6432Node\Microsoft\Windows\CurrentVersion\Run','Run32'))) { $a = Get-Item "HKLM:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\$($q[1])" -ErrorAction SilentlyContinue
foreach ($n in (Get-Item $q[0] -ErrorAction SilentlyContinue).Property) { $v = if ($a) { $a.GetValue($n) }; "$n`: $(if ($v -and ($v[0] % 2)) {'off'} else {'on'}), for all users" } }
$a = Get-Item "$(Split-Path $ok)\StartupFolder" -ErrorAction SilentlyContinue
Get-ChildItem "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup" -Filter *.lnk | ForEach-Object { $v = if ($a) { $a.GetValue($_.Name) }; "$($_.BaseName): $(if ($v -and ($v[0] % 2)) {'off'} else {'on'}), shortcut in the Startup folder" }"""),
    "default_apps": ("which program opens web pages, PDFs, pictures, videos...", {}, r"""
Add-Type -Namespace J -Name A -MemberDefinition '[DllImport("shlwapi.dll",CharSet=CharSet.Unicode)] public static extern int AssocQueryString(int f,int s,string a,string x,System.Text.StringBuilder o,ref uint n);'
foreach ($e in 'http','.pdf','.jpg','.png','.mp4','.mp3','.txt','.docx','.zip','.html') { $n = [uint32]500; $t = New-Object Text.StringBuilder 500; $r = [J.A]::AssocQueryString(0, 4, $e, [NullString]::Value, $t, [ref]$n); "$e -> $(if ($r -eq 0 -and $t.Length) { $t } else { 'no program' })" }"""),
    "shortcut": ("put a shortcut on the Desktop (or elsewhere)", {"target": "program, file, folder or web address", "name": "shortcut name", "folder": "where, default Desktop"}, r"""
$d = if ($o.folder) { [string]$o.folder } else { [Environment]::GetFolderPath('Desktop') }; $t = [string]$o.target
if ("$($o.name)" -match '[<>:"/\\|?*]') { "Error: a name can't contain < > : / \ | ? *"; exit }; if (-not (Test-Path -LiteralPath $d -PathType Container)) { "Error: there is no folder $d."; exit }
if (Test-Path -LiteralPath (Join-Path $d "$($o.name).$(if ($t -match '^https?://') {'url'} else {'lnk'})")) { "Error: there is already a shortcut called '$($o.name)' in $d. Pick another name."; exit }
if ($t -match '^https?://') { $f = Join-Path $d "$($o.name).url"; "[InternetShortcut]`r`nURL=$t" | Set-Content -LiteralPath $f -Encoding ascii } else { if (-not (Test-Path -LiteralPath $t)) { "Error: not found: $t"; exit }; $f = Join-Path $d "$($o.name).lnk"; $x = "$env:TEMP\junior$PID.lnk"; $l = (New-Object -ComObject WScript.Shell).CreateShortcut($x); $l.TargetPath = $env:windir; $l.Save()
$x = (Get-Item $x).FullName; $sh = New-Object -ComObject Shell.Application; $l = $sh.NameSpace((Split-Path $x)).ParseName((Split-Path $x -Leaf)).GetLink; $l.Path = $t; if (Test-Path -LiteralPath $t -PathType Leaf) { $l.WorkingDirectory = Split-Path $t }; $l.Save()
$is = $sh.NameSpace((Split-Path $x)).ParseName((Split-Path $x -Leaf)).GetLink.Path; if ($is -eq $t) { [IO.File]::Move($x, $f) } else { [IO.File]::Delete($x) } }
if (Test-Path -LiteralPath $f) { "Made $f" } else { 'Error: the shortcut was not made.' }"""),
    # ── files ──
    "search_inside": ("find files that contain some words", {"text": "words to find", "folder": "where, default Documents", "types": "e.g. *.txt,*.py (default: all text files)"}, r"""
$d = if ($o.folder) { [string]$o.folder } else { [Environment]::GetFolderPath('MyDocuments') }
if (-not (Test-Path -LiteralPath $d)) { "Error: not found: $d"; exit }
$t = if ($o.types) { "$($o.types)" -split '[\s,;]+' | Where-Object { $_ } | ForEach-Object { if ($_ -match '[*?]') { $_ } else { '*.' + $_.TrimStart('.') } } } else { '*.txt','*.md','*.csv','*.log','*.json','*.html','*.css','*.js','*.ts','*.py','*.ps1','*.yaml','*.yml','*.xml','*.ini','*.mq5','*.sql' }
$n = 0; Get-ChildItem -LiteralPath $d -Recurse -File -Include $t -ErrorAction SilentlyContinue | Where-Object { $_.Length -lt 5MB -and $_.FullName -notmatch '\\(node_modules|\.venv|\.git)\\' } | Select-String -SimpleMatch ([string]$o.text) -List -ErrorAction SilentlyContinue | Select-Object -First 40 | ForEach-Object { $n++; $l = $_.Line.Trim(); "$($_.Path) (line $($_.LineNumber)): $($l.Substring(0,[math]::Min(120,$l.Length)))" }; if (-not $n) { "No text file in $d contains '$($o.text)' (looked in $($t -join ' '); not in Word, Excel or PDF files, nor in files over 5 MB)." }"""),
    "recent_files": ("files and folders opened lately", {"count": "default 20"}, r"""
$s = (New-Object -ComObject Shell.Application).NameSpace("$env:APPDATA\Microsoft\Windows\Recent"); $n = if ($o.count) { [int]$o.count } else { 20 }
Get-ChildItem "$env:APPDATA\Microsoft\Windows\Recent" -Filter *.lnk | Sort-Object LastWriteTime -Descending | Select-Object -First $n | ForEach-Object { "$($_.LastWriteTime.ToString('ddd d MMM HH:mm'))  $($t = try { $s.ParseName($_.Name).GetLink.Path } catch {}; if ($t) { $t } else { $_.BaseName })" }"""),
    "temp_files": ("space taken by temporary files; clean = clear the ones older than 3 days", {"action": "check or clean"}, r"""
$f = @(Get-ChildItem $env:TEMP -Recurse -File -Force -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-3) -and $_.CreationTime -lt (Get-Date).AddDays(-3) -and $_.FullName -notmatch '\\claude\\' }); $mb = [math]::Round(($f | Measure-Object Length -Sum).Sum/1MB)
if ($o.action -ne 'clean') { "$($f.Count) old temporary files, $mb MB."; exit }
$g = 0; foreach ($x in $f) { try { [IO.File]::Delete($x.FullName); $g += $x.Length } catch {} }; "Cleared $([math]::Round($g/1MB)) MB of old temporary files (files in use were left)." """),
    "recycle_bin": ("what is in the Recycle Bin; empty = delete it for good", {"action": "check or empty"}, r"""
$b = (New-Object -ComObject Shell.Application).NameSpace(10); $i = @($b.Items()); $mb = [math]::Round(($i | ForEach-Object { if (Test-Path -LiteralPath $_.Path -PathType Container) { (Get-ChildItem -LiteralPath $_.Path -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum } else { $_.Size } } | Measure-Object -Sum).Sum/1MB)
if ($o.action -eq 'empty') { Clear-RecycleBin -Force -ErrorAction SilentlyContinue; Start-Sleep 1; $left = @($b.Items()).Count; if ($left) { "Error: $left of $($i.Count) items are still in the Recycle Bin." } else { "Emptied the Recycle Bin ($($i.Count) items, $mb MB)." } } else { "$($i.Count) items, $mb MB."; $i | Select-Object -Last 20 | ForEach-Object { "  $($_.Name)" } }"""),
    "restore_file": ("bring something back from the Recycle Bin", {"name": "file or folder name"}, r"""
$b = (New-Object -ComObject Shell.Application).NameSpace(10); $q = [WildcardPattern]::Escape([string]$o.name); $q0 = [WildcardPattern]::Escape([IO.Path]::GetFileNameWithoutExtension([string]$o.name))
$i = @($b.Items() | Where-Object { $_.Name -like "*$q*" -or $_.Name -eq $q0 -and [IO.Path]::GetExtension($_.Path) -eq [IO.Path]::GetExtension([string]$o.name) } | Sort-Object { $_.ExtendedProperty('System.Recycle.DateDeleted') }) | Select-Object -Last 1
if (-not $i) { "Error: nothing called '$($o.name)' is in the Recycle Bin."; exit }
$to = Join-Path $b.GetDetailsOf($i,1) $i.Name; $x = [IO.Path]::GetExtension($i.Path); if ($x -and -not $to.EndsWith($x, 'OrdinalIgnoreCase')) { $to += $x }; $from = $i.Path
if (Test-Path -LiteralPath $to) { "Error: not restored: there is already something at $to."; exit }
[void](New-Item (Split-Path $to) -ItemType Directory -Force); Move-Item -LiteralPath $from -Destination $to
if ((Test-Path -LiteralPath $to) -and -not (Test-Path -LiteralPath $from)) { Remove-Item -LiteralPath (Join-Path (Split-Path $from) ((Split-Path $from -Leaf) -replace '^\$R','$I')) -Force -ErrorAction SilentlyContinue; "Restored $to" } else { 'Error: it could not be restored.' }"""),
    "read_picture": ("read the text in a picture or screenshot, on this laptop (no internet)", {"path": "picture file"}, WINRT + r"""
if (-not (Test-Path -LiteralPath $o.path -PathType Leaf)) { "Error: not found: $($o.path)"; exit }; $p = [string]$o.path
[void][Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]; [void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]; [void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$f = Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile]); $s = Wait-Op ($f.OpenAsync(0)) ([Windows.Storage.Streams.IRandomAccessStream])
$d = Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder]); $b = Wait-Op ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$r = Wait-Op ([Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages().RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult]); if ($r.Lines.Count) { $r.Lines | ForEach-Object { $_.Text } } else { 'No text found in it.' }"""),
    # ── printers, tasks, services ──
    "printers": ("printers; set the default one", {"default": "printer name, or empty to list"}, r"""
if ($o.default) { $p = Get-CimInstance Win32_Printer | Where-Object { $_.Name -like "*$($o.default)*" } | Select-Object -First 1; if ($p) { $r = Invoke-CimMethod $p SetDefaultPrinter; if ($r.ReturnValue -or (Get-CimInstance Win32_Printer -Filter 'Default=True').Name -ne $p.Name) { "Error: Windows didn't make $($p.Name) the default." } } else { "Error: no printer like '$($o.default)'." } }
Get-CimInstance Win32_Printer | ForEach-Object { "$($_.Name)$(if ($_.Default) {' (default)'})$(if ($_.WorkOffline) {' offline'})" }"""),
    "print_file": ("print a file on the default printer", {"path": "file"}, r"""
if (-not (Test-Path -LiteralPath $o.path -PathType Leaf)) { "Error: not found: $($o.path)"; exit }; $p = Get-CimInstance Win32_Printer -Filter 'Default=True'; if (-not $p) { 'Error: this laptop has no default printer.'; exit }
try { Start-Process -FilePath ([string]$o.path) -Verb Print -WindowStyle Hidden -ErrorAction Stop } catch { "Error: no program on this laptop prints this kind of file by itself: $($_.Exception.Message)"; exit }
"Asked Windows to print $($o.path) on $($p.Name)$(if ($p.WorkOffline) {', which is OFFLINE'}). Not checked that paper came out." """),
    "scheduled_tasks": ("programs Windows starts by itself on a schedule (not Windows' own)", {}, r"""
Get-ScheduledTask | Where-Object { $_.TaskPath -notlike '\Microsoft\*' } | ForEach-Object { $i = $_ | Get-ScheduledTaskInfo -ErrorAction SilentlyContinue; "$($_.TaskName): $($_.State), last $(if ($i.LastRunTime.Year -gt 2000) { $i.LastRunTime } else { 'never' }), next $(if ($i.NextRunTime) { $i.NextRunTime } else { 'not planned' })" }"""),
    "services": ("Windows services by name, or automatic ones that aren't running", {"name": "part of a name, or empty"}, r"""
$s = if ($o.name) { Get-CimInstance Win32_Service | Where-Object { "$($_.Name) $($_.DisplayName)" -like "*$($o.name)*" } } else { Get-CimInstance Win32_Service | Where-Object { $_.StartMode -eq 'Auto' -and $_.State -ne 'Running' } }
$s | Select-Object -First 25 | ForEach-Object { "$($_.DisplayName) ($($_.Name)): $($_.State), starts $($_.StartMode)" }"""),
    "new_desktop": ("virtual desktops: new, next, previous, close", {"action": "new, next, previous or close"}, r"""
Add-Type -Namespace J -Name K -MemberDefinition '[DllImport("user32.dll")] public static extern void keybd_event(byte k,byte s,uint f,int e);'
$v = @{new=0x44; next=0x27; previous=0x25; close=0x73}[[string]$o.action]; if (-not $v) { 'Error: say new, next, previous or close.'; exit }
function Get-Desks { $b = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\VirtualDesktops' -ErrorAction SilentlyContinue).VirtualDesktopIDs; if ($b) { $b.Length / 16 } else { 1 } }
$was = Get-Desks
foreach ($k in 0x5B,0x11,$v) { [J.K]::keybd_event($k,0,1,0) }; foreach ($k in $v,0x11,0x5B) { [J.K]::keybd_event($k,0,3,0) }; Start-Sleep 1; $is = Get-Desks
if (($o.action -eq 'new' -and $is -le $was) -or ($o.action -eq 'close' -and $is -ge $was)) { "Error: Windows still has $is desktop(s): '$($o.action)' didn't happen." } else { "Pressed the keys for '$($o.action)'; there are $is desktop(s) now." }"""),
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


# options a skill can't do without
NEEDS = {"wifi_connect": ("name",), "shortcut": ("target", "name"), "search_inside": ("text",), "restore_file": ("name",),
         "read_picture": ("path",), "print_file": ("path",), "notify": ("text",), "new_desktop": ("action",)}
SAME = {"true": ("on", "show"), "yes": ("on", "show"), "enable": ("on", "show"), "enabled": ("on", "show"), "dark": ("on",),
        "false": ("off", "hide"), "no": ("off", "hide"), "disable": ("off", "hide"), "disabled": ("off", "hide"), "light": ("off",),
        "shut down": ("shutdown",), "clone": ("duplicate",), "mirror": ("duplicate",), "external": ("second",), "internal": ("laptop",),
        "delete": ("empty",), "clear": ("empty", "clean"), "ac": ("charger",), "dc": ("battery",), "never": ("0",)}


def _settle(skill, options) -> tuple[str, dict, str]:
    """(the skill's real name, its options cleaned up, what's wrong with them). The question before emptying the bin uses
    this too, so another spelling can't slip past it."""
    name = re.sub(r"[^a-z]+", "_", str(skill or "").lower()).strip("_")
    given = {str(k).strip().lower(): v for k, v in (options if isinstance(options, dict) else {}).items() if v not in (None, "")}
    if name not in SKILLS:
        return name, given, ""
    opts, out = SKILLS[name][1], {}
    for k, v in given.items():
        if k not in opts:
            return name, given, f"{name} has no option {k}. {_line(name)}"
        if k in ("state", "action", "mode", "on"):
            can = [x.strip() for x in re.split(r",|\bor\b", re.sub(r"\(.*?\)", "", opts[k])) if x.strip() and "empty to" not in x]
            v = str(v).strip().lower()
            v = next((x for x in SAME.get(v, ()) if x in can), v)
            if v not in can:
                if v in ("status", "list", "get", "check", "show"):      # only looking: that's what no option does
                    continue
                return name, given, f"{k} can't be {v!r} for {name}; it is {opts[k]}."
        elif k in ("screen", "sleep", "hours", "count"):
            n = re.fullmatch(r"(\d+)(\.0+)?( ?(m|min|mins|minutes|h|hours))?", "0" if str(v).strip().lower() == "never" else str(v).strip().lower())
            if not n:
                return name, given, f"{k} must be a whole number for {name}, not {v!r}."
            v = int(n[1]) * (60 if k in ("screen", "sleep") and (n[4] or "").startswith("h") else 1)
        out[k] = v
    missing = [k for k in NEEDS.get(name, ()) if k not in out]
    return name, out, f"{name} needs {' and '.join(missing)}. {_line(name)}" if missing else ""


@tool("windows_skills",
      "Ready, tested Windows skills. Use one before writing your own PowerShell. skill = its name, options = its settings. Skills: "
      + ", ".join(SKILLS) + ". Not sure? skill='find', options={\"text\": \"what you want to do\"}.",
      {"skill": {"type": "string"}, "options": {"type": "object"}}, ["skill"], group="windows",
      confirm=lambda a, ctx: "Empty the Recycle Bin? What's in it is then gone for good." if
      (got := _settle(a.get("skill"), a.get("options")))[0] == "recycle_bin" and got[1].get("action") == "empty" else None)
def windows_skills(ctx, skill: str, options: dict | None = None):
    name, options, wrong = _settle(skill, options)
    if name not in SKILLS:
        found = _match(" ".join([skill if name != "find" else "", *map(str, options.values())]))
        return ("Skills that fit:\n" if name == "find" else f"Error: there's no skill called {skill!r}. Closest:\n") + \
            "\n".join(_line(n) for n in found or SKILLS)
    if wrong:
        return f"Error: {wrong}"
    from ..util import run_process
    from .files import resolve
    for k in ("path", "folder", "target"):
        if isinstance(options.get(k), str) and not re.match(r"\w+://", options[k]):
            options[k] = str(resolve(options[k]))
    full = ("$ProgressPreference='SilentlyContinue'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
            "$o = $env:JUNIOR_OPTIONS | ConvertFrom-Json\n" + SKILLS[name][2])
    # stops with everything it started when the user says stop or the time is up
    code, out, err = run_process(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand",
                                  base64.b64encode(full.encode("utf-16-le")).decode()], timeout=600 if name == "virus_scan" else 100,
                                 env={**os.environ, "JUNIOR_OPTIONS": json.dumps(options)})
    if code in (124, 130):
        return f"Error: {name} " + ("took too long." if code == 124 else "was stopped.")
    if "#< CLIXML" in err:       # only real errors: Windows also writes its progress bars there
        err = "".join(re.findall(r'<S S="Error">(.*?)</S>', err, re.S))
    err = " ".join(html.unescape(err).replace("_x000D__x000A_", " ").split())[:500]
    if not out:
        return f"Error: {name} didn't work: {err}" if err else "Nothing found."
    failed = [x for x in out.splitlines() if x.startswith("Error: ")]
    if failed:                   # what went wrong comes first, then how things are now
        return "\n".join(failed + [x for x in out.splitlines() if not x.startswith("Error: ")])
    if err and options:
        return f"Error: {name} didn't fully work: {err[:300]}\n{out}"
    return out + (f"\n(Windows also said: {err[:250]})" if err else "")
