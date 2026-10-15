"""Phase 7 navigation consolidation: registry sync, nav fallback, menu, redirects."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"


def _cfg():
    return json.loads((ROOT / "config" / "pages.json").read_text())


# ── 1. Nav resilience ────────────────────────────────────────────────────────
def test_static_pages_json_in_sync_with_config():
    static = json.loads((FRONTEND / "pages.json").read_text())
    assert static == _cfg(), "run: python scripts/sync_frontend_pages.py"


def test_nav_falls_back_to_static_registry():
    src = (FRONTEND / "_nav.js").read_text()
    assert "/api/pages" in src
    assert "/assets/pages.json" in src
    # the static fetch must be reachable when the API fetch fails
    assert src.index("/api/pages") < src.index("/assets/pages.json")
    assert ".catch(function() {" in src
