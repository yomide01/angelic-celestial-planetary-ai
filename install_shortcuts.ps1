# Makes AAT Junior start by itself when you sign in to Windows, and adds it to the desktop and Start menu.
# Run again any time; it just refreshes the shortcuts. To stop auto-start, run:  .\install_shortcuts.ps1 -Remove
param([switch]$Remove)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$icon = Join-Path $root "jarvis\hud\web\junior.ico"
$folders = @([Environment]::GetFolderPath("Startup"), [Environment]::GetFolderPath("Desktop"),
             [Environment]::GetFolderPath("Programs"))
$targets = $folders | ForEach-Object { Join-Path $_ "AAT Junior.lnk" }

# Shortcuts from before the rename
foreach ($f in $folders) { $old = Join-Path $f "Jarvis.lnk"; if (Test-Path $old) { Remove-Item $old; "Removed old $old" } }

if ($Remove) {
    foreach ($t in $targets) { if (Test-Path $t) { Remove-Item $t; "Removed $t" } }
    return
}
if (-not (Test-Path $pythonw)) { throw "Run setup.bat first (no .venv found)." }
if (-not (Test-Path $icon)) {
    & (Join-Path $root ".venv\Scripts\python.exe") -c "import sys; sys.path.insert(0, r'$root'); from pathlib import Path; from jarvis.hud.winutil import ensure_icon; ensure_icon(Path(r'$icon'))"
}
$shell = New-Object -ComObject WScript.Shell
foreach ($t in $targets) {
    $s = $shell.CreateShortcut($t)
    $s.TargetPath = $pythonw
    $s.Arguments = "-m jarvis.hud"
    $s.WorkingDirectory = $root
    $s.IconLocation = $icon
    $s.Description = "AAT Junior, your AI assistant"
    $s.Save()
    "Created $t"
}
