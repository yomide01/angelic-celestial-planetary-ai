# Makes dist\Angelic-AI-Setup.exe: the whole program and its installer in one file, with the C# compiler that is part of Windows.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $root "dist"
New-Item -ItemType Directory -Force $dist | Out-Null
$zip = Join-Path $dist "app.zip"
if (Test-Path $zip) { Remove-Item $zip }
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
Push-Location $root
try {
    # what git knows of (never data, keys or anything git ignores)
    $files = git ls-files -c -o --exclude-standard -- angelic scripts/control.py config.yaml README.md requirements.txt requirements.lock.txt start.bat | Where-Object { Test-Path $_ }
    $z = [IO.Compression.ZipFile]::Open($zip, "Create")
    foreach ($f in $files) { [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($z, (Join-Path $root $f), $f, "Optimal") }
    $z.Dispose()
} finally { Pop-Location }
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$exe = Join-Path $dist "Angelic-AI-Setup.exe"
& $csc /nologo /optimize+ /target:winexe /platform:x64 "/out:$exe" "/win32icon:$root\angelic\hud\web\angelic.ico" "/win32manifest:$PSScriptRoot\Setup.manifest" "/resource:$zip,app.zip" `
    /r:System.dll /r:System.Core.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll "$PSScriptRoot\Setup.cs"
if ($LASTEXITCODE) { throw "the compiler found a mistake" }
Remove-Item $zip
"$exe  $([math]::Round((Get-Item $exe).Length / 1MB, 1)) MB, $($files.Count) files, SHA-256 $((Get-FileHash $exe).Hash)"
