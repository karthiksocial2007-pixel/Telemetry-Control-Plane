import streamlit as st
import boto3
from collections import defaultdict

from config.aws_config import load_aws_config
from config.banking_schema import RESOURCES
from database.dynamodb_client import DynamoStore
from database.alert_repository import AlertRepository
from database.institution_repository import InstitutionRepository


class DashboardTelemetryRepository:
    """Adapts Phase B metric events to the dashboard's existing format."""

    def __init__(self, store):
        self.store = store

    def get_telemetry_by_tenant(self, tenant_id):
        events = []

        for resource_id in RESOURCES.get(tenant_id, {}):
            events.extend(self.store.get_events(tenant_id, resource_id))

        return self._to_dashboard_records(events)

    def get_telemetry_by_service(self, tenant_id, service_name):
        records = self.get_telemetry_by_tenant(tenant_id)

        wanted = str(service_name).strip().lower().replace("_", " ")
        return [
            record for record in records
            if record["service_name"].lower() == wanted
            or record["service_name"].lower().replace(" ", "_") == wanted.replace(" ", "_")
        ]

    @staticmethod
    def _to_dashboard_records(events):
        grouped = defaultdict(dict)

        metric_mapping = {
            "CPU": "cpu_usage",
            "MEMORY": "memory_usage",
            "RESPONSE_TIME": "response_time_ms",
            "TRANSACTION_LATENCY": "response_time_ms",
            "DB_LATENCY": "response_time_ms",
            "FAILED_REQUESTS": "failed_requests",
            "FAILED_TRANSACTIONS": "failed_requests",
            "REQUEST_ERRORS": "failed_requests",
            "AUTH_FAILURES": "failed_requests",
            "CONNECTION_FAILURES": "failed_requests",
            "REQUEST_VOLUME": "total_requests",
            "AVAILABILITY": "availability",
        }

        for event in events:
            key = (
                event["tenant_id"],
                event["resource_id"],
                event["timestamp"],
            )

            record = grouped[key]
            record["tenant_id"] = event["tenant_id"]
            record["resource_id"] = event["resource_id"]
            record["service_name"] = event["service_name"].replace("_", " ").title()
            record["timestamp"] = event["timestamp"]
            record.setdefault("_event_ids", []).append(event["event_id"])

            field = metric_mapping.get(event["metric_name"])
            if field:
                record[field] = float(event["metric_value"])

        results = []
        for record in grouped.values():
            record["event_id"] = ", ".join(record.pop("_event_ids"))
            results.append(record)

        results.sort(key=lambda item: item["timestamp"])
        return results


@st.cache_resource
def get_repositories():
    config = load_aws_config()

    required_tables = (
        "events_table",
        "policies_table",
        "alerts_table",
        "institutions_table",
    )

    missing = [name for name in required_tables if not config.get(name)]
    if missing:
        raise RuntimeError(
            "Missing DynamoDB table settings: " + ", ".join(missing)
        )

    dynamodb = boto3.resource(
        "dynamodb",
        region_name=config["region"],
    )

    store = DynamoStore(
        region=config["region"],
        events_table=config["events_table"],
        policies_table=config["policies_table"],
        resource=dynamodb,
    )

    telemetry_repo = DashboardTelemetryRepository(store)
    alert_repo = AlertRepository(
        table=dynamodb.Table(config["alerts_table"])
    )
    institution_repo = InstitutionRepository(
        table=dynamodb.Table(config["institutions_table"]),
        seed_defaults=False,
    )

    return telemetry_repo, alert_repo, institution_repo


def select_tenant(institution_repo):
    institutions = institution_repo.get_all_institutions()

    if not institutions:
        st.sidebar.warning("No banking institutions found in DynamoDB.")
        return None

    options = {
        item["tenant_id"]: item.get("institution_name", item["tenant_id"])
        for item in institutions
    }

    return st.sidebar.selectbox(
        "Institution",
        options=list(options.keys()),
        format_func=lambda tenant: f"{tenant} — {options[tenant]}",
    )


import pandas as pd


# Example simulation thresholds (per institution overrides can be stored in ThresholdPolicies)
DEFAULT_THRESHOLDS = {
    "cpu_usage": {"warning": 70, "critical": 90},
    "memory_usage": {"warning": 75, "critical": 90},
    "response_time_ms": {"warning": 1000, "critical": 2000},
    "error_rate": {"warning": 5, "critical": 15},
    "availability": {"warning": 99.5, "critical": 98.0},  # lower is worse
}


def apply_theme_styles():
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

        /* Clean Inter sans-serif font everywhere */
        html, body, [class*="css"], .stApp, button, input, select, textarea {
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
        }

        /* Four top statistics as separate cards */
        div[data-testid="stMetric"] {
            background-color: #1A1F2B;
            border: 1px solid #2D3748;
            border-radius: 12px;
            padding: 16px 20px;
            box-shadow: 0 2px 6px rgba(0, 0, 0, 0.25);
        }
        div[data-testid="stMetricLabel"] {
            font-size: 0.85rem;
            color: #94A3B8;
            font-weight: 500;
        }
        div[data-testid="stMetricValue"] {
            font-size: 1.75rem;
            font-weight: 700;
            color: #F8FAFC;
        }

        /* Read-only selectbox (no typing) */
        div[data-baseweb="select"] input {
            pointer-events: none;
            caret-color: transparent;
        }

        /* Service health badges */
        .status-badge {
            display: inline-block;
            padding: 4px 10px;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 600;
        }
        .healthy { background: #064E3B; color: #6EE7B7; }
        .warning { background: #78350F; color: #FCD34D; }
        .critical { background: #7F1D1D; color: #FCA5A5; }
        </style>
        """,
        unsafe_allow_html=True,
    )


def compute_error_rate(failed_requests, total_requests):
    """Safely compute Error Rate (%) avoiding division by zero."""
    if not total_requests or total_requests <= 0:
        return 0.0
    return round((failed_requests / total_requests) * 100, 2)


def evaluate_service_health(latest_event, thresholds=DEFAULT_THRESHOLDS):
    """Return ('HEALTHY' | 'WARNING' | 'CRITICAL', list of anomaly descriptions)."""
    if not latest_event:
        return "HEALTHY", []

    anomalies = []
    worst = "HEALTHY"

    def bump(level):
        nonlocal worst
        order = {"HEALTHY": 0, "WARNING": 1, "CRITICAL": 2}
        if order[level] > order[worst]:
            worst = level

    err_rate = compute_error_rate(
        latest_event.get("failed_requests", 0),
        latest_event.get("total_requests", 0),
    )
    checks = [
        ("CPU Usage", latest_event.get("cpu_usage"), thresholds["cpu_usage"], True, "%"),
        ("Memory Usage", latest_event.get("memory_usage"), thresholds["memory_usage"], True, "%"),
        ("Response Time", latest_event.get("response_time_ms"), thresholds["response_time_ms"], True, " ms"),
        ("Error Rate", err_rate, thresholds["error_rate"], True, "%"),
        ("Availability", latest_event.get("availability"), thresholds["availability"], False, "%"),
    ]

    for label, val, rule, higher_is_worse, unit in checks:
        if val is None:
            continue
        if higher_is_worse:
            if val >= rule["critical"]:
                bump("CRITICAL")
                anomalies.append(f"{label}: {val}{unit}")
            elif val >= rule["warning"]:
                bump("WARNING")
                anomalies.append(f"{label}: {val}{unit}")
        else:
            if val < rule["critical"]:
                bump("CRITICAL")
                anomalies.append(f"{label}: {val}{unit}")
            elif val < rule["warning"]:
                bump("WARNING")
                anomalies.append(f"{label}: {val}{unit}")

    return worst, anomalies


def format_telemetry_table(events):
    """Return a DataFrame with readable timestamps and friendly column names."""
    df = pd.DataFrame(events)
    if df.empty:
        return df

    # Compute Error Rate (%) safely
    if "failed_requests" in df.columns and "total_requests" in df.columns:
        df["error_rate"] = df.apply(
            lambda r: round((r["failed_requests"] / r["total_requests"]) * 100, 2)
            if r.get("total_requests", 0) and r["total_requests"] > 0
            else 0.0,
            axis=1,
        )

    # Readable timestamp format: e.g. Dec 22, 2026 · 09:30:00 AM
    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], format="mixed", utc=True).dt.strftime(
            "%b %d, %Y · %I:%M:%S %p"
        )

    rename_map = {
        "event_id": "Event ID",
        "tenant_id": "Bank",
        "service_name": "Service",
        "cpu_usage": "CPU Usage (%)",
        "memory_usage": "Memory Usage (%)",
        "response_time_ms": "Response Time (ms)",
        "failed_requests": "Failed Requests",
        "total_requests": "Total Requests",
        "error_rate": "Error Rate (%)",
        "availability": "Availability (%)",
        "timestamp": "Timestamp (UTC)",
    }
    return df.rename(columns=rename_map)


def calculate_mttd_mttr(incidents):
    """Compute Mean Time to Detect and Mean Time to Resolve (in seconds)."""
    detect_times = []
    resolve_times = []

    for inc in incidents:
        fault_at = inc.get("fault_started_at")
        detected_at = inc.get("detected_at")
        resolved_at = inc.get("resolved_at")

        if fault_at and detected_at:
            dt = (pd.to_datetime(detected_at, utc=True) - pd.to_datetime(fault_at, utc=True)).total_seconds()
            if dt >= 0:
                detect_times.append(dt)

        if detected_at and resolved_at:
            rt = (pd.to_datetime(resolved_at, utc=True) - pd.to_datetime(detected_at, utc=True)).total_seconds()
            if rt >= 0:
                resolve_times.append(rt)

    mttd = round(sum(detect_times) / len(detect_times), 1) if detect_times else None
    mttr = round(sum(resolve_times) / len(resolve_times), 1) if resolve_times else None
    return mttd, mttr
