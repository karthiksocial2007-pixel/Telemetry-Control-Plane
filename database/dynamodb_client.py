"""Storage for telemetry events and threshold policies (Member 3).

Two stores share one interface:
    InMemoryStore()  - for development and tests, no AWS needed.
    DynamoStore(region, events_table, policies_table, resource=None)
                     - real DynamoDB through boto3.

Both provide:
    save_event(event) -> bool            # False = duplicate
    get_events(tenant_id, resource_id, start=None, end=None,
               metric_name=None) -> list[dict]   # oldest first
    save_policy(tenant_id, metric_name, warning, critical) -> None
    get_policy(tenant_id, metric_name) -> {"warning": n, "critical": n} or None

Importing this module does not print, connect to AWS or read files.
"""

import math
from decimal import Decimal

from config.schema import EVENT_FIELDS, METRICS, RESOURCES, TENANTS, StorageError
from config.banking_schema import (
    EVENT_FIELDS as BANKING_EVENT_FIELDS,
    METRIC_CATALOGUE as BANKING_METRIC_CATALOGUE,
    RESOURCES as BANKING_RESOURCES,
    TENANTS as BANKING_TENANTS,
)

# Highest character used to close the end bound so that every
# "timestamp#event_id" sort key with that timestamp is included.
SK_SEPARATOR = "#"
SK_END_SUFFIX = SK_SEPARATOR + "\uffff"

MAX_ATTEMPTS = 3  # boto3 standard retry mode, limited attempts


# ---------------------------------------------------------------- checks

def _is_number(value):
    """True for finite int, float or Decimal; bool, NaN and infinity are not."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return False
    if isinstance(value, Decimal):
        return value.is_finite()
    return math.isfinite(value)


def _check_tenant(tenant_id):
    if tenant_id not in TENANTS:
        raise ValueError(f"Unknown tenant: {tenant_id}")


def _check_resource(tenant_id, resource_id):
    _check_tenant(tenant_id)
    if resource_id not in RESOURCES[tenant_id]:
        raise ValueError(
            f"Resource {resource_id} does not belong to tenant {tenant_id}")


def _check_metric(metric_name):
    if metric_name not in METRICS:
        raise ValueError(f"Unknown metric: {metric_name}")


def _check_event(event):
    if not isinstance(event, dict):
        raise ValueError("Event must be a dict")
    missing = [field for field in EVENT_FIELDS if field not in event]
    if missing:
        raise ValueError("Missing field: " + ", ".join(missing))
    _check_resource(event["tenant_id"], event["resource_id"])
    if not _is_number(event["metric_value"]):
        raise ValueError("metric_value must be a number")
    if not isinstance(event["timestamp"], str) or not event["timestamp"]:
        raise ValueError("timestamp must be a non-empty string")
    if not isinstance(event["event_id"], str) or not event["event_id"]:
        raise ValueError("event_id must be a non-empty string")


def _check_policy(tenant_id, metric_name, warning, critical):
    _check_tenant(tenant_id)
    _check_metric(metric_name)
    if not _is_number(warning) or not _is_number(critical):
        raise ValueError("warning and critical must be numbers")
    if warning < 0 or critical < 0:
        raise ValueError("warning and critical must not be negative")
    if warning >= critical:
        raise ValueError("warning must be lower than critical")


def _check_range(start, end):
    for name, value in (("start", start), ("end", end)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{name} must be a timestamp string or None")


# ---------------------------------------------------------------- keys

def _pk(tenant_id, resource_id):
    return f"{tenant_id}#{resource_id}"


def _sk(timestamp, event_id):
    return f"{timestamp}{SK_SEPARATOR}{event_id}"


def _bounds(start, end):
    """Return (low, high) sort-key bounds; either may be None."""
    low = start if start is not None else None
    high = end + SK_END_SUFFIX if end is not None else None
    return low, high


def _event_only(item):
    """Return exactly the seven standard event fields."""
    return {field: item[field] for field in EVENT_FIELDS}


# ---------------------------------------------------------------- numbers

def _to_decimal(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    return value


def _from_decimal(value):
    if isinstance(value, Decimal):
        if value == value.to_integral_value() and value.as_tuple().exponent >= 0:
            return int(value)
        return float(value)
    return value


def _error_code(exc):
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return response.get("Error", {}).get("Code")
    return None


def _is_duplicate_error(exc):
    return (_error_code(exc) == "ConditionalCheckFailedException"
            or type(exc).__name__ == "ConditionalCheckFailedException")


# ---------------------------------------------------------------- in memory

class InMemoryStore:
    """Dictionary-backed store with the same rules as DynamoStore."""

    def __init__(self):
        self._events = {}    # pk -> {sk: item}
        self._policies = {}  # (tenant_id, metric_name) -> policy

    def save_event(self, event):
        _check_event(event)
        pk = _pk(event["tenant_id"], event["resource_id"])
        sk = _sk(event["timestamp"], event["event_id"])
        partition = self._events.setdefault(pk, {})
        if sk in partition:
            return False
        item = {"pk": pk, "sk": sk}
        item.update(_event_only(event))
        partition[sk] = item
        return True

    def get_events(self, tenant_id, resource_id, start=None, end=None,
                   metric_name=None):
        _check_resource(tenant_id, resource_id)
        _check_range(start, end)
        if metric_name is not None:
            _check_metric(metric_name)
        low, high = _bounds(start, end)
        partition = self._events.get(_pk(tenant_id, resource_id), {})
        result = []
        for sk in sorted(partition):
            if low is not None and sk < low:
                continue
            if high is not None and sk > high:
                continue
            item = partition[sk]
            if metric_name is not None and item["metric_name"] != metric_name:
                continue
            result.append(_event_only(item))
        return result

    def save_policy(self, tenant_id, metric_name, warning, critical):
        _check_policy(tenant_id, metric_name, warning, critical)
        self._policies[(tenant_id, metric_name)] = {
            "warning": warning, "critical": critical}

    def get_policy(self, tenant_id, metric_name):
        _check_tenant(tenant_id)
        _check_metric(metric_name)
        policy = self._policies.get((tenant_id, metric_name))
        return dict(policy) if policy is not None else None




def _check_banking_tenant(tenant_id):
    if tenant_id not in BANKING_TENANTS:
        raise ValueError(f"Unknown banking tenant: {tenant_id}")


def _check_banking_resource(tenant_id, resource_id):
    _check_banking_tenant(tenant_id)
    if resource_id not in BANKING_RESOURCES.get(tenant_id, {}):
        raise ValueError(
            f"Resource {resource_id} does not belong to tenant {tenant_id}"
        )


def _check_banking_metric(metric_name):
    if metric_name not in BANKING_METRIC_CATALOGUE:
        raise ValueError(f"Unknown banking metric: {metric_name}")


def _check_banking_event(event):
    if not isinstance(event, dict):
        raise ValueError("Event must be a dict")

    missing = [field for field in BANKING_EVENT_FIELDS if field not in event]
    if missing:
        raise ValueError("Missing field: " + ", ".join(missing))

    _check_banking_resource(event["tenant_id"], event["resource_id"])
    _check_banking_metric(event["metric_name"])

    if not _is_number(event["metric_value"]):
        raise ValueError("metric_value must be a number")
    if not isinstance(event["timestamp"], str) or not event["timestamp"]:
        raise ValueError("timestamp must be a non-empty string")
    if not isinstance(event["event_id"], str) or not event["event_id"]:
        raise ValueError("event_id must be a non-empty string")


def _check_banking_policy(tenant_id, metric_name, warning, critical):
    _check_banking_tenant(tenant_id)
    _check_banking_metric(metric_name)

    if not _is_number(warning) or not _is_number(critical):
        raise ValueError("warning and critical must be numbers")
    if warning < 0 or critical < 0:
        raise ValueError("warning and critical must not be negative")
    if warning >= critical:
        raise ValueError("warning must be lower than critical")


# ---------------------------------------------------------------- profiles

# DynamoStore serves both phases from the same tables. The tenant ID picks
# the rule set, so Phase A (COMPANY_*) and Phase B (BANK_*) never share rules.
PHASE_A = {
    "check_event": _check_event,
    "check_resource": _check_resource,
    "check_metric": _check_metric,
    "check_policy": _check_policy,
    "check_tenant": _check_tenant,
    "fields": EVENT_FIELDS,
}
PHASE_B = {
    "check_event": _check_banking_event,
    "check_resource": _check_banking_resource,
    "check_metric": _check_banking_metric,
    "check_policy": _check_banking_policy,
    "check_tenant": _check_banking_tenant,
    "fields": BANKING_EVENT_FIELDS,
}


def _profile(tenant_id):
    """Phase A for COMPANY_* tenants; the banking rules for everything else,
    so an unknown tenant is rejected by the banking checks."""
    return PHASE_A if tenant_id in TENANTS else PHASE_B


# ---------------------------------------------------------------- DynamoDB

class DynamoStore:
    """DynamoDB-backed store.

    TelemetryEvents:   pk = tenant_id#resource_id, sk = timestamp#event_id
    ThresholdPolicies: pk = tenant_id, sk = metric_name

    Pass resource= to inject a fake object in tests. When it is None,
    a boto3 resource is created with standard retry mode. No network
    call happens until a method is used.
    """

    def __init__(self, region, events_table, policies_table, resource=None):
        if resource is None:
            import boto3
            from botocore.config import Config
            config = Config(retries={"mode": "standard",
                                     "max_attempts": MAX_ATTEMPTS})
            resource = boto3.resource("dynamodb", region_name=region,
                                      config=config)
        self._events = resource.Table(events_table)
        self._policies = resource.Table(policies_table)

    def save_event(self, event):
        tenant_id = event.get("tenant_id") if isinstance(event, dict) else None
        profile = _profile(tenant_id)
        profile["check_event"](event)
        item = {
            "pk": _pk(event["tenant_id"], event["resource_id"]),
            "sk": _sk(event["timestamp"], event["event_id"]),
        }
        for field in profile["fields"]:
            item[field] = _to_decimal(event[field])
        try:
            self._events.put_item(
                Item=item, ConditionExpression="attribute_not_exists(pk)")
        except Exception as exc:
            if _is_duplicate_error(exc):
                return False
            raise StorageError(f"save_event failed: {exc}") from exc
        return True

    def get_events(self, tenant_id, resource_id, start=None, end=None,
                   metric_name=None):
        profile = _profile(tenant_id)
        profile["check_resource"](tenant_id, resource_id)
        _check_range(start, end)
        if metric_name is not None:
            profile["check_metric"](metric_name)
        low, high = _bounds(start, end)
        if low is not None and high is not None and low > high:
            return []

        values = {":pk": _pk(tenant_id, resource_id)}
        condition = "pk = :pk"
        if low is not None and high is not None:
            condition += " AND sk BETWEEN :lo AND :hi"
            values[":lo"] = low
            values[":hi"] = high
        elif low is not None:
            condition += " AND sk >= :lo"
            values[":lo"] = low
        elif high is not None:
            condition += " AND sk <= :hi"
            values[":hi"] = high

        kwargs = {
            "KeyConditionExpression": condition,
            "ExpressionAttributeValues": values,
            "ScanIndexForward": True,
        }
        if metric_name is not None:
            kwargs["FilterExpression"] = "#m = :m"
            kwargs["ExpressionAttributeNames"] = {"#m": "metric_name"}
            values[":m"] = metric_name

        result = []
        try:
            while True:
                response = self._events.query(**kwargs)
                for item in response.get("Items", []):
                    event = {field: item[field] for field in profile["fields"]}
                    event["metric_value"] = _from_decimal(event["metric_value"])
                    result.append(event)
                last_key = response.get("LastEvaluatedKey")
                if not last_key:
                    break
                kwargs["ExclusiveStartKey"] = last_key
        except Exception as exc:
            raise StorageError(f"get_events failed: {exc}") from exc
        return result

    def save_policy(self, tenant_id, metric_name, warning, critical):
        _profile(tenant_id)["check_policy"](
            tenant_id, metric_name, warning, critical)
        item = {"tenant_id": tenant_id, "metric_name": metric_name,
                "warning": _to_decimal(warning),
                "critical": _to_decimal(critical)}
        try:
            self._policies.put_item(Item=item)
        except Exception as exc:
            raise StorageError(f"save_policy failed: {exc}") from exc

    def get_policy(self, tenant_id, metric_name):
        profile = _profile(tenant_id)
        profile["check_tenant"](tenant_id)
        profile["check_metric"](metric_name)
        try:
            response = self._policies.get_item(
                Key={"tenant_id": tenant_id, "metric_name": metric_name})
        except Exception as exc:
            raise StorageError(f"get_policy failed: {exc}") from exc
        item = response.get("Item")
        if not item:
            return None
        return {"warning": _from_decimal(item["warning"]),
                "critical": _from_decimal(item["critical"])}
