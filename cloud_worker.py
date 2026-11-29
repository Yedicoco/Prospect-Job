#!/usr/bin/env python3
"""Cloud runner for the Yallah prospecting engine.

The database is restored from the latest GitHub Actions artifact before this
script runs and uploaded again after the cycle. No outbound messages are sent.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get("YALLAH_DB", ROOT / "data" / "yallah.sqlite3"))
DB.parent.mkdir(parents=True, exist_ok=True)

# Import the same application bootstrap used by the web server so every module
# and migration is initialized consistently.
import webapp
import prospector


def main() -> int:
    webapp.initialize()
    with webapp.connect() as con:
        result = prospector.scheduler_tick(con)
        dashboard = prospector.dashboard(con)
        connector = dashboard.get("config", {}).get("recherche_web", "inconnue")
        summary = {
            "executed_at": datetime.now(timezone.utc).isoformat(),
            "database": str(DB),
            "research_connector": connector,
            "cycle": result,
            "stats": dashboard.get("stats", {}),
            "autopilot": dashboard.get("autopilot", {}),
            "outbound_messages_sent": 0,
        }
    output = ROOT / "data" / "last_cloud_cycle.json"
    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    if os.getenv("YALLAH_RESEARCH_ENABLED") == "1" and not os.getenv("YALLAH_RESEARCH_API_URL"):
        print("ERROR: YALLAH_RESEARCH_ENABLED=1 but YALLAH_RESEARCH_API_URL is missing.", file=sys.stderr)
        return 2
    if os.getenv("YALLAH_RESEARCH_ENABLED") != "1":
        print("WARNING: cloud cycle ran, but external B2B web research is disabled (no connector configured).", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
