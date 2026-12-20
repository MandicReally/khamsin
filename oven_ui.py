#!/usr/bin/env python3
"""Start Khamsin. The code is in the app folder."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "app"))

from oven_ui import main

if __name__ == "__main__":
    raise SystemExit(main())
