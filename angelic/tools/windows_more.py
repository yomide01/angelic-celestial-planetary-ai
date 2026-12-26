"""More ready Windows skills (PDF, pictures, sound, video, disks, data use, privacy). `windows_skills` runs them.

No administrator rights, nothing to install (only office_to_pdf needs LibreOffice, and says so). None replaces or deletes a file.
"""
from __future__ import annotations

import sys
from pathlib import Path

# WinRT calls (Bluetooth, hotspot, reading text in pictures) are asynchronous: this waits for them in PowerShell 5.1
WINRT = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Op($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); if (-not $t.Wait(20000)) { throw 'Windows did not answer in time' }; $t.Result }
"""


# Python inside a skill (PDF, pictures, sound devices, video): Angelic's own Python, the code on stdin, the options in o
_EXE = str(Path(sys.executable).with_name("python.exe")).replace("'", "''")
PY = r"""
import json, os, sys, re, subprocess
from pathlib import Path
def _oops(kind, e, tb): print("Error: " + (" ".join(str(e).split()) or kind.__name__)[:300])
sys.excepthook = _oops
o = json.loads(os.environ["ANGELIC_OPTIONS"])
def stop(words): print("Error: " + words); sys.exit()
def have(p):
    p = Path(str(p).strip().strip('"'))
    if not p.is_file(): stop(f"not found: {p}")
    return p
def new(p, default):
    p = Path(str(p)) if p else Path(default)
    if p.is_dir(): p = p / Path(default).name
    if p.exists(): stop(f"there is already something at {p}. Give another target.")
    if not p.parent.is_dir(): stop(f"there is no folder {p.parent}.")
    return p
def pages(text, n, most=10**6):
    if not text: return list(range(min(n, most)))
    out = []
    for part in str(text).replace(" ", "").split(","):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not m: stop(f"pages must look like 1-3,5, not {text}.")
        a, b = int(m[1]), int(m[2] or m[1])
        if not 1 <= a <= b <= n: stop(f"there are only {n} pages, {part} isn't one of them.")
        out += range(a - 1, b)
    return out[:most]
"""


def _py(code: str) -> str:
    return "$code = @'\n" + PY + code + "\n'@\n$code | & '" + _EXE + "' -X utf8 -I -\n"


# opens a PDF with Windows' own reader; $want = the page numbers asked for (from 0)
PDF = WINRT + r"""
$asDone = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' })[0]
function Wait-Done($op) { if (-not $asDone.Invoke($null, @($op)).Wait(20000)) { throw 'Windows did not answer in time' } }
if (-not (Test-Path -LiteralPath $o.path -PathType Leaf)) { "Error: not found: $($o.path)"; exit }
[void][Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]; [void][Windows.Data.Pdf.PdfDocument,Windows.Data.Pdf,ContentType=WindowsRuntime]; [void][Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
try { $f = Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync([string]$o.path)) ([Windows.Storage.StorageFile]); $pdf = Wait-Op ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($f)) ([Windows.Data.Pdf.PdfDocument]) } catch { 'Error: Windows could not open it: not a PDF, damaged, or locked with a password.'; exit }
$n = [int]$pdf.PageCount; $want = @()
if ($o.pages) { foreach ($p in "$($o.pages)" -replace '\s' -split ',') { if ($p -notmatch '^(\d{1,5})(-(\d{1,5}))?$') { "Error: pages must look like 1-3,5, not $($o.pages)."; exit }; $a = [int]$Matches[1]; $b = if ($Matches[3]) { [int]$Matches[3] } else { $a }; if ($a -lt 1 -or $b -gt $n -or $a -gt $b) { "Error: there are only $n pages, $p isn't one of them."; exit }; $want += ($a-1)..($b-1) } } else { $want = 0..($n-1) }
$left = 0; if ($want.Count -gt 15) { $left = $want.Count - 15; $want = $want[0..14] }
function Get-PageStream($i, $w) { $pg = $pdf.GetPage($i); $s = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream; $r = New-Object Windows.Data.Pdf.PdfPageRenderOptions; $r.DestinationWidth = $w; Wait-Done ($pg.RenderToStreamAsync($s, $r)); $pg.Dispose(); $s }
[void][Windows.Data.Pdf.PdfPageRenderOptions,Windows.Data.Pdf,ContentType=WindowsRuntime]
"""

MORE: dict[str, tuple[str, dict, str]] = {
    # ── PDF, pictures, documents ──
    "pdf_join": ("put several PDFs together into one", {"files": "full paths, separated by |", "target": "the new PDF"}, _py(r"""
from pypdf import PdfReader, PdfWriter
files = [have(x) for x in str(o["files"]).split("|") if x.strip()]
if len(files) < 2: stop("give at least two PDFs, separated by |.")
out, w, n = new(o["target"], files[0].with_name("Joined.pdf")), PdfWriter(), 0
for f in files:
    r = PdfReader(str(f))
    if r.is_encrypted and not r.decrypt(""): stop(f"{f.name} is locked with a password.")
    n += len(r.pages); w.append(r)
with open(out, "xb") as h: w.write(h)
if len(PdfReader(str(out)).pages) != n: stop(f"{out} doesn't have all {n} pages.")
print(f"Made {out}: {n} pages from {len(files)} PDFs.")""")),
    "pdf_pages": ("take some pages out of a PDF into a new one (the old one stays as it is)", {"path": "the PDF", "pages": "e.g. 1-3,5", "target": "the new PDF, default next to it"}, _py(r"""
from pypdf import PdfReader, PdfWriter
f = have(o["path"]); r = PdfReader(str(f)); w = PdfWriter()
if r.is_encrypted and not r.decrypt(""): stop("it is locked with a password.")
want = pages(o["pages"], len(r.pages)); out = new(o.get("target"), f.with_name(f"{f.stem} - pages {str(o['pages']).replace(' ', '')}.pdf"))
for i in want: w.add_page(r.pages[i])
with open(out, "xb") as h: w.write(h)
if len(PdfReader(str(out)).pages) != len(want): stop(f"{out} doesn't have the {len(want)} pages asked for.")
print(f"Made {out}: {len(want)} of {len(r.pages)} pages.")""")),
    "pdf_scan_text": ("read a scanned PDF (pages that are pictures) on this laptop, 15 pages at a time", {"path": "the PDF", "pages": "e.g. 1-3,5; default the first 15"}, PDF + r"""
[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]; [void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$e = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages(); if (-not $e) { "Error: Windows can't read text in this laptop's language."; exit }; $got = 0
foreach ($i in $want) { $s = Get-PageStream $i 1800; $d = Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder]); $b = Wait-Op ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$t = Wait-Op ($e.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult]); "--- page $($i+1) of $n"; $l = @($t.Lines | ForEach-Object { $_.Text }); $l; $got += $l.Count; $b.Dispose(); $s.Dispose() }
if (-not $got) { 'No text found on these pages.' }; if ($left) { "($left more pages: ask for them with pages.)" }"""),
    "pdf_pictures": ("turn PDF pages into PNG pictures, 15 pages at a time", {"path": "the PDF", "pages": "e.g. 1-3,5; default the first 15", "folder": "where, default next to the PDF"}, PDF + r"""
$d = if ($o.folder) { [string]$o.folder } else { Split-Path ([string]$o.path) }; if (-not (Test-Path -LiteralPath $d -PathType Container)) { "Error: there is no folder $d."; exit }; $bn = [IO.Path]::GetFileNameWithoutExtension([string]$o.path); $made = 0
foreach ($i in $want) { $to = Join-Path $d "$bn - page $($i+1).png"; if (Test-Path -LiteralPath $to) { "Error: there is already $to; left alone."; continue }
$s = Get-PageStream $i 1654; $in = [IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($s); $out = [IO.File]::Open($to, 'CreateNew'); $in.CopyTo($out); $out.Dispose(); $in.Dispose(); if ((Get-Item -LiteralPath $to).Length) { $made++; "Made $to" } else { "Error: $to is empty." } }
"$made of $n pages made into pictures$(if ($left) { "; $left more pages: ask for them with pages" })." """),
    "picture_convert": ("change a picture's type or make it smaller (the old one stays)", {"path": "picture", "type": "jpg, png, webp, bmp, ico or pdf", "width": "at most this many pixels wide, default as it is", "target": "new file, default next to it"}, _py(r"""
from PIL import Image, ImageOps
f = have(o["path"]); kind = str(o.get("type") or f.suffix).lower().strip(". ").replace("jpeg", "jpg")
if kind not in ("jpg", "png", "webp", "bmp", "ico", "pdf"): stop(f"I can make jpg, png, webp, bmp, ico or pdf, not {kind}.")
try: im = Image.open(f); im.load()
except Exception:
    if f.suffix.lower() not in (".heic", ".heif"): stop(f"{f.name} isn't a picture I can open.")
    try:
        import pillow_heif; pillow_heif.register_heif_opener(); im = Image.open(f); im.load()
    except ImportError: stop("iPhone pictures (.heic) need the Python package pillow-heif, which isn't installed.")
im = ImageOps.exif_transpose(im); was = im.size
if o.get("width"):
    w = int(o["width"])
    if not 1 <= w <= 20000: stop("width must be 1 to 20000 pixels.")
    if w < im.width: im = im.resize((w, max(1, round(im.height * w / im.width))), Image.LANCZOS)
if kind == "ico": im.thumbnail((256, 256))
if kind in ("jpg", "pdf", "bmp") and im.mode != "RGB":
    im = im.convert("RGBA"); flat = Image.new("RGB", im.size, "white"); flat.paste(im, mask=im.getchannel("A")); im = flat
out = new(o.get("target"), f.with_name(f"{f.stem}{' small' if f.suffix.lower().replace('jpeg', 'jpg') == '.' + kind else ''}.{kind}"))
if out.suffix.lower().replace("jpeg", "jpg") != "." + kind: stop(f"the target must end in .{kind}.")
im.save(out, **({"quality": 88} if kind in ("jpg", "webp") else {}))
if kind != "pdf":
    with Image.open(out) as back: back.load()
print(f"Made {out}: {im.width}x{im.height} (was {was[0]}x{was[1]}), {out.stat().st_size // 1024} KB (was {f.stat().st_size // 1024} KB).")""")),
    "page_to_pdf": ("save a web page or an .html file as a PDF (signed out: not for pages behind a sign-in)", {"target": "web address or .html file", "folder": "where, default Documents", "name": "name for the PDF"}, r"""
$e = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe","$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe" | Where-Object { Test-Path $_ } | Select-Object -First 1; if (-not $e) { 'Error: Microsoft Edge is not on this laptop.'; exit }
$u = [string]$o.target; if ($u -match '["`\r\n\s]') { "Error: invalid target URL/path."; exit }
if ($u -match '^https?://') { $h = ([Uri]$u).Host.ToLower(); if ($h -match '^(localhost|127\.|10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.|::1|0\.0\.0\.0|\[::1\])$') { "Error: private or local URLs are not allowed for page_to_pdf."; exit } } else { if (-not (Test-Path -LiteralPath $u -PathType Leaf)) { "Error: not found: $u"; exit }; $u = ([Uri]$u).AbsoluteUri }
$d = if ($o.folder) { [string]$o.folder } else { [Environment]::GetFolderPath('MyDocuments') }; if (-not (Test-Path -LiteralPath $d -PathType Container)) { "Error: there is no folder $d."; exit }
if ("$($o.name)" -match '[<>:"/\\|?*]') { "Error: a name can't contain < > : / \ | ? *"; exit }; $to = Join-Path $d "$("$($o.name)" -replace '\.pdf$').pdf"; if (Test-Path -LiteralPath $to) { "Error: there is already $to. Pick another name."; exit }
$tmp = Join-Path $env:TEMP "angelic_edge_$PID"; $a = '--headless','--disable-gpu','--no-first-run','--disable-extensions','--no-pdf-header-footer','--timeout=30000',"--user-data-dir=`"$tmp`"","--print-to-pdf=`"$to`"","`"$u`""
$p = Start-Process $e $a -PassThru -WindowStyle Hidden; if (-not $p.WaitForExit(70000)) { taskkill /PID $p.Id /T /F | Out-Null; 'Error: the page took too long.'; exit }
foreach ($i in 1..10) { if ((Test-Path -LiteralPath $to) -and (Get-Item -LiteralPath $to).Length) { break }; Start-Sleep 1 }
try { [IO.Directory]::Delete($tmp, $true) } catch {}
if ((Test-Path -LiteralPath $to) -and (Get-Item -LiteralPath $to).Length) { "Made $to ($([math]::Round((Get-Item -LiteralPath $to).Length/1KB)) KB). Not checked that the page itself opened: read the PDF." } else { 'Error: Edge made no PDF.' }"""),
    "office_to_pdf": ("turn a Word, Excel, PowerPoint or OpenDocument file into a PDF (needs LibreOffice)", {"path": "the document", "folder": "where, default next to it"}, r"""
if (-not (Test-Path -LiteralPath $o.path -PathType Leaf)) { "Error: not found: $($o.path)"; exit }
$e = "$env:ProgramFiles\LibreOffice\program\soffice.com","D:\LibreOffice\program\soffice.com","D:\Programs\LibreOffice\program\soffice.com" | Where-Object { Test-Path $_ } | Select-Object -First 1; if (-not $e) { "Error: LibreOffice isn't on this laptop, so I can't do this one."; exit }
$d = if ($o.folder) { [string]$o.folder } else { Split-Path ([string]$o.path) }; if (-not (Test-Path -LiteralPath $d -PathType Container)) { "Error: there is no folder $d."; exit }
$to = Join-Path $d ([IO.Path]::GetFileNameWithoutExtension([string]$o.path) + '.pdf'); if (Test-Path -LiteralPath $to) { "Error: there is already $to; left alone."; exit }
$tmp = Join-Path $env:TEMP "angelic_office_$PID"; $said = & $e "-env:UserInstallation=$(([Uri]$tmp).AbsoluteUri)" --headless --norestore --convert-to pdf --outdir $d ([string]$o.path); try { [IO.Directory]::Delete($tmp, $true) } catch {}
if ((Test-Path -LiteralPath $to) -and (Get-Item -LiteralPath $to).Length) { "Made $to" } else { "Error: no PDF was made. LibreOffice said: $($said -join ' ')" }"""),
    # ── sound and video ──
    "sound_devices": ("speakers, headphones and microphones: list them, or choose which one Windows uses", {"name": "part of the name, or empty to list", "kind": "speaker or microphone, default speaker"}, _py(r"""
import comtypes
from pycaw.pycaw import AudioUtilities as A
from pycaw.constants import DEVICE_STATE, EDataFlow, ERole
kind = str(o.get("kind") or "speaker").lower()
if kind not in ("speaker", "microphone"): stop("kind is speaker or microphone.")
e = A.GetDeviceEnumerator()
def devices(flow): return [A.CreateDevice(c.Item(i)) for c in [e.EnumAudioEndpoints(flow.value, DEVICE_STATE.ACTIVE.value)] for i in range(c.GetCount())]
def used(flow):
    try: return e.GetDefaultAudioEndpoint(flow.value, ERole.eMultimedia.value).GetId()
    except comtypes.COMError: return ""
flow = EDataFlow.eRender if kind == "speaker" else EDataFlow.eCapture
if o.get("name"):
    d = next((x for x in devices(flow) if str(o["name"]).lower() in (x.FriendlyName or "").lower()), None)
    if not d: stop(f"no {kind} like '{o['name']}' is connected.")
    A.SetDefaultDevice(d.id, [ERole.eConsole, ERole.eMultimedia, ERole.eCommunications])
    if used(flow) != d.id: stop(f"Windows didn't switch to {d.FriendlyName}.")
for f, word in ((EDataFlow.eRender, "speaker"), (EDataFlow.eCapture, "microphone")):
    now = used(f)
    for x in devices(f): print(f"{word}: {x.FriendlyName}{'  <- in use' if x.id == now else ''}")""")),
    "app_volume": ("how loud each program is; set one program louder or softer without touching the rest", {"name": "program, or empty to list", "level": "0-100"}, _py(r"""
from pycaw.pycaw import AudioUtilities as A
all_ = [(s.Process.name(), s) for s in A.GetAllSessions() if s.Process]
if o.get("level") is not None:
    level = int(str(o["level"]).strip("% "))
    if not 0 <= level <= 100: stop("level is 0 to 100.")
    if not o.get("name"): stop("say which program.")
    mine = [s for n, s in all_ if str(o["name"]).lower().removesuffix(".exe") in n.lower()]
    if not mine: stop(f"'{o['name']}' isn't playing or hasn't used sound since it opened.")
    for s in mine:
        s.SimpleAudioVolume.SetMasterVolume(level / 100, None)
        if abs(s.SimpleAudioVolume.GetMasterVolume() * 100 - level) > 1: stop("the volume didn't change.")
for n, s in all_: print(f"{n}: {round(s.SimpleAudioVolume.GetMasterVolume() * 100)}%{' muted' if s.SimpleAudioVolume.GetMute() else ''}{', playing now' if s.State == 1 else ''}")
if not all_: print("No program has used sound.")""")),
    "convert_media": ("make an mp3, wav, mp4 or gif from a video or sound file, or squeeze it to fit a size (e.g. to send it)", {"path": "video or sound file", "type": "mp3, wav, mp4 or gif", "mb": "fit in this many MB (mp4 only)", "target": "new file, default next to it"}, _py(r"""
import imageio_ffmpeg
ff, f = imageio_ffmpeg.get_ffmpeg_exe(), have(o["path"]); kind = str(o.get("type") or "mp4").lower().strip(". ")
if kind not in ("mp3", "wav", "mp4", "gif"): stop(f"I can make mp3, wav, mp4 or gif, not {kind}.")
def about(p):
    said = subprocess.run([ff, "-hide_banner", "-i", str(p)], capture_output=True, stdin=subprocess.DEVNULL, creationflags=0x08000000).stderr.decode("utf-8", "replace")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", said)
    return (int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])) if m else 0, "Video:" in said, "Audio:" in said
long, picture, sound = about(f)
if not long: stop(f"{f.name} isn't a video or sound file I can open.")
if kind in ("mp3", "wav") and not sound: stop(f"{f.name} has no sound.")
if kind in ("mp4", "gif") and not picture: stop(f"{f.name} has no picture.")
out = new(o.get("target"), f.with_name(f"{f.stem}{' small' if f.suffix.lower() == '.' + kind else ''}.{kind}"))
if out.suffix.lower() != "." + kind: stop(f"the target must end in .{kind}.")
args = {"mp3": ["-vn", "-q:a", "2"], "wav": ["-vn"], "gif": ["-vf", "fps=10,scale='min(480,iw)':-1:flags=lanczos", "-an"],
        "mp4": ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart"]}[kind]
mb = float(o["mb"]) if o.get("mb") else 0
if kind == "mp4":
    if mb:
        rate = int(mb * 8e6 * 0.93 / long - (96e3 if sound else 0))
        if rate < 80e3: stop(f"{long / 60:.0f} minutes can't fit in {mb:g} MB and still be watchable. Cut it shorter first.")
        side = 1280 if rate > 1.2e6 else 854 if rate > 5e5 else 640
        args += ["-b:v", str(rate), "-maxrate", str(rate), "-bufsize", str(rate)]
    else: side = 1920; args += ["-crf", "23"]
    args += ["-vf", f"scale='trunc(iw*min(1,{side}/max(iw,ih))/2)*2':'trunc(ih*min(1,{side}/max(iw,ih))/2)*2'"]
r = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-i", str(f), *args, str(out)], capture_output=True, stdin=subprocess.DEVNULL, creationflags=0x08000000)
if r.returncode or not out.is_file(): out.unlink(missing_ok=True); stop("it couldn't be converted: " + r.stderr.decode("utf-8", "replace")[-200:])
size, now = out.stat().st_size / 1e6, about(out)[0]
if abs(now - long) > max(1.5, long * 0.03): stop(f"{out} is {now:.0f} s long, the original {long:.0f} s.")
if mb and size > mb: stop(f"{out} is {size:.1f} MB, more than the {mb:g} MB asked for.")
def big(n): return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{n / 1e3:.0f} KB"
print(f"Made {out}: {big(out.stat().st_size)} (was {big(f.stat().st_size)}), {now:.0f} s.")""")),
    "record_screen": ("film the screen for some seconds, without sound (saved in Videos)", {"seconds": "1-60, default 15"}, _py(r"""
import imageio_ffmpeg, time
n = int(o.get("seconds") or 15)
if not 1 <= n <= 60: stop("seconds is 1 to 60.")
d = Path.home() / "Videos" / "Angelic"; d.mkdir(parents=True, exist_ok=True); out = new("", d / time.strftime("Screen %Y-%m-%d %H.%M.%S.mp4"))
r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-nostdin", "-f", "gdigrab", "-framerate", "12", "-t", str(n), "-i", "desktop", "-vf",
                    "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-pix_fmt", "yuv420p", str(out)], capture_output=True, stdin=subprocess.DEVNULL, creationflags=0x08000000)
if r.returncode or not out.is_file() or not out.stat().st_size: stop("nothing was recorded: " + r.stderr.decode("utf-8", "replace")[-200:])
print(f"Recorded {n} s of the screen, no sound: {out} ({out.stat().st_size / 1e6:.1f} MB).")""")),
    # ── internet data ──
    "data_days": ("how much internet data was used today, yesterday, this week: per day and per network (for a phone hotspot or a data plan)", {"days": "how many days back, default 7"}, WINRT + r"""
$k = if ($o.days) { "$($o.days)" -as [int] } else { 7 }; if (-not $k -or $k -lt 1 -or $k -gt 60) { 'Error: days is 1 to 60.'; exit }
[void][Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]; $st = New-Object Windows.Networking.Connectivity.NetworkUsageStates
$from = [DateTimeOffset](Get-Date).Date.AddDays(1-$k); $sum = @{}; $bad = 0; $day = @{}
foreach ($p in [Windows.Networking.Connectivity.NetworkInformation]::GetConnectionProfiles()) { for ($i = 0; $i -lt $k; $i++) { $a = $from.AddDays($i); $b = $a.AddDays(1); if ($b -gt [DateTimeOffset]::Now) { $b = [DateTimeOffset]::Now }
try { $u = Wait-Op ($p.GetNetworkUsageAsync($a, $b, 'Total', $st)) ([System.Collections.Generic.IReadOnlyList[Windows.Networking.Connectivity.NetworkUsage]]); foreach ($x in $u) { $t = [double]$x.BytesReceived + $x.BytesSent; $sum[$p.ProfileName] += $t; $day[$a.ToString('ddd d MMM')] += $t } } catch { $bad++ } } }
if (-not $sum.Count) { if ($bad) { "Error: Windows didn't give the data use." } else { 'Windows has counted no data in that time.' }; exit }
for ($i = 0; $i -lt $k; $i++) { $q = $from.AddDays($i).ToString('ddd d MMM'); "$q`: $([math]::Round($day[$q]/1MB)) MB" }; '--- per network'; $sum.GetEnumerator() | Sort-Object Value -Descending | Where-Object { $_.Value } | ForEach-Object { "$($_.Key): $([math]::Round($_.Value/1MB)) MB" }
if ($bad) { "($bad counts were missing, so the real use is higher.)" }"""),
    "data_saver": ("mark the Wi-Fi in use as metered, so Windows holds back big downloads and updates", {"state": "on, off or status"}, WINRT + r"""
$w = netsh wlan show interfaces; $p = "$($w | Select-String '^\s+Profile\s+: (.+?)\s*$' | Select-Object -First 1 | ForEach-Object { $_.Matches[0].Groups[1].Value })"; if (-not $p) { 'Error: this laptop is not on Wi-Fi now.'; exit }
function Get-Cost { "$(netsh wlan show profile name="$p" | Select-String '^\s+Cost\s+: (.+?)\s*$' | Select-Object -First 1 | ForEach-Object { $_.Matches[0].Groups[1].Value })" }
if ($o.state -in 'on','off') { $want = if ($o.state -eq 'on') { 'Fixed' } else { 'Unrestricted' }; $said = (netsh wlan set profileparameter name="$p" cost=$want) -join ' '; if ((Get-Cost) -ne $want) { "Error: it didn't change. Windows said: $($said.Trim())" } }
$c = Get-Cost; if (-not $c) { "Error: Windows doesn't say whether $p is metered."; exit }; "$p is $(if ($c -eq 'Unrestricted') { 'not metered: Windows may download freely' } else { "metered ($c): Windows holds back big downloads" })." """),
    "speed_test": ("how fast the internet is (uses about 5 MB of data)", {}, r"""
[Net.ServicePointManager]::SecurityProtocol = 'Tls12'
try { $q = [Net.HttpWebRequest]::Create('https://speed.cloudflare.com/__down?bytes=5000000'); $q.Timeout = 15000; $q.UserAgent = 'Mozilla/5.0'; $r = $q.GetResponse(); $s = $r.GetResponseStream(); $s.ReadTimeout = 15000; $b = New-Object byte[] 65536; $n = 0; $t = [Diagnostics.Stopwatch]::StartNew(); while (($k = $s.Read($b, 0, $b.Length)) -gt 0) { $n += $k; if ($t.Elapsed.TotalSeconds -gt 40) { break } }; $r.Close() } catch { "Error: the test didn't work: $($_.Exception.InnerException.Message)"; exit }
if ($n -lt 100000) { 'Error: too little came through to measure.'; exit }; "Download: $([math]::Round($n*8/1e6/$t.Elapsed.TotalSeconds,1)) Mbit/s ($([math]::Round($n/1e6,1)) MB in $([math]::Round($t.Elapsed.TotalSeconds,1)) s)." """),
    # ── files and disks ──
    "file_in_use": ("which program is holding a file or folder, so it can't be deleted, moved or saved", {"path": "file or folder"}, r"""
if (-not (Test-Path -LiteralPath $o.path)) { "Error: not found: $($o.path)"; exit }
Add-Type -TypeDefinition 'using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices; public static class JRm {
[StructLayout(LayoutKind.Sequential)] struct U { public int id; public System.Runtime.InteropServices.ComTypes.FILETIME t; }
[StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)] struct P { public U u; [MarshalAs(UnmanagedType.ByValTStr, SizeConst=256)] public string app; [MarshalAs(UnmanagedType.ByValTStr, SizeConst=64)] public string svc; public int type; public uint st; public uint ses; [MarshalAs(UnmanagedType.Bool)] public bool re; }
[DllImport("rstrtmgr.dll", CharSet=CharSet.Unicode)] static extern int RmStartSession(out uint h, int f, StringBuilder k);
[DllImport("rstrtmgr.dll")] static extern int RmEndSession(uint h);
[DllImport("rstrtmgr.dll", CharSet=CharSet.Unicode)] static extern int RmRegisterResources(uint h, uint n, string[] f, uint a, IntPtr b, uint c, IntPtr d);
[DllImport("rstrtmgr.dll")] static extern int RmGetList(uint h, out uint need, ref uint n, [In, Out] P[] p, ref uint why);
public static string[] Who(string[] files) { uint h; int e = RmStartSession(out h, 0, new StringBuilder(64)); if (e != 0) throw new Exception("code " + e);
try { e = RmRegisterResources(h, (uint)files.Length, files, 0, IntPtr.Zero, 0, IntPtr.Zero); if (e != 0) throw new Exception("code " + e); uint need = 0, n = 0, why = 0; e = RmGetList(h, out need, ref n, null, ref why); if (e == 0) return new string[0]; if (e != 234) throw new Exception("code " + e);
n = need + 5; P[] p = new P[n]; e = RmGetList(h, out need, ref n, p, ref why); if (e != 0) throw new Exception("code " + e); List<string> r = new List<string>(); for (int i = 0; i < n; i++) r.Add(p[i].app + " (process " + p[i].u.id + ")"); return r.ToArray(); } finally { RmEndSession(h); } } }'
$dir = Test-Path -LiteralPath $o.path -PathType Container; $f = if ($dir) { @(Get-ChildItem -LiteralPath $o.path -Recurse -File -Force -ErrorAction SilentlyContinue | Select-Object -First 1000 | ForEach-Object FullName) } else { @((Get-Item -LiteralPath $o.path -Force).FullName) }
if (-not $f) { 'The folder has no files in it. A program or terminal that has the folder itself open is not shown.'; exit }
try { $w = [JRm]::Who([string[]]$f) } catch { "Error: Windows didn't say who uses it: $($_.Exception.InnerException.Message)"; exit }
if ($w) { $w | ForEach-Object { "In use by $_" } } else { "No program is holding $(if ($dir) { 'the files in it' } else { 'it' })." }; if ($dir) { "Looked at $($f.Count) files; a program or terminal that has the folder itself open is not shown." }"""),
    "check_file": ("is a downloaded program real: who signed it, where it came from, its fingerprint (doesn't run it)", {"path": "file"}, r"""
if (-not (Test-Path -LiteralPath $o.path -PathType Leaf)) { "Error: not found: $($o.path)"; exit }; $f = Get-Item -LiteralPath $o.path -Force
"$($f.Name), $([math]::Round($f.Length/1KB)) KB, changed $($f.LastWriteTime.ToString('d MMM yyyy HH:mm'))$(if ($f.VersionInfo.ProductName) { ", says it is $($f.VersionInfo.ProductName) $($f.VersionInfo.ProductVersion) by $($f.VersionInfo.CompanyName)" })"
$s = Get-AuthenticodeSignature -LiteralPath $f.FullName; $by = if ($s.SignerCertificate) { $s.SignerCertificate.GetNameInfo('SimpleName', $false) }
switch ("$($s.Status)") { 'Valid' { "Signed by $by, and not changed since." } 'NotSigned' { 'Not signed: nobody vouches for it.' } 'HashMismatch' { "WARNING: changed after $by signed it. Don't open it." } 'UnknownError' { "This kind of file can't carry a signature Windows knows." } default { "WARNING: the signature isn't good ($($s.Status)): $($s.StatusMessage)" } }
$z = Get-Content -LiteralPath $f.FullName -Stream Zone.Identifier -ErrorAction SilentlyContinue; if ($z -match 'ZoneId=[34]') { $h = "$($z | Select-String '^HostUrl=https?://([^/:?]+)' | ForEach-Object { $_.Matches[0].Groups[1].Value })"; "Came from the internet$(if ($h) { ": $h" })" } else { 'Windows has no note that it came from the internet.' }
"SHA256 $((Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash)" """),
    "folder_sizes": ("which folders inside a folder or drive take the most space", {"folder": "default your user folder"}, r"""
$d = if ($o.folder) { [string]$o.folder } else { $env:USERPROFILE }; if (-not (Test-Path -LiteralPath $d -PathType Container)) { "Error: there is no folder $d."; exit }
function Get-Size($p, $sub) { $a = @(($p.TrimEnd('\') + '\.'), "$env:TEMP\angelic_none", '/L', '/BYTES', '/NFL', '/NDL', '/NJH', '/XJ', '/R:0', '/W:0'); if ($sub) { $a += '/E' }; $l = robocopy @a | Select-String '^\s+Bytes :\s+(\d+)'; if ($l) { [double]$l.Matches[0].Groups[1].Value } else { 0 } }
function Show-Size($b) { if ($b -ge 1GB) { "$([math]::Round($b/1GB,1)) GB" } else { "$([math]::Round($b/1MB)) MB" } }
$t = [Diagnostics.Stopwatch]::StartNew(); $all = @(Get-ChildItem -LiteralPath $d -Directory -Force -ErrorAction SilentlyContinue | Where-Object { -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) }); $r = @(); $skip = @()
foreach ($x in $all) { if ($t.Elapsed.TotalSeconds -gt 75) { $skip += $x.Name; continue }; $r += [pscustomobject]@{ n=$x.Name; b=(Get-Size $x.FullName $true) } }
$own = Get-Size $d $false; "$d`: $(Show-Size (($r | Measure-Object b -Sum).Sum + $own)) in $($all.Count) folders, $(Show-Size $own) of it in files straight in it"
$r | Sort-Object b -Descending | Select-Object -First 15 | ForEach-Object { "$(Show-Size $_.b)  $($_.n)" }
if ($skip) { "Not counted, out of time: $($skip -join ', ')" }; 'Folders Windows keeps closed to you count as 0; OneDrive files count even when they are only online.'"""),
    "backup_folder": ("copy a whole folder to another disk as a dated backup, and check the copy", {"folder": "folder to keep safe", "target": "where to, default D:\\Backups"}, r"""
$f = ([string]$o.folder).TrimEnd('\'); $t = if ($o.target) { [string]$o.target } else { 'D:\Backups' }; if (-not (Test-Path -LiteralPath $f -PathType Container)) { "Error: there is no folder $f."; exit }; if ($f -match '^[A-Za-z]:$') { 'Error: choose a folder, not a whole drive.'; exit }
if (-not (Test-Path -LiteralPath (Split-Path $t -Qualifier))) { "Error: there is no drive $(Split-Path $t -Qualifier)."; exit }; if ("$t\".StartsWith("$f\", 'OrdinalIgnoreCase')) { 'Error: the backup would be inside the folder itself.'; exit }
function Get-All($p) { $m = Get-ChildItem -LiteralPath $p -Recurse -File -Force -ErrorAction SilentlyContinue -Attributes !ReparsePoint | Measure-Object Length -Sum; "$($m.Count) files, $([math]::Round($m.Sum/1KB)) KB"; $script:size = [double]$m.Sum }
$was = Get-All $f; $free = (Get-PSDrive (Split-Path $t -Qualifier).TrimEnd(':')).Free; if ($script:size + 500MB -gt $free) { "Error: it needs $([math]::Round($script:size/1GB,1)) GB and only $([math]::Round($free/1GB,1)) GB is free there."; exit }
$b = Join-Path $t "$(Split-Path $f -Leaf) $(Get-Date -Format 'yyyy-MM-dd')"; $to = $b; $i = 2; while (Test-Path -LiteralPath $to) { $to = "$b ($i)"; $i++ }
$r = robocopy $f $to /E /COPY:DAT /DCOPY:T /XJ /R:1 /W:1 /NP /NFL /NDL /NJH; $c = $LASTEXITCODE; $is = if (Test-Path -LiteralPath $to) { Get-All $to } else { 'nothing' }
if ($c -ge 8 -or $was -ne $is) { "Error: the backup isn't complete: $is of $was (robocopy code $c). Files that were open may be missing. What was copied is in $to"; ($r | Select-String 'ERROR' | Select-Object -First 5) -replace '^', '  ' } else { "Backed up $was to $to; the copy has the same number of files and the same size." }
if ((Split-Path $f -Qualifier) -ne (Split-Path $t -Qualifier)) { $dk = @($f, $t | ForEach-Object { (Get-Partition -DriveLetter (Split-Path $_ -Qualifier)[0] -ErrorAction SilentlyContinue).DiskNumber }); if ($dk.Count -eq 2 -and $dk[0] -eq $dk[1]) { 'Both drives are on the SAME physical disk: if that disk dies, both copies go. Keep one on a USB disk or in Drive too.' } } else { 'It is on the same drive: this does not help if the disk dies.' }"""),
    "usb_drives": ("USB sticks and disks plugged in; eject one safely", {"eject": "drive letter, or empty to list"}, r"""
$d = @(Get-Disk -ErrorAction SilentlyContinue | Where-Object BusType -in 'USB','SD','MMC' | Get-Partition -ErrorAction SilentlyContinue | Where-Object DriveLetter | ForEach-Object { "$($_.DriveLetter):" }) + @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=2' | Where-Object Size | ForEach-Object DeviceID) | Select-Object -Unique
if ($o.eject) { $l = "$($o.eject)".Trim().Substring(0,1).ToUpper() + ':'; if ($l -notin $d) { "Error: $l isn't a USB drive that is plugged in$(if ($d) { ' (there is: ' + ($d -join ', ') + ')' })."; exit }
(New-Object -ComObject Shell.Application).NameSpace(17).ParseName("$l\").InvokeVerb('Eject'); foreach ($i in 1..10) { Start-Sleep 1; if (-not (Test-Path "$l\")) { "$l is ejected: it can be pulled out."; exit } }; "Error: $l is still in use. Close the files and folders open on it, then try again. Don't pull it out yet."; exit }
if (-not $d) { 'No USB drive is plugged in.' }; foreach ($l in $d) { $v = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$l'"; "$l $($v.VolumeName) $($v.FileSystem), $([math]::Round($v.FreeSpace/1GB,1)) GB free of $([math]::Round($v.Size/1GB,1)) GB" }"""),
    # ── privacy, clock, screen ──
    "camera_mic_use": ("which programs are using the camera or microphone now, or used them last", {}, r"""
foreach ($k in 'webcam','microphone') { $n = if ($k -eq 'webcam') { 'Camera' } else { 'Microphone' }; $b = "HKCU:\Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\$k"; if (-not (Test-Path $b)) { "Error: Windows keeps no record for the $n."; continue }
$u = @(Get-ChildItem $b, "$b\NonPackaged" -ErrorAction SilentlyContinue | ForEach-Object { $a = $_.GetValue('LastUsedTimeStart'); $z = $_.GetValue('LastUsedTimeStop'); if ($a) { [pscustomobject]@{ app=(($_.PSChildName -replace '^.*#') -replace '_[a-z0-9]{13}$'); now=(-not $z); at=[DateTime]::FromFileTime([Math]::Max([long]$a, [long]$z)) } } } | Sort-Object now, at -Descending)
if (-not $u) { "$n`: no program has used it."; continue }; $u | Select-Object -First 6 | ForEach-Object { "$n`: $($_.app) $(if ($_.now) { "USING IT NOW, since $($_.at.ToString('ddd d MMM HH:mm'))" } else { "last $($_.at.ToString('ddd d MMM yyyy HH:mm'))" })" } }
'A program that was cut off suddenly can stay marked as using it.'"""),
    "clock_check": ("is the laptop's clock right (a wrong clock breaks secure websites and sign-ins)", {}, r"""
try { $q = [Net.HttpWebRequest]::Create('http://www.msftconnecttest.com/connecttest.txt'); $q.Timeout = 10000; $q.CachePolicy = New-Object Net.Cache.RequestCachePolicy 'BypassCache'; $a = [DateTime]::UtcNow; $r = $q.GetResponse(); $b = [DateTime]::UtcNow; $h = [DateTime]::Parse($r.Headers['Date']).ToUniversalTime(); $r.Close() } catch { "Error: no internet time to compare with: $($_.Exception.Message)"; exit }
$off = [math]::Round(($a.AddTicks(($b - $a).Ticks/2) - $h).TotalSeconds); "Clock: $((Get-Date).ToString('ddd d MMM yyyy HH:mm:ss')), time zone $((Get-TimeZone).DisplayName)"
if ([math]::Abs($off) -le 5) { 'It is right (within 5 seconds).' } else { "It is $([math]::Abs($off)) seconds $(if ($off -gt 0) { 'ahead' } else { 'behind' }). Windows' time service is $((Get-Service w32time).Status). To correct it: Settings > Time and language > Sync now." }"""),
    "screen_size": ("the screen's resolution: see it, or change it to one the screen can show", {"size": "e.g. 1366x768, or empty to list"}, r"""
Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public static class JScr {
[StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)] public struct D { [MarshalAs(UnmanagedType.ByValTStr, SizeConst=32)] public string n; public ushort sv, dv, size, ex; public uint f; public int x, y; public uint o, fo; public short c, du, yr, tt, co; [MarshalAs(UnmanagedType.ByValTStr, SizeConst=32)] public string fn; public ushort lp; public uint bpp, w, h, fl, hz, a, b, c1, d1, e1, f1, g1, h1; }
[DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern bool EnumDisplaySettings(string d, int i, ref D m); [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int ChangeDisplaySettings(ref D m, uint f);
static D New() { D m = new D(); m.size = (ushort)Marshal.SizeOf(typeof(D)); return m; }
public static string Now() { D m = New(); return EnumDisplaySettings(null, -1, ref m) ? m.w + "x" + m.h : ""; }
public static string All() { string s = " "; D m = New(); for (int i = 0; EnumDisplaySettings(null, i, ref m); i++) { string t = m.w + "x" + m.h + " "; if (s.IndexOf(" " + t) < 0) s += t; } return s.Trim(); }
public static int Set(uint w, uint h) { D m = New(); EnumDisplaySettings(null, -1, ref m); m.w = w; m.h = h; m.f = 0x180000; int r = ChangeDisplaySettings(ref m, 2); return r != 0 ? r : ChangeDisplaySettings(ref m, 1); } }'
$all = [JScr]::All() -split ' '; if ($o.size) { $s = "$($o.size)".ToLower() -replace '[^0-9x]'; if ($s -notin $all) { "Error: this screen can't show $($o.size). It can: $($all -join ', ')"; exit }; $was = [JScr]::Now(); $w, $h = $s -split 'x'; $c = [JScr]::Set($w, $h); Start-Sleep 2; if ([JScr]::Now() -ne $s) { "Error: the screen didn't change (code $c)." } else { "It was $was." } }
$n = [JScr]::Now(); if (-not $n) { "Error: Windows doesn't say what the screen shows."; exit }; "The main screen shows $n. It can show: $($all -join ', ')" """),
}

# options a skill can't do without, and the ones that may take longer than 100 seconds
NEEDS_NEW = {"pdf_join": ("files", "target"), "pdf_pages": ("path", "pages"), "pdf_scan_text": ("path",), "pdf_pictures": ("path",),
             "picture_convert": ("path",), "page_to_pdf": ("target", "name"), "office_to_pdf": ("path",), "convert_media": ("path", "type"),
             "file_in_use": ("path",), "check_file": ("path",), "backup_folder": ("folder",)}
SLOW = {"backup_folder": 1800, "convert_media": 900, "office_to_pdf": 180, "pdf_scan_text": 180}
