"""Paths and configuration loading."""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
# memory, logs, caches, browser profile (private, git-ignored). Tests point JUNIOR_DATA at a temporary folder
# so they never touch the real memory, logs or settings.
DATA = Path(os.environ["JUNIOR_DATA"]) if os.environ.get("JUNIOR_DATA") else ROOT / "data"
SKILLS = ROOT / "skills"      # skills Jarvis wrote for itself (with your approval)


def load_config() -> dict:
    load_dotenv(ROOT / ".env")
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    for d in (DATA, SKILLS, DATA / "captures"):
        d.mkdir(parents=True, exist_ok=True)
    cfg.setdefault("assistant", {})
    cfg.setdefault("safety", {})
    cfg.setdefault("voice", {})
    cfg.setdefault("brains", [])
    return cfg
