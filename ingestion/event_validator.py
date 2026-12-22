
import math
import re
from datetime import datetime

# Phase A schema
from config.schema import (
    TENANTS as PHASE_A_TENANTS,
    RESOURCES as PHASE_A_RESOURCES,
    METRICS as PHASE_A_METRICS,
    EVENT_FIELDS as PHASE_A_EVENT_FIELDS,
)

# Phase B banking schema
from config.banking_schema import (
    TENANTS as BANKING_TENANTS,
    SERVICE_NAMES,
    METRIC_CATALOGUE,
    EVENT_FIELDS as BANKING_EVENT_FIELDS,
    TIMESTAMP_FORMAT,
    service_for_resource,
    metric_applies,
)


def validate_event(event):
    """
    Validate either a Phase A telemetry event or a Phase B banking event.

    Banking events are identified by the presence of service_name.

    Returns:
        [] if the event is valid.
        A list of error messages if the event is invalid.
    """

    if not isinstance(event, dict):
        return ["Event must be a dictionary"]

    if "service_name" in event:
        return _validate_banking_event(event)

    return _validate_phase_a_event(event)


def _validate_phase_a_event(event):
    """Preserve the original Phase A validation behavior."""

    errors = []

    for field in PHASE_A_EVENT_FIELDS:
        if field not in event:
            errors.append("Missing required field: " + field)

    event_id = event.get("event_id")

    if not isinstance(event_id, str) or not event_id.strip():
        errors.append("event_id must be a non-empty string")

    tenant_id = event.get("tenant_id")

    if not isinstance(tenant_id, str) or not tenant_id.strip():
        errors.append("tenant_id must be a non-empty string")
        valid_tenant = False
    elif tenant_id not in PHASE_A_TENANTS:
        errors.append("Unknown tenant_id")
        valid_tenant = False
    else:
        valid_tenant = True

    resource_id = event.get("resource_id")

    if not isinstance(resource_id, str) or not resource_id.strip():
        errors.append("resource_id must be a non-empty string")
    elif valid_tenant and resource_id not in PHASE_A_RESOURCES[tenant_id]:
        errors.append("Resource does not belong to tenant")

    metric_name = event.get("metric_name")

    if not isinstance(metric_name, str) or not metric_name.strip():
        errors.append("metric_name must be a non-empty string")
        valid_metric = False
    elif metric_name not in PHASE_A_METRICS:
        errors.append("Unknown metric_name")
        valid_metric = False
    else:
        valid_metric = True

    unit = event.get("unit")

    if not isinstance(unit, str) or not unit.strip():
        errors.append("unit must be a non-empty string")
    elif valid_metric and unit != PHASE_A_METRICS[metric_name]["unit"]:
        errors.append("Incorrect unit for metric")

    value = event.get("metric_value")

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append("metric_value must be numeric")
    elif not math.isfinite(value):
        errors.append("metric_value must be finite")
    elif valid_metric:
        metric_info = PHASE_A_METRICS[metric_name]

        if value < metric_info["min"]:
            errors.append("metric_value is below minimum")

        maximum = metric_info["max"]

        if maximum is not None and value > maximum:
            errors.append("metric_value is above maximum")

        if (
            metric_name == "FAILED_REQUESTS"
            and not float(value).is_integer()
        ):
            errors.append("FAILED_REQUESTS must be a whole number")

    _validate_timestamp(event.get("timestamp"), errors)

    return errors


def _validate_banking_event(event):
    """Validate an event against the shared Phase B banking contract."""

    errors = []

    # Check required and unexpected fields.
    for field in BANKING_EVENT_FIELDS:
        if field not in event:
            errors.append("Missing required field: " + field)

    for field in event:
        if field not in BANKING_EVENT_FIELDS:
            errors.append("Unexpected field: " + field)

    # Validate event ID.
    event_id = event.get("event_id")

    if not isinstance(event_id, str) or not re.fullmatch(
        r"EVT_[A-Z0-9]+", event_id
    ):
        errors.append("event_id must match EVT_[A-Z0-9]+")

    # Validate tenant.
    tenant_id = event.get("tenant_id")

    if not isinstance(tenant_id, str) or tenant_id not in BANKING_TENANTS:
        errors.append("Unknown tenant_id")
        valid_tenant = False
    else:
        valid_tenant = True

    # Validate resource ownership.
    resource_id = event.get("resource_id")
    service_name = event.get("service_name")

    if not isinstance(resource_id, str) or not resource_id.strip():
        errors.append("resource_id must be a non-empty string")
        valid_resource = False

    elif valid_tenant:
        expected_service = service_for_resource(tenant_id, resource_id)

        if expected_service is None:
            errors.append("Resource does not belong to tenant")
            valid_resource = False
        else:
            valid_resource = True

            if service_name != expected_service:
                errors.append("service_name does not match resource")

    else:
        valid_resource = False

    # Validate service name.
    if not isinstance(service_name, str) or not service_name.strip():
        errors.append("service_name must be a non-empty string")
        valid_service = False

    elif service_name not in SERVICE_NAMES:
        errors.append("Unknown service_name")
        valid_service = False

    else:
        valid_service = True

    # Validate metric name.
    metric_name = event.get("metric_name")

    if not isinstance(metric_name, str) or not metric_name.strip():
        errors.append("metric_name must be a non-empty string")
        valid_metric = False

    elif metric_name not in METRIC_CATALOGUE:
        errors.append("Unknown metric_name")
        valid_metric = False

    else:
        valid_metric = True

    # Check whether metric belongs to the service.
    if valid_service and valid_metric:
        if not metric_applies(service_name, metric_name):
            errors.append("Metric does not apply to service")

    # Validate unit.
    unit = event.get("unit")

    if not isinstance(unit, str) or not unit.strip():
        errors.append("unit must be a non-empty string")

    elif valid_metric and unit != METRIC_CATALOGUE[metric_name]["unit"]:
        errors.append("Incorrect unit for metric")

    # Validate metric value.
    value = event.get("metric_value")

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append("metric_value must be numeric")

    elif not math.isfinite(value):
        errors.append("metric_value must be finite")

    elif valid_metric:
        metric_info = METRIC_CATALOGUE[metric_name]

        if value < metric_info["min"]:
            errors.append("metric_value is below minimum")

        maximum = metric_info["max"]

        if maximum is not None and value > maximum:
            errors.append("metric_value is above maximum")

        if (
            metric_info["value_type"] == "integer"
            and not float(value).is_integer()
        ):
            errors.append("metric_value must be a whole number")

    # Validate timestamp.
    _validate_timestamp(event.get("timestamp"), errors)

    return errors


def _validate_timestamp(timestamp, errors):
    """Validate timestamp using the shared fixed UTC format."""

    if not isinstance(timestamp, str) or not timestamp.strip():
        errors.append("timestamp must be a non-empty string")
        return

    try:
        parsed = datetime.strptime(timestamp, TIMESTAMP_FORMAT)

        if parsed.strftime(TIMESTAMP_FORMAT) != timestamp:
            errors.append("timestamp must use the fixed UTC format")

        if not timestamp.endswith("Z"):
            errors.append("timestamp must be in UTC and end with Z")

    except (ValueError, TypeError):
        errors.append("timestamp must use the fixed UTC format")
