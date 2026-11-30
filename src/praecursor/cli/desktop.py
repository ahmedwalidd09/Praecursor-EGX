"""Console/GUI script launcher for `praecursor-desktop` and PyInstaller entry."""

from __future__ import annotations

import sys

from praecursor.desktop.app import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
