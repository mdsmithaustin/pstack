#!/usr/bin/env python3
"""Compatibility entry point for saved review evidence and review plans."""
from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("no-mistakes.py")), run_name="__main__")
