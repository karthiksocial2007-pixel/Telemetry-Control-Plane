
import random
import uuid
from datetime import datetime, timezone

from config.schema import (
    TENANTS,
    RESOURCES,
    METRICS,
    DEFAULT_THRESHOLDS,
    EVENT_FIELDS,
    TIMESTAMP_FORMAT,
)


def generate_event(tenant_id, resource_id, metric_name, scenario="random"):
    if tenant_id not in TENANTS:
        raise ValueError("Invalid tenant_id")

    if resource_id not in RESOURCES[tenant_id]:
        raise ValueError("Resource does not belong to this tenant")

    if metric_name not in METRICS:
        raise ValueError("Invalid metric_name")

    if scenario not in ("random", "normal", "high"):
        raise ValueError("Invalid scenario")

    metric_info = METRICS[metric_name]
    minimum = metric_info["min"]
    maximum = metric_info["max"]

    warning = DEFAULT_THRESHOLDS[metric_name]["warning"]
    critical = DEFAULT_THRESHOLDS[metric_name]["critical"]

    if maximum is None:
        if metric_name == "RESPONSE_TIME":
            maximum = 3000
        else:
            maximum = 200

    if scenario == "normal":
        upper_limit = min(warning, maximum)
        metric_value = random.randint(minimum, upper_limit)

    elif scenario == "high":
        lower_limit = critical + 1
        if lower_limit > maximum:
            raise ValueError("No high value is possible for this metric")
        metric_value = random.randint(lower_limit, maximum)

    else:
        metric_value = random.randint(minimum, maximum)

    event = {
        "event_id": "EVT_" + uuid.uuid4().hex.upper(),
        "tenant_id": tenant_id,
        "resource_id": resource_id,
        "metric_name": metric_name,
        "metric_value": metric_value,
        "unit": metric_info["unit"],
        "timestamp": datetime.now(timezone.utc).strftime(
            TIMESTAMP_FORMAT
        ),
    }

    return event


def generate_multiple_events(count=10, scenario="random"):
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError("count must be a non-negative integer")

    if scenario not in ("random", "normal", "high"):
        raise ValueError("Invalid scenario")

    events = []

    for _ in range(count):
        tenant_id = random.choice(TENANTS)
        resource_id = random.choice(RESOURCES[tenant_id])
        metric_name = random.choice(list(METRICS.keys()))

        event = generate_event(
            tenant_id,
            resource_id,
            metric_name,
            scenario
        )

        events.append(event)

    return events
