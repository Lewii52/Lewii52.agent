from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


class SignalState:
    """Persist sent signal keys in JSON to prevent duplicates across cron runs."""

    def __init__(self, path: str | Path = "data/state.json", ttl_hours: int = 72) -> None:
        self.path = Path(path)
        self.ttl_hours = ttl_hours
        self.sent: dict[str, str] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.sent = {}
            return
        try:
            raw: dict[str, Any] = json.loads(self.path.read_text(encoding="utf-8"))
            sent = raw.get("sent", {})
            if isinstance(sent, dict):
                self.sent = {str(k): str(v) for k, v in sent.items()}
        except Exception:
            self.sent = {}

    def prune(self, now_utc: datetime | None = None) -> int:
        now = now_utc or datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=self.ttl_hours)
        removed = 0
        kept: dict[str, str] = {}
        for k, ts_str in self.sent.items():
            try:
                ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                if ts >= cutoff:
                    kept[k] = ts_str
                else:
                    removed += 1
            except Exception:
                removed += 1
        self.sent = kept
        return removed

    def has(self, key: str) -> bool:
        return key in self.sent

    def mark(self, key: str, now_utc: datetime | None = None) -> None:
        ts = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        self.sent[key] = ts.isoformat().replace("+00:00", "Z")

    def save(self, now_utc: datetime | None = None) -> None:
        self.prune(now_utc)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "updated_at": (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "sent": dict(sorted(self.sent.items())),
        }
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.path)
