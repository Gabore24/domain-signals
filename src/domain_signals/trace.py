"""Writes what the agent does, one JSON object per line (JSONL).

Every line has the run id, a timestamp and an event type, so one run can be read back
in order and many runs can be compared (which tools were called, how many tokens, why).
"""

import json
import time
import uuid
from pathlib import Path
from typing import Any


class Trace:
    def __init__(self, path: Path | None, domain: str) -> None:
        self.path = path
        self.run_id = uuid.uuid4().hex[:12]
        self.domain = domain
        self.events: list[dict[str, Any]] = []

    def log(self, event: str, **fields: Any) -> None:
        record = {
            "run_id": self.run_id,
            "ts": round(time.time(), 3),
            "domain": self.domain,
            "event": event,
            **fields,
        }
        self.events.append(record)
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
