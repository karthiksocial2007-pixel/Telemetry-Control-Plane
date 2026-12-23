"""Shared utilities, theme styles, Phase B telemetry adapter, and Mode A/B resolver."""

from collections import defaultdict
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from config.aws_config import load_aws_config
from config.banking_schema import (
    RESOURCES,
    SERVICES,
    TIMESTAMP_FORMAT,
    classify_value,
)
from database.alert_repository import AlertRepository
from database.dynamodb_client import DynamoStore
from database.institution_repository import InstitutionRepository


def _display_name(service_name):
    info = SERVICES.get(service_name, {})
    return info.get("display_name") or service_name.replace("_", " ").title()


class DashboardTelemetryRepository:
    """Adapts Phase B metric events to the dashboard's existing format."""

    def __init__(self, store):
        self.store = store

    def _events(self, tenant_id, start=None, end=None):
        events = []

        for resource_id in RESOURCES.get(tenant_id, {}):
            events.extend(
                self.store.get_events(tenant_id, resource_id, start, end))

        return events

    def get_telemetry_by_tenant(self, tenant_id):
        return self._to_dashboard_records(self._events(tenant_id))

    def get_telemetry_by_time_range(self, tenant_id, start_time, end_time):
        def stored_format(value):
            if not value:
                return None
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.astimezone(timezone.utc).strftime(TIMESTAMP_FORMAT)

        return self._to_dashboard_records(self._events(
            tenant_id, stored_format(start_time), stored_format(end_time)))

    def get_service_health(self, tenant_id, service_name):
        """Health from the latest reading of every metric of one service."""
        latest = {}

        for event in self._events(tenant_id):
            if _display_name(event["service_name"]).lower() != service_name.lower():
                continue
            key = (event["resource_id"], event["metric_name"])
            if key not in latest or event["timestamp"] >= latest[key]["timestamp"]:
                latest[key] = event

        worst, anomalies = "HEALTHY", []
        for (_, metric), event in sorted(latest.items()):
            severity = classify_value(metric, event["metric_value"])
            if severity == "NORMAL":
                continue
            anomalies.append(f"{metric}: {event['metric_value']}")
            if severity == "CRITICAL" or worst == "HEALTHY":
                worst = severity

        return worst, anomalies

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
            "NETWORK": "network_usage",
            "RESPONSE_TIME": "response_time_ms",
            "TRANSACTION_LATENCY": "response_time_ms",
            "DB_LATENCY": "response_time_ms",
            "FAILED_REQUESTS": "failed_requests",
            "FAILED_TRANSACTIONS": "failed_requests",
            "REQUEST_ERRORS": "failed_requests",
            "AUTH_FAILURES": "failed_requests",
            "CONNECTION_FAILURES": "failed_requests",
            "REQUEST_VOLUME": "total_requests",
            "THROUGHPUT": "throughput",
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
            record["service_name"] = _display_name(event["service_name"])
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
    """Connect to configured AWS DynamoDB repositories (lazy boto3 import)."""
    import boto3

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


def get_demo_environment():
    """Return or initialize the session-scoped local demonstration environment."""
    from dashboard.services.demo_store import DemoEnvironment

    if hasattr(st, "session_state"):
        if "phase2_demo_env" not in st.session_state:
            st.session_state["phase2_demo_env"] = DemoEnvironment(seed=42)
        return st.session_state["phase2_demo_env"]
    return DemoEnvironment(seed=42)


def reset_demo_environment():
    """Rebuild a clean seeded demonstration environment in session state."""
    from dashboard.services.demo_store import DemoEnvironment

    if hasattr(st, "session_state"):
        st.session_state["phase2_demo_env"] = DemoEnvironment(seed=42)
        st.session_state.pop("sim_last_result", None)


def resolve_dashboard_context():
    """Resolve Mode A (Live AWS Data) vs Mode B (Demonstration / Simulation Data)."""
    from dashboard.services.data_service import BankingDataService

    if not hasattr(st, "session_state"):
        telemetry_repo, alert_repo, institution_repo = get_repositories()
        service = BankingDataService(
            telemetry_repo, alert_repo, institution_repo, mode="LIVE", demo_env=None
        )
        return service, telemetry_repo, alert_repo, institution_repo, None

    live_repos = None
    live_error = None
    try:
        live_repos = get_repositories()
    except Exception:
        live_error = "Backend AWS storage is currently unavailable."

    default_mode = "LIVE" if live_repos is not None else "DEMO"
    if "phase2_data_mode" not in st.session_state:
        st.session_state["phase2_data_mode"] = default_mode

    mode_options = ["LIVE", "DEMO"]
    mode_labels = {
        "LIVE": "Mode A — Live AWS Data",
        "DEMO": "Mode B — Demonstration / Simulation Data",
    }

    with st.sidebar:
        st.markdown("### Control Plane Mode")
        current_idx = mode_options.index(st.session_state["phase2_data_mode"])
        chosen_mode = st.radio(
            "Data Source Mode",
            options=mode_options,
            index=current_idx,
            format_func=lambda m: mode_labels[m],
            key="phase2_mode_radio",
            label_visibility="collapsed",
        )
        st.session_state["phase2_data_mode"] = chosen_mode

        ctrl_l, ctrl_r = st.columns(2)
        if ctrl_l.button("Refresh", key="phase2_refresh_btn", use_container_width=True):
            if hasattr(st, "cache_resource") and hasattr(st.cache_resource, "clear"):
                try:
                    st.cache_resource.clear()
                except Exception:
                    pass
            st.session_state["phase2_last_refresh"] = datetime.now(timezone.utc).strftime(
                "%Y-%m-%d %H:%M:%S UTC"
            )
            if hasattr(st, "rerun"):
                st.rerun()

        if chosen_mode == "DEMO":
            if ctrl_r.button("Reset Demo", key="phase2_reset_demo_btn", use_container_width=True):
                reset_demo_environment()
                if hasattr(st, "rerun"):
                    st.rerun()
        else:
            if live_error:
                st.caption("AWS status: Unavailable")
            else:
                st.caption("AWS status: Configured")

        st.divider()

    if chosen_mode == "DEMO":
        demo_env = get_demo_environment()
        service = BankingDataService(
            demo_env.telemetry_repo,
            demo_env.alert_repo,
            demo_env.institution_repo,
            mode="DEMO",
            demo_env=demo_env,
        )
        return (
            service,
            demo_env.telemetry_repo,
            demo_env.alert_repo,
            demo_env.institution_repo,
            live_error,
        )

    if live_repos is None:
        empty_inst = InstitutionRepository(table=None, seed_defaults=False)
        empty_alert = AlertRepository(table=None)
        from dashboard.services.demo_store import InMemoryBankingStore

        empty_tel = DashboardTelemetryRepository(InMemoryBankingStore())
        service = BankingDataService(
            empty_tel, empty_alert, empty_inst, mode="LIVE", demo_env=None
        )
        return service, empty_tel, empty_alert, empty_inst, live_error

    telemetry_repo, alert_repo, institution_repo = live_repos
    service = BankingDataService(
        telemetry_repo, alert_repo, institution_repo, mode="LIVE", demo_env=None
    )
    return service, telemetry_repo, alert_repo, institution_repo, None


def select_tenant(institution_repo, allow_all=False, label="Institution"):
    """Select an institution from the repository; warn and return None if empty."""
    try:
        institutions = institution_repo.get_all_institutions()
    except Exception:
        if hasattr(st.sidebar, "error"):
            st.sidebar.error("Unable to read banking institutions from backend storage.")
        else:
            st.sidebar.warning("Unable to read banking institutions from backend storage.")
        return None

    if not institutions:
        st.sidebar.warning("No banking institutions found in DynamoDB.")
        return None

    options = {
        item["tenant_id"]: item.get("institution_name", item["tenant_id"])
        for item in sorted(institutions, key=lambda x: x.get("tenant_id", ""))
    }

    keys = (["All"] if allow_all else []) + list(options.keys())
    return st.sidebar.selectbox(
        label,
        options=keys,
        format_func=lambda tenant: (
            "All Institutions" if tenant == "All" else f"{tenant} — {options[tenant]}"
        ),
    )


DEFAULT_THRESHOLDS = {
    "cpu_usage": {"warning": 70, "critical": 90},
    "memory_usage": {"warning": 75, "critical": 90},
    "response_time_ms": {"warning": 1000, "critical": 2000},
    "error_rate": {"warning": 5, "critical": 15},
    "availability": {"warning": 99.5, "critical": 98.0},
}


def apply_theme_styles():
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

        html, body, [class*="css"], .stApp, button, input, select, textarea {
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
        }

        div[data-testid="stMetric"] {
            background: linear-gradient(180deg, #111827 0%, #0F172A 100%);
            border: 1px solid #1E293B;
            border-radius: 10px;
            padding: 14px 18px;
            box-shadow: 0 2px 8px rgba(0, 0, 0, 0.28);
        }
        div[data-testid="stMetricLabel"] {
            font-size: 0.80rem;
            color: #94A3B8;
            font-weight: 500;
            letter-spacing: 0.01em;
        }
        div[data-testid="stMetricValue"] {
            font-size: 1.65rem;
            font-weight: 700;
            color: #F8FAFC;
        }

        div[data-baseweb="select"] input {
            pointer-events: none;
            caret-color: transparent;
        }

        .status-badge {
            display: inline-block;
            padding: 3px 10px;
            border-radius: 999px;
            font-size: 0.74rem;
            font-weight: 600;
            letter-spacing: 0.03em;
        }
        .healthy { background: #064E3B; color: #6EE7B7; border: 1px solid #047857; }
        .warning { background: #78350F; color: #FCD34D; border: 1px solid #B45309; }
        .critical { background: #7F1D1D; color: #FCA5A5; border: 1px solid #B91C1C; }
        .no_data { background: #1E293B; color: #94A3B8; border: 1px solid #334155; }
        .unavailable { background: #4C1D95; color: #DDD6FE; border: 1px solid #7C3AED; }

        .mode-banner {
            padding: 10px 16px;
            border-radius: 8px;
            font-size: 0.86rem;
            margin-bottom: 14px;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }
        .mode-live {
            background: rgba(16, 185, 129, 0.12);
            border: 1px solid rgba(16, 185, 129, 0.35);
            color: #A7F3D0;
        }
        .mode-demo {
            background: rgba(59, 130, 246, 0.14);
            border: 1px solid rgba(59, 130, 246, 0.40);
            color: #BFDBFE;
        }
        .section-card {
            background: #111827;
            border: 1px solid #1E293B;
            border-radius: 10px;
            padding: 14px 16px;
            margin-bottom: 10px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def compute_error_rate(failed_requests, total_requests):
    if not total_requests or total_requests <= 0:
        return 0.0
    return round((failed_requests / total_requests) * 100, 2)


def evaluate_service_health(latest_event, thresholds=DEFAULT_THRESHOLDS):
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
    df = pd.DataFrame(events)
    if df.empty:
        return df

    if "failed_requests" in df.columns and "total_requests" in df.columns:
        df["error_rate"] = df.apply(
            lambda r: round((r["failed_requests"] / r["total_requests"]) * 100, 2)
            if r.get("total_requests", 0) and r["total_requests"] > 0
            else 0.0,
            axis=1,
        )

    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], format="mixed", utc=True).dt.strftime(
            "%b %d, %Y · %I:%M:%S %p"
        )

    rename_map = {
        "event_id": "Event ID",
        "tenant_id": "Bank",
        "resource_id": "Resource",
        "service_name": "Service",
        "cpu_usage": "CPU Usage (%)",
        "memory_usage": "Memory Usage (%)",
        "network_usage": "Network (%)",
        "response_time_ms": "Response Time (ms)",
        "failed_requests": "Failed Requests",
        "total_requests": "Total Requests",
        "throughput": "Throughput (TPS)",
        "error_rate": "Error Rate (%)",
        "availability": "Availability (%)",
        "timestamp": "Timestamp (UTC)",
        "data_source": "Data Source",
    }
    return df.rename(columns=rename_map)


def calculate_mttd_mttr(incidents):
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
