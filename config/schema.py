# config/schema.py  (created by Member 1; nobody else edits it)
TENANTS = ["COMPANY_A", "COMPANY_B", "COMPANY_C"]
RESOURCES = {
    "COMPANY_A": ["EC2_001", "EC2_002"],
    "COMPANY_B": ["EC2_003", "EC2_004"],
    "COMPANY_C": ["EC2_005", "EC2_006"],
}
METRICS = {
    "CPU":             {"unit": "percentage",   "min": 0, "max": 100},
    "MEMORY":          {"unit": "percentage",   "min": 0, "max": 100},
    "NETWORK":         {"unit": "percentage",   "min": 0, "max": 100},
    "RESPONSE_TIME":   {"unit": "milliseconds", "min": 0, "max": None},
    "FAILED_REQUESTS": {"unit": "count",        "min": 0, "max": None},
}
DEFAULT_THRESHOLDS = {
    "CPU":             {"warning": 70,   "critical": 90},
    "MEMORY":          {"warning": 75,   "critical": 90},
    "NETWORK":         {"warning": 75,   "critical": 90},
    "RESPONSE_TIME":   {"warning": 1000, "critical": 2000},
    "FAILED_REQUESTS": {"warning": 20,   "critical": 100},
}
EVENT_FIELDS = ["event_id", "tenant_id", "resource_id", "metric_name",
                "metric_value", "unit", "timestamp"]
TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"   # always UTC, fixed width


class StorageError(Exception):
    pass


def classify(value, warning, critical):
    if value > critical:
        return "CRITICAL"
    if value > warning:
        return "WARNING"
    return "NORMAL"