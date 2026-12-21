import json
from datetime import datetime, timezone

from config.schema import TIMESTAMP_FORMAT


def log_event(event_name, level="INFO", **fields):
    """Print one structured JSON log line."""
    record = {
        "timestamp": datetime.now(timezone.utc).strftime(TIMESTAMP_FORMAT),
        "level": level,
        "event": event_name,
    }
    for key, value in fields.items():
        record.setdefault(key, value)
    print(json.dumps(record, default=str))