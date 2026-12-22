
import uuid
import math
from datetime import datetime, timezone

# Phase A schema
from config.schema import (
    METRICS as PHASE_A_METRICS,
    TIMESTAMP_FORMAT,
)

# Phase B banking schema
from config.banking_schema import (
    METRIC_CATALOGUE,
)

from ingestion.event_validator import validate_event


METRIC_ALIASES = {
    "CPU_USAGE": "CPU",
    "MEMORY_USAGE": "MEMORY",
    "NETWORK_USAGE": "NETWORK",
}


def _normalize_timestamp(timestamp):
    """Convert a timestamp into the shared fixed-width UTC format."""

    if timestamp is None:
        timestamp = datetime.now(timezone.utc)

    if isinstance(timestamp, datetime):
        parsed = timestamp

    elif isinstance(timestamp, str):
        try:
            parsed = datetime.fromisoformat(
                timestamp.replace("Z", "+00:00")
            )
        except ValueError:
            raise ValueError("Invalid ISO 8601 timestamp")

    else:
        raise ValueError("Invalid timestamp type")

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Timestamp must include a timezone")

    return parsed.astimezone(timezone.utc).strftime(TIMESTAMP_FORMAT)


def _normalize_numeric_value(value):
    """Convert numeric text to int or float."""

    if isinstance(value, bool):
        raise ValueError("metric_value must be numeric")

    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            raise ValueError("metric_value must contain a numeric value")

    if not isinstance(value, (int, float)):
        raise ValueError("metric_value must be numeric")

    if not math.isfinite(value):
        raise ValueError("metric_value must be finite")

    if isinstance(value, float) and value.is_integer():
        value = int(value)

    return value


def normalize_event(raw):
    """
    Normalize either a Phase A or Phase B telemetry event.

    Phase B banking events are identified by service_name.
    The original input dictionary is never modified.
    """

    if not isinstance(raw, dict):
        raise ValueError("Input must be a dictionary")

    data = raw.copy()

    if "service_name" in data or "service" in data:
        return _normalize_banking_event(data)

    return _normalize_phase_a_event(data)


def _normalize_phase_a_event(data):
    """Preserve the original Phase A normalization behavior."""

    tenant_id = data.get("tenant_id", data.get("tenant"))
    resource_id = data.get("resource_id", data.get("server"))
    metric_name = data.get("metric_name", data.get("metric"))
    metric_value = data.get("metric_value", data.get("value"))

    if isinstance(tenant_id, str):
        tenant_id = tenant_id.strip().upper()

    if isinstance(resource_id, str):
        resource_id = resource_id.strip().upper()

    if isinstance(metric_name, str):
        metric_name = metric_name.strip().upper()
        metric_name = METRIC_ALIASES.get(metric_name, metric_name)

    metric_value = _normalize_numeric_value(metric_value)

    event_id = data.get("event_id")

    if event_id is None:
        event_id = "EVT_" + uuid.uuid4().hex.upper()

    timestamp = _normalize_timestamp(data.get("timestamp"))

    unit = data.get("unit")

    if unit is None and metric_name in PHASE_A_METRICS:
        unit = PHASE_A_METRICS[metric_name]["unit"]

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


def _normalize_banking_event(data):
    """Normalize a banking event using the Phase B contract."""

    # Read banking fields and support simple input aliases.
    tenant_id = data.get("tenant_id", data.get("tenant"))
    resource_id = data.get("resource_id", data.get("server"))
    service_name = data.get("service_name", data.get("service"))
    metric_name = data.get("metric_name", data.get("metric"))
    metric_value = data.get("metric_value", data.get("value"))

    # Normalize identifiers.
    if isinstance(tenant_id, str):
        tenant_id = tenant_id.strip().upper()

    if isinstance(resource_id, str):
        resource_id = resource_id.strip().upper()

    if isinstance(service_name, str):
        service_name = service_name.strip().upper()

    if isinstance(metric_name, str):
        metric_name = metric_name.strip().upper()
        metric_name = METRIC_ALIASES.get(metric_name, metric_name)

    # Normalize numeric value.
    metric_value = _normalize_numeric_value(metric_value)

    # Generate an event ID if missing.
    event_id = data.get("event_id")

    if event_id is None:
        event_id = "EVT_" + uuid.uuid4().hex.upper()

    # Normalize timestamp.
    timestamp = _normalize_timestamp(data.get("timestamp"))

    # Fill missing unit from banking metric catalogue.
    unit = data.get("unit")

    if unit is None and metric_name in METRIC_CATALOGUE:
        unit = METRIC_CATALOGUE[metric_name]["unit"]

    # Build exactly the eight fields in the banking contract.
    normalized = {
        "event_id": event_id,
        "tenant_id": tenant_id,
        "resource_id": resource_id,
        "service_name": service_name,
        "metric_name": metric_name,
        "metric_value": metric_value,
        "unit": unit,
        "timestamp": timestamp,
    }

    errors = validate_event(normalized)

    if errors:
        raise ValueError("; ".join(errors))

    return normalized
