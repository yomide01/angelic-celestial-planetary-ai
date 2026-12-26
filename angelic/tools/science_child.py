"""A calculation in a program of its own: the numerical libraries are compiled code, and when one of them falls over it takes the whole
program with it. Here it only takes this small one. usage: python -m angelic.tools.science_child <file with {"work", "to"}>"""
from __future__ import annotations

import json
import sys


def main() -> None:
    with open(sys.argv[1], encoding="utf-8") as f:
        got = json.load(f)
    from .science import worked_out
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(json.dumps({"out": worked_out(got["work"], got["to"])}))


if __name__ == "__main__":
    main()
