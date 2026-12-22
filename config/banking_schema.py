"""Banking contract for Phase B (owner: Member 1; nobody else edits it).

The JSON files in this folder are the single source of truth:
event_schema.json, alert_schema.json and banking_thresholds.json.
This module only loads them and offers a few read-only helpers.
Phase A's config/schema.py is unchanged and still drives the Phase A code.
"""
import json
import os

from config.schema import TIMESTAMP_FORMAT  # same timestamp format as Phase A

_DIR = os.path.dirname(os.path.abspath(__file__))


def _load(name):
    with open(os.path.join(_DIR, name), encoding="utf-8") as file:
        return json.load(file)


_EVENT = _load("event_schema.json")
_ALERT = _load("alert_schema.json")
_THRESHOLDS = _load("banking_thresholds.json")

INSTITUTIONS = {key: value["name"] for key, value in _EVENT["institutions"].items()}
TENANTS = list(INSTITUTIONS)
SERVICES = _EVENT["services"]
SERVICE_NAMES = list(SERVICES)
SERVICE_METRICS = {name: list(info["metrics"]) for name, info in SERVICES.items()}
METRIC_CATALOGUE = _EVENT["metrics"]
RESOURCES = _EVENT["resources"]  # {tenant_id: {resource_id: service_name}}
EVENT_FIELDS = list(_EVENT["event"]["fields"])
EVENT_EXAMPLE = _EVENT["event"]["example"]

ALERT_REQUIRED_FIELDS = list(_ALERT["incident"]["required"])
ALERT_OPTIONAL_FIELDS = list(_ALERT["incident"]["optional"])
ALERT_EXAMPLE = _ALERT["incident"]["example"]
SEVERITIES = list(_ALERT["severities"])
STATUSES = list(_ALERT["statuses"])

BANKING_THRESHOLDS = _THRESHOLDS["thresholds"]


def service_for_resource(tenant_id, resource_id):
    """Return the service of a resource, or None if the tenant does not own it."""
    return RESOURCES.get(tenant_id, {}).get(resource_id)


def metric_applies(service_name, metric_name):
    return metric_name in SERVICE_METRICS.get(service_name, [])


def get_thresholds(metric_name):
    """Return {"direction", "warning", "critical"} for a metric, or None."""
    return BANKING_THRESHOLDS.get(metric_name)


def classify_value(metric_name, value, thresholds=None):
    """Return "NORMAL", "WARNING" or "CRITICAL" for a banking metric.

    Handles metrics where a LOW value is bad (AVAILABILITY). A value equal to
    a threshold is not a breach. Metrics without a static threshold
    (REQUEST_VOLUME, THROUGHPUT) always return "NORMAL".
    """
    limits = thresholds if thresholds is not None else get_thresholds(metric_name)
    if not limits:
        raise ValueError("Unknown metric_name: " + str(metric_name))
    direction = limits.get("direction", "higher_is_worse")
    warning, critical = limits.get("warning"), limits.get("critical")
    if direction == "none" or warning is None or critical is None:
        return "NORMAL"
    if direction == "lower_is_worse":
        if value < critical:
            return "CRITICAL"
        return "WARNING" if value < warning else "NORMAL"
    if value > critical:
        return "CRITICAL"
    return "WARNING" if value > warning else "NORMAL"
