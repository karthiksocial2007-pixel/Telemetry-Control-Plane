
import math
from datetime import datetime

from config.schema import (
    TENANTS,
    RESOURCES,
    METRICS,
    EVENT_FIELDS,
)


def validate_event(event):
    errors = []

    if not isinstance(event, dict):
        return ["Event must be a dictionary"]

    for field in EVENT_FIELDS:
        if field not in event:
            errors.append("Missing required field: " + field)

    event_id = event.get("event_id")
    if not isinstance(event_id, str) or not event_id.strip():
        errors.append("event_id must be a non-empty string")

    tenant_id = event.get("tenant_id")
    if not isinstance(tenant_id, str) or not tenant_id.strip():
        errors.append("tenant_id must be a non-empty string")
        valid_tenant = False
    elif tenant_id not in TENANTS:
        errors.append("Unknown tenant_id")
        valid_tenant = False
    else:
        valid_tenant = True

    resource_id = event.get("resource_id")
    if not isinstance(resource_id, str) or not resource_id.strip():
        errors.append("resource_id must be a non-empty string")
    elif valid_tenant and resource_id not in RESOURCES[tenant_id]:
        errors.append("Resource does not belong to tenant")

    metric_name = event.get("metric_name")
    if not isinstance(metric_name, str) or not metric_name.strip():
        errors.append("metric_name must be a non-empty string")
        valid_metric = False
    elif metric_name not in METRICS:
        errors.append("Unknown metric_name")
        valid_metric = False
    else:
        valid_metric = True

    unit = event.get("unit")
    if not isinstance(unit, str) or not unit.strip():
        errors.append("unit must be a non-empty string")
    elif valid_metric and unit != METRICS[metric_name]["unit"]:
        errors.append("Incorrect unit for metric")

    value = event.get("metric_value")

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append("metric_value must be numeric")
    elif isinstance(value, float) and not math.isfinite(value):
        errors.append("metric_value must be finite")
    elif valid_metric:
        metric_info = METRICS[metric_name]

        if value < metric_info["min"]:
            errors.append("metric_value is below minimum")

        maximum = metric_info["max"]
        if maximum is not None and value > maximum:
            errors.append("metric_value is above maximum")

        if metric_name == "FAILED_REQUESTS" and isinstance(value, float):
            if not value.is_integer():
                errors.append("FAILED_REQUESTS must be a whole number")

    timestamp = event.get("timestamp")

    if not isinstance(timestamp, str) or not timestamp.strip():
        errors.append("timestamp must be a non-empty string")
    else:
        try:
            parsed_timestamp = datetime.fromisoformat(
                timestamp.replace("Z", "+00:00")
            )

            if (
                parsed_timestamp.tzinfo is None
                or parsed_timestamp.utcoffset() is None
            ):
                errors.append("timestamp must include a timezone")

        except (ValueError, TypeError):
            errors.append("timestamp must be valid ISO 8601")

    return errors
