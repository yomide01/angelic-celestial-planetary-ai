"""Jarvis in the terminal: type (or talk) and it acts on your laptop."""
from __future__ import annotations

import ctypes
import json
import sys

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.prompt import Confirm
from rich.table import Table

from . import __version__, laptop
from .agent import Agent
from .brains import BrainRouter, build_brains, build_helpers
from .config import DATA, SKILLS, load_config
from .memory import Memory
from .model_watch import ModelWatcher
from .skills import load_skills
from .tools import TOOLS, ToolContext, load_builtin_tools

HELP = """[bold]Just type what you want.[/] Examples:
  what's my battery health?   ·   open spotify   ·   find my CV in Downloads
  what's the latest news about AI?   ·   look at my screen, what's this error?
  remember that I prefer dark mode   ·   who am I? (camera)

[bold]Commands[/]
  /voice or /v      talk instead of typing (press Enter to stop recording)
  /speak on|off     read replies out loud
  /status           brains, tools and memory
  /refresh          re-check every brain's models now
  /memory           what I remember about you      /forget <number>
  /help             this list                      /exit
Move the mouse into a screen corner to abort mouse/keyboard control."""


def _dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def status_table(router) -> Table:
    t = Table(title="Brains (tried top to bottom)", show_lines=False)
    t.add_column("brain")
    t.add_column("provider / model")
    t.add_column("status")
    for b in router.brains:
        colour = "green" if b.ready() else ("red" if b.disabled else "yellow")
        t.add_row(b.name, f"{b.provider} / {b.model or '-'}", f"[{colour}]{escape(b.state())}[/]")
    return t


def main():
    _dpi_aware()
    console = Console()
    cfg = load_config()
    name = cfg["assistant"].get("short_name") or cfg["assistant"].get("name") or "Junior"

    def notify(text: str):
        console.print(f"[yellow]* {escape(text)}[/]")

    def confirm(question: str) -> bool:
        console.print(Panel(escape(question), title="Permission needed", border_style="magenta"))
        try:
            return Confirm.ask("Allow?", default=False)
        except (KeyboardInterrupt, EOFError):
            return False

    def on_tool(tool_name: str, args: dict):
        shown = json.dumps(args, ensure_ascii=False)
        console.print(f"[dim]  > {tool_name} {escape(shown[:160])}[/]")

    memory = Memory(DATA / "memory.db")
    watcher = ModelWatcher(DATA, notify=notify)
    brains = build_brains(cfg)
    router = BrainRouter(brains, watcher, notify=notify)
    ctx = ToolContext(cfg=cfg, memory=memory, router=router, watcher=watcher,
                      confirm=confirm, notify=notify, on_tool=on_tool)
    ctx.extra["helpers"] = BrainRouter(build_helpers(cfg), None, notify=lambda m: None)
    load_builtin_tools()
    skills = load_skills(SKILLS, notify)

    with console.status("Checking my brains (which models are current)..."):
        watcher.refresh_all(brains)
    with console.status("Getting to know this laptop..."):
        laptop.get_profile()
    agent = Agent(cfg, router, memory, ctx, watcher)

    console.print(Panel.fit(f"[bold cyan]{name}[/] v{__version__}  -  {len(TOOLS)} tools"
                            f"{f', {len(skills)} skills' if skills else ''}  -  "
                            f"{memory.stats()['facts']} memories\nType /help for ideas.",
                            border_style="cyan"))
    console.print(status_table(router))
    if not router.usable():
        console.print("[bold red]No brain is ready.[/] Put at least one free API key in the [bold].env[/] "
                      "file (see README.md), then restart.")

    speak = bool(cfg["assistant"].get("speak_replies"))
    while True:
        try:
            text = console.input("\n[bold green]You >[/] ").strip()
        except (KeyboardInterrupt, EOFError):
            break
        if not text:
            continue
        low = text.lower()
        if low in ("/exit", "/quit", "exit", "quit"):
            break
        if low == "/help":
            console.print(HELP)
            continue
        if low == "/status":
            console.print(status_table(router))
            st = memory.stats()
            console.print(f"{len(TOOLS)} tools; memory: {st['facts']} facts, {st['messages']} messages")
            for w in watcher.recent_warnings(10, days=30):
                console.print(f"[yellow]* {escape(w)}[/]")
            continue
        if low == "/refresh":
            with console.status("Re-checking models..."):
                watcher.refresh_all(brains, force=True)
            console.print(status_table(router))
            continue
        if low == "/memory":
            facts = memory.all_facts()
            console.print("\n".join(f"#{i} [{c}] {escape(t)}" for i, c, t in facts) or "No memories yet.")
            continue
        if low.startswith("/forget"):
            arg = text.split(maxsplit=1)[1:] or [""]
            console.print("Forgotten." if arg[0].isdigit() and memory.forget(int(arg[0])) else "Usage: /forget <number>")
            continue
        if low.startswith("/speak"):
            speak = not low.endswith("off")
            console.print(f"Speaking replies: {'on' if speak else 'off'}")
            continue
        if low in ("/voice", "/v"):
            from .voice import record_until_enter, transcribe
            wav = DATA / "captures" / "voice_latest.wav"
            try:
                console.print("[bold red]Recording...[/] press Enter to stop.")
                secs = record_until_enter(wav)
                if secs < 0.5:
                    console.print("That was too short.")
                    continue
                with console.status("Listening..."):
                    text = transcribe(wav, cfg)
            except Exception as e:
                console.print(f"[red]Voice input failed: {escape(str(e))}[/]")
                continue
            if not text:
                console.print("I didn't catch anything.")
                continue
            console.print(f"[green]You said:[/] {escape(text)}")

        try:
            with console.status(f"{name} is thinking..."):
                reply = agent.handle(text)
        except KeyboardInterrupt:
            console.print("[yellow]Stopped.[/]")
            continue
        except Exception as e:
            console.print(f"[red]Something went wrong: {type(e).__name__}: {escape(str(e))}[/]")
            continue
        brain = agent.last_brain
        footer = f"{brain.name} - {brain.model}" if brain else ""
        console.print(Panel(escape(reply), title=f"[bold cyan]{name}[/]", subtitle=f"[dim]{escape(footer)}[/]",
                            border_style="cyan"))
        if speak:
            try:
                from .voice import speak as say
                say(reply, int(cfg["voice"].get("tts_rate", 185)))
            except Exception as e:
                console.print(f"[red]Couldn't speak: {escape(str(e))}[/]")

    if ctx.browser is not None:
        ctx.browser.close()
    console.print(f"[cyan]{name} signing off.[/]")
    sys.exit(0)
