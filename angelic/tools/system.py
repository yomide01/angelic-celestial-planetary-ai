"""Laptop knowledge."""
from .. import laptop
from . import tool

SECTIONS = ["summary", "hardware", "storage", "battery", "network", "apps", "startup"]
MEANS = {"hardware": "cpu processor ram memory gpu graphics screen display specs specification model bios camera", "storage": "disk disks drive drives space ssd hdd",
         "network": "wifi internet ip", "apps": "programs software installed", "startup": "boot autostart", "battery": "charge power",
         "summary": "status all everything overview uptime time windows os"}


def _section(said) -> str:
    """The section that was meant: "Battery", "ram" and "disk space" are clear enough."""
    words = str(said or "summary").lower().replace("-", "").replace("_", " ").split()
    return next((s for w in words for s in SECTIONS if w == s or w in MEANS[s].split()), "")


@tool("laptop_info",
      "Facts about this laptop. section: summary (live status: time, CPU, RAM, battery, Wi-Fi), hardware (full "
      "specs), storage, battery (charge + health), network, apps (installed programs), startup (programs that run at "
      "boot).",
      {"section": {"type": "string", "enum": SECTIONS},
       "filter": {"type": "string", "description": "Optional text filter for apps"}},
      ["section"])
def laptop_info(ctx, section: str = "summary", filter: str = ""):
    asked, section = section, _section(section)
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
    if section == "startup":
        return laptop.startup_items()
    return f"Error: there's no section {asked!r}. Use one of: {', '.join(SECTIONS)}."
