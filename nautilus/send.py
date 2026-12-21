#!/usr/bin/python3
"""Fallback for the Nautilus Scripts menu."""
from pathlib import Path
import os
import sys

if len(sys.argv) == 2 and Path(sys.argv[1]).is_dir():
    app = Path.home() / ".local/share/valtsnap/main.py"
    os.execl("/usr/bin/python3", "python3", "-B", str(app), "--", str(Path(sys.argv[1]).absolute()))
