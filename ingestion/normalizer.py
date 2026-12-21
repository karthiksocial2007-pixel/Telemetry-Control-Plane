
import uuid
from datetime import datetime, timezone

from config.schema import METRICS, TIMESTAMP_FORMAT
from ingestion.event_validator import validate_event


METRIC_ALIASES = {
    "CPU_USAGE": "CPU",
    "MEMORY_USAGE": "MEMORY",
    "NETWORK_USAGE": "NETWORK",
}


def normalize_event(raw):
    if not isinstance(raw, dict):
        raise ValueError("Input must be a dictionary")

    # Copy input so the original dictionary is never modified.
    data = raw.copy()

    # Support field aliases.
    tenant_id = data.get("tenant_id", data.get("tenant"))
    resource_id = data.get("resource_id", data.get("server"))
    metric_name = data.get("metric_name", data.get("metric"))
    metric_value = data.get("metric_value", data.get("value"))

    # Normalize identifiers and metric names.
    if isinstance(tenant_id, str):
        tenant_id = tenant_id.strip().upper()

    if isinstance(resource_id, str):
        resource_id = resource_id.strip().upper()

    if isinstance(metric_name, str):
        metric_name = metric_name.strip().upper()
        metric_name = METRIC_ALIASES.get(metric_name, metric_name)

    # Convert numeric text into a number.
    if isinstance(metric_value, str):
        try:
            metric_value = float(metric_value.strip())

            if metric_value.is_integer():
                metric_value = int(metric_value)
        except ValueError:
            raise ValueError("metric_value must contain a numeric value")

    # Fill missing event ID.
    event_id = data.get("event_id")
    if event_id is None:
        event_id = "EVT_" + uuid.uuid4().hex.upper()

    # Fill missing timestamp.
    timestamp = data.get("timestamp")
    if timestamp is None:
        timestamp = datetime.now(timezone.utc)

    if isinstance(timestamp, datetime):
        if timestamp.tzinfo is None:
            raise ValueError("Timestamp must include a timezone")
        timestamp = timestamp.astimezone(timezone.utc).strftime(
            TIMESTAMP_FORMAT
        )
    elif isinstance(timestamp, str):
        try:
            parsed_timestamp = datetime.fromisoformat(
                timestamp.replace("Z", "+00:00")
            )

            if (
                parsed_timestamp.tzinfo is None
                or parsed_timestamp.utcoffset() is None
            ):
                raise ValueError("Timestamp must include a timezone")

            timestamp = parsed_timestamp.astimezone(timezone.utc).strftime(
                TIMESTAMP_FORMAT
            )
        except ValueError:
            raise ValueError("Invalid ISO 8601 timestamp")
    else:
        raise ValueError("Invalid timestamp type")

    # Fill missing unit using the shared schema.
    unit = data.get("unit")
    if unit is None and metric_name in METRICS:
        unit = METRICS[metric_name]["unit"]

    normalized = {
        "event_id": event_id,
        "tenant_id": tenant_id,
        "resource_id": resource_id,
        "metric_name": metric_name,
        "metric_value": metric_value,
        "unit": unit,
        "timestamp": timestamp,
    }

    errors = validate_event(normalized)

    if errors:
        raise ValueError("; ".join(errors))

    return normalized
