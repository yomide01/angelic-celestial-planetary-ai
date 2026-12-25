"""Power (sleep, lock, restart, shut down...) and updates (Windows Update, apps via winget)."""
from __future__ import annotations

import ctypes
import shutil
import subprocess
import threading

from ..config import DATA
from ..util import CREATE_NO_WINDOW, run_powershell
from . import ask_if, tool

POWER_ACTIONS = ["sleep", "hibernate", "lock", "sign_out", "restart", "shutdown", "cancel"]
QUESTIONS = {
    "sleep": "Put the laptop to sleep?",
    "hibernate": "Hibernate the laptop?",
    "sign_out": "Sign out of Windows? Unsaved work in open apps may be lost.",
    "restart": "Restart the laptop in {d} seconds? Save your work first; unsaved work may be lost.",
    "shutdown": "Shut down the laptop in {d} seconds? Save your work first; unsaved work may be lost.",
}


def _power_question(a, ctx):
    action = a.get("action", "")
    if action not in QUESTIONS:
        return None
    return ask_if(ctx, "ask_before_power", QUESTIONS[action].format(d=_delay(a)))


def _delay(a) -> int:
    try:
        return max(10, min(3600, int(a.get("delay_seconds", 15))))
    except (TypeError, ValueError):
        return 30


def _later(seconds: float, fn):
    t = threading.Timer(seconds, fn)
    t.daemon = True
    t.start()


def _shutdown_exe(*args: str) -> str:
    r = subprocess.run(["shutdown.exe", *args], capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
    return (r.stdout + r.stderr).strip()


@tool("power", "Control the laptop's power: sleep, hibernate, lock, sign_out, restart, shutdown, or cancel a "
      "pending restart/shutdown. Restart and shutdown wait delay_seconds (default 15) so they can be cancelled.",
      {"action": {"type": "string", "enum": POWER_ACTIONS},
       "delay_seconds": {"type": "integer", "description": "Wait before restart/shutdown (10-3600, default 15)."}},
      ["action"], confirm=_power_question, group="pc")
def power(ctx, action: str, delay_seconds: int = 15):
    d = _delay({"delay_seconds": delay_seconds})
    if action == "lock":
        _later(2, ctypes.windll.user32.LockWorkStation)
        return "Locking the laptop in 2 seconds."
    if action == "sleep":
        _later(6, lambda: ctypes.windll.powrprof.SetSuspendState(0, 1, 0))
        return "The laptop will go to sleep in about 6 seconds."
    if action == "hibernate":
        _later(6, lambda: _shutdown_exe("/h"))
        return "The laptop will hibernate in about 6 seconds (if hibernation is turned on in Windows)."
    if action == "sign_out":
        _later(6, lambda: _shutdown_exe("/l"))
        return "Signing out of Windows in about 6 seconds."
    if action in ("restart", "shutdown"):
        flag = "/r" if action == "restart" else "/s"
        out = _shutdown_exe(flag, "/t", str(d), "/c", f"AAT Junior: {action} requested. Say 'cancel' to stop it.")
        if out:
            return f"Windows refused: {out}"
        return f"The laptop will {action} in {d} seconds. Ask me to cancel if you change your mind."
    if action == "cancel":
        out = _shutdown_exe("/a")
        return "Cancelled the pending restart/shutdown." if not out else f"Nothing to cancel ({out})."
    return f"Unknown action {action!r}. Use one of: {', '.join(POWER_ACTIONS)}."


# ── updates ──
UPDATE_ACTIONS = ["check_windows", "install_windows", "check_apps", "update_apps", "open_settings"]

WINDOWS_INSTALL_SCRIPT = r"""
$log = '{log}'
function Say($t) { $line = "$(Get-Date -Format s)  $t"; Write-Host $line; Add-Content -Path $log -Value $line }
Say 'AAT Junior: looking for Windows updates...'
$session = New-Object -ComObject Microsoft.Update.Session
$found = $session.CreateUpdateSearcher().Search("IsInstalled=0 and IsHidden=0 and Type='Software'").Updates
if ($found.Count -eq 0) { Say 'No updates needed. Windows is up to date.'; Start-Sleep 5; exit }
$list = New-Object -ComObject Microsoft.Update.UpdateColl
foreach ($u in $found) { if (-not $u.EulaAccepted) { $u.AcceptEula() }; [void]$list.Add($u); Say "Queued: $($u.Title)" }
Say 'Downloading...'
$dl = $session.CreateUpdateDownloader(); $dl.Updates = $list; [void]$dl.Download()
Say 'Installing...'
$ins = $session.CreateUpdateInstaller(); $ins.Updates = $list; $res = $ins.Install()
Say "Finished. Result code: $($res.ResultCode) (2 = succeeded). Restart needed: $($res.RebootRequired)"
Start-Sleep 10
"""


def _update_question(a, ctx):
    action = a.get("action", "")
    if action == "install_windows":
        return ask_if(ctx, "ask_before_power", "Download and install all pending Windows updates? Windows will ask "
                      "you to approve (admin), and a restart may be needed afterwards.")
    if action == "update_apps":
        return ask_if(ctx, "ask_before_power", "Update all apps that have updates, using winget? A window will "
                      "show progress; some installers may ask for admin approval.")
    return None


@tool("updates", "Check for or install updates. check_windows lists pending Windows updates (can take a few "
      "minutes); install_windows downloads and installs them (user approves the admin prompt); check_apps lists "
      "apps with newer versions; update_apps upgrades them all with winget; open_settings opens Windows Update.",
      {"action": {"type": "string", "enum": UPDATE_ACTIONS}}, ["action"], confirm=_update_question, group="pc")
def updates(ctx, action: str):
    if action == "open_settings":
        subprocess.Popen(["explorer.exe", "ms-settings:windowsupdate"])
        return "Opened Windows Update in Settings."
    if action == "check_windows":
        code, out = run_powershell(
            "$s = New-Object -ComObject Microsoft.Update.Session; "
            "$r = $s.CreateUpdateSearcher().Search(\"IsInstalled=0 and IsHidden=0 and Type='Software'\"); "
            "if ($r.Updates.Count -eq 0) { 'Windows is up to date: no pending updates.' } else { "
            "$r.Updates | ForEach-Object { \"$($_.Title)  [$([math]::Round($_.MaxDownloadSize/1MB)) MB]\" } }",
            timeout=420)
        return out or f"Windows Update check failed (code {code})."
    if action == "install_windows":
        log = DATA / "windows_update.log"
        script = DATA / "install_windows_updates.ps1"
        safe_log = str(log).replace("'", "''")
        script.write_text(WINDOWS_INSTALL_SCRIPT.replace("{log}", safe_log), encoding="utf-8")
        safe_script = str(script).replace("'", "''")
        run_powershell(f"Start-Process powershell -Verb RunAs -ArgumentList "
                       f"@('-NoProfile','-ExecutionPolicy','Bypass','-File','{safe_script}')", timeout=60)
        return (f"Started the Windows update installer in its own window (approve the admin prompt if it appears). "
                f"Progress is logged to {log}. Updates can take a while; a restart may be needed.")
    winget = shutil.which("winget")
    if not winget:
        return "winget (Windows Package Manager) isn't installed, so I can't check app updates."
    if action == "check_apps":
        r = subprocess.run([winget, "upgrade", "--include-unknown", "--accept-source-agreements"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                           creationflags=CREATE_NO_WINDOW)
        lines = [ln.rstrip() for ln in r.stdout.splitlines() if ln.strip() and not set(ln.strip()) <= set("-\\|/ ")]
        return "\n".join(lines[-60:]) or "No app updates found."
    if action == "update_apps":
        p = subprocess.Popen([winget, "upgrade", "--all", "--silent", "--accept-source-agreements",
                              "--accept-package-agreements"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=CREATE_NO_WINDOW)
        hud = ctx.extra.get("hud")

        def tell_when_done():
            code = p.wait()
            if hud is not None:
                hud.say("Your app updates have finished." if code == 0 else
                        "App updates finished; some apps couldn't be updated.")
        threading.Thread(target=tell_when_done, daemon=True).start()
        return "Updating all apps in the background (no windows); I'll say when it's finished."
    return f"Unknown action {action!r}. Use one of: {', '.join(UPDATE_ACTIONS)}."
