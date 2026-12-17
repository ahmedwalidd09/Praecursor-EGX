"""Stable workspace route registry for the left navigation rail and Ctrl+0..7."""
from dataclasses import dataclass


@dataclass(frozen=True)
class WorkspaceRoute:
    route_id: str
    label: str
    icon_name: str
    shortcut: str
    description: str


ROUTES: tuple[WorkspaceRoute, ...] = (
    WorkspaceRoute("terminal", "Terminal", "terminal", "Ctrl+0", "Live Halan tape, L2 order book, T+0 scalp radar, and Telda ticket desk"),
    WorkspaceRoute("overview", "Overview", "overview", "Ctrl+1", "Session summary, original top five, and attention items"),
    WorkspaceRoute("candidates", "Candidates", "candidates", "Ctrl+2", "Saved shortlist, levels, chart instrument, and eligibility"),
    WorkspaceRoute("history", "Prediction history", "history", "Ctrl+3", "Frozen predictions compared against actual market outcomes"),
    WorkspaceRoute("research", "Research", "research", "Ctrl+4", "Paired performance, model gates, and shadow experiments"),
    WorkspaceRoute("news", "News", "news", "Ctrl+5", "Official EGX notices and local personal-use RSS headlines"),
    WorkspaceRoute("operations", "Operations", "operations", "Ctrl+6", "Cloud workflow health, Cairo schedules, and sync diagnostics"),
    WorkspaceRoute("settings", "Settings", "settings", "Ctrl+7", "Appearance, local cache, access gate, and application info"),
)

ROUTE_MAP: dict[str, WorkspaceRoute] = {r.route_id: r for r in ROUTES}
PRIMARY_ROUTES: tuple[WorkspaceRoute, ...] = ROUTES[:-1]
BOTTOM_ROUTES: tuple[WorkspaceRoute, ...] = (ROUTES[-1],)
