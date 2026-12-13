#!/usr/bin/env python3
"""Run the offline coordinator refresh baseline."""

from __future__ import annotations

import sys
from importlib import import_module
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
main = import_module("custom_components.abcemergency.refresh_benchmark").main

if __name__ == "__main__":
    main()
