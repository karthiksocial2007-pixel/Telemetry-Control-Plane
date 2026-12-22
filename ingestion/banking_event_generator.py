
"""Generate synthetic banking telemetry for all supported institutions and services."""

import random
import uuid
from datetime import datetime, timezone

from config.banking_schema import (
    TENANTS,
    SERVICE_NAMES,
    SERVICE_METRICS,
    METRIC_CATALOGUE,
    RESOURCES,
    get_thresholds,
    classify_value,
    TIMESTAMP_FORMAT,
)


SCENARIOS = ("normal", "warning", "critical", "random")


def _make_timestamp():
    """Return a UTC timestamp in the shared fixed-width format."""
    return datetime.now(timezone.utc).strftime(TIMESTAMP_FORMAT)


def _make_metric_value(metric_name, scenario):
    """Generate a value matching the requested severity where thresholds exist."""
    catalogue = METRIC_CATALOGUE[metric_name]
    minimum = catalogue["min"]
    maximum = catalogue["max"]
    value_type = catalogue["value_type"]
    limits = get_thresholds(metric_name)

    if scenario == "random":
        scenario = random.choice(("normal", "warning", "critical"))

    # Metrics without static thresholds are reserved for anomaly detection.
    if limits["direction"] == "none":
        if metric_name == "REQUEST_VOLUME":
            return random.randint(100, 10000)
        if metric_name == "THROUGHPUT":
            return round(random.uniform(10, 500), 2)
        return 0

    warning = limits["warning"]
    critical = limits["critical"]
    direction = limits["direction"]

    if direction == "lower_is_worse":
        if scenario == "normal":
            value = random.uniform(warning, 100)
        elif scenario == "warning":
            value = random.uniform(critical, warning - 0.01)
        else:
            value = random.uniform(max(minimum, 0), critical - 0.01)

    else:
        if scenario == "normal":
            upper = warning
            value = random.uniform(minimum, upper)
        elif scenario == "warning":
            value = random.uniform(warning + 0.01, critical)
        else:
            value = random.uniform(
                critical + 0.01,
                critical * 1.5 + 1
            )

    if maximum is not None:
        value = min(value, maximum)

    if value_type == "integer":
        value = int(round(value))

        # Ensure integer values actually fall into the requested category.
        if scenario == "warning" and direction == "higher_is_worse":
            value = max(value, int(warning) + 1)
            value = min(value, int(critical))
        elif scenario == "critical" and direction == "higher_is_worse":
            value = max(value, int(critical) + 1)
        elif scenario == "warning" and direction == "lower_is_worse":
            value = min(value, int(warning) - 1)
            value = max(value, int(critical))
        elif scenario == "critical" and direction == "lower_is_worse":
            value = min(value, int(critical) - 1)

    else:
        value = round(value, 2)

    return value


def generate_event(
    tenant_id,
    resource_id,
    service_name,
    metric_name,
    scenario="random",
    timestamp=None,
):
    """Generate one event using the shared eight-field banking contract."""

    if tenant_id not in TENANTS:
        raise ValueError("Unknown tenant: " + str(tenant_id))

    if resource_id not in RESOURCES.get(tenant_id, {}):
        raise ValueError("Resource does not belong to tenant: " + str(resource_id))

    if RESOURCES[tenant_id][resource_id] != service_name:
        raise ValueError("Resource does not belong to service: " + str(service_name))

    if service_name not in SERVICE_NAMES:
        raise ValueError("Unknown service: " + str(service_name))

    if metric_name not in SERVICE_METRICS[service_name]:
        raise ValueError(
            str(metric_name) + " is not supported by " + str(service_name)
        )

    if scenario not in SCENARIOS:
        raise ValueError("Scenario must be normal, warning, critical or random")

    value = _make_metric_value(metric_name, scenario)
    unit = METRIC_CATALOGUE[metric_name]["unit"]

    event = {
        "event_id": "EVT_" + uuid.uuid4().hex.upper(),
        "tenant_id": tenant_id,
        "resource_id": resource_id,
        "service_name": service_name,
        "metric_name": metric_name,
        "metric_value": value,
        "unit": unit,
        "timestamp": timestamp or _make_timestamp(),
    }

    return event


def generate_events(
    count=10,
    scenario="random",
    tenant_id=None,
    service_name=None,
):
    """Generate a batch of banking telemetry events."""

    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise ValueError("count must be a non-negative integer")

    if scenario not in SCENARIOS:
        raise ValueError("Invalid scenario: " + str(scenario))

    if tenant_id is not None and tenant_id not in TENANTS:
        raise ValueError("Unknown tenant: " + str(tenant_id))

    if service_name is not None and service_name not in SERVICE_NAMES:
        raise ValueError("Unknown service: " + str(service_name))

    combinations = []

    selected_tenants = [tenant_id] if tenant_id else TENANTS

    for bank in selected_tenants:
        for resource_id, resource_service in RESOURCES[bank].items():
            if service_name and resource_service != service_name:
                continue

            for metric_name in SERVICE_METRICS[resource_service]:
                combinations.append(
                    (bank, resource_id, resource_service, metric_name)
                )

    if count > 0 and not combinations:
        raise ValueError("No valid tenant, service and metric combinations found")

    events = []

    for index in range(count):
        bank, resource_id, service, metric = combinations[
            index % len(combinations)
        ]

        events.append(
            generate_event(
                tenant_id=bank,
                resource_id=resource_id,
                service_name=service,
                metric_name=metric,
                scenario=scenario,
            )
        )

    return events


def generate_multiple_events(count=10, scenario="random"):
    """Compatibility alias for callers using the Phase A function name."""
    return generate_events(count=count, scenario=scenario)
