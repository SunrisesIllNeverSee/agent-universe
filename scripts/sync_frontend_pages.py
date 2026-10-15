#!/usr/bin/env python3
"""Regenerate frontend/pages.json from config/pages.json (the static nav fallback)."""
import json
from pathlib import Path

root = Path(__file__).resolve().parent.parent
data = json.loads((root / "config" / "pages.json").read_text())
(root / "frontend" / "pages.json").write_text(
    json.dumps(data, indent=2, ensure_ascii=False) + "\n"
)
print("frontend/pages.json regenerated")
