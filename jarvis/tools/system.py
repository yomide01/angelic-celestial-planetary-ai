"""Laptop knowledge."""
from .. import laptop
from . import tool

SECTIONS = ["summary", "hardware", "storage", "battery", "network", "apps", "processes", "startup"]


@tool("laptop_info",
      "Facts about this laptop. section: summary (live status: time, CPU, RAM, battery, Wi-Fi), hardware (full "
      "specs), storage, battery (charge + health), network, apps (installed programs), processes (top by memory), "
      "startup (programs that run at boot). For anything else, use run_powershell.",
      {"section": {"type": "string", "enum": SECTIONS},
       "filter": {"type": "string", "description": "Optional text filter for apps/processes"}},
      ["section"])
def laptop_info(ctx, section: str = "summary", filter: str = ""):
    if section == "summary":
        return laptop.live_status() + "\n\n" + laptop.summary()
    if section == "hardware":
        return laptop.hardware(laptop.get_profile(refresh=True))
    if section == "storage":
        return laptop.storage()
    if section == "battery":
        return laptop.battery()
    if section == "network":
        return laptop.network()
    if section == "apps":
        return laptop.installed_apps(filter)
    if section == "processes":
        return laptop.processes(filter)
    if section == "startup":
        return laptop.startup_items()
    return f"Unknown section. Use one of: {', '.join(SECTIONS)}"
