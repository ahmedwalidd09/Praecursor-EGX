"""Native Windows PySide6 desktop application for Praecursor-EGX."""
from importlib import metadata
from pathlib import Path
import re

APP_NAME = "Praecursor"
APP_TITLE = "Praecursor — Market Workspace"
APP_ID = "Praecursor.EGX.MarketWorkspace"


def app_version() -> str:
    """Return the single authoritative application version from pyproject / package metadata."""
    pyproject = Path(__file__).resolve().parents[3] / "pyproject.toml"
    if pyproject.is_file():
        match = re.search(r'^version\s*=\s*"([^"]+)"', pyproject.read_text(encoding="utf-8"), re.M)
        if match:
            return match.group(1)
    try:
        return metadata.version("praecursor")
    except metadata.PackageNotFoundError:
        return "0.6.0"
