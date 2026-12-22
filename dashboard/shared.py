import streamlit as st

from database.alert_repository import AlertRepository
from database.institution_repository import InstitutionRepository
from database.telemetry_repository import TelemetryRepository


@st.cache_resource
def get_repositories():
    telemetry_repo = TelemetryRepository()
    alert_repo = AlertRepository()
    institution_repo = InstitutionRepository()

    sample_events = [
        {
            "event_id": "EVT-1",
            "tenant_id": "BANK_A",
            "service_name": "Payment Gateway",
            "cpu_usage": 42,
            "memory_usage": 51,
            "response_time_ms": 220,
            "failed_requests": 2,
            "total_requests": 500,
            "availability": 99.9,
            "timestamp": "2026-12-22T09:00:00Z",
        },
        {
            "event_id": "EVT-2",
            "tenant_id": "BANK_A",
            "service_name": "Payment Gateway",
            "cpu_usage": 78,
            "memory_usage": 74,
            "response_time_ms": 1200,
            "failed_requests": 28,
            "total_requests": 500,
            "availability": 99.1,
            "timestamp": "2026-12-22T09:15:00Z",
        },
        {
            "event_id": "EVT-3",
            "tenant_id": "BANK_A",
            "service_name": "Payment Gateway",
            "cpu_usage": 95,
            "memory_usage": 92,
            "response_time_ms": 2500,
            "failed_requests": 150,
            "total_requests": 500,
            "availability": 95.0,
            "timestamp": "2026-12-22T09:30:00Z",
        },
        {
            "event_id": "EVT-4",
            "tenant_id": "BANK_B",
            "service_name": "Transaction Processor",
            "cpu_usage": 38,
            "memory_usage": 49,
            "response_time_ms": 310,
            "failed_requests": 3,
            "total_requests": 600,
            "availability": 99.8,
            "timestamp": "2026-12-22T09:30:00Z",
        },
    ]
    for ev in sample_events:
        telemetry_repo.save_telemetry(ev)

    alert_repo.save_incident(
        {
            "incident_id": "INC-001",
            "tenant_id": "BANK_A",
            "service_name": "Payment Gateway",
            "severity": "CRITICAL",
            "description": "Response time spiked to 2500 ms",
            "status": "OPEN",
        }
    )
    return telemetry_repo, alert_repo, institution_repo


def select_tenant(institution_repo):
    institutions = institution_repo.get_all_institutions()
    options = {i["tenant_id"]: i["institution_name"] for i in institutions}
    return st.sidebar.selectbox(
        "Institution",
        options=list(options.keys()),
        format_func=lambda tid: f"{tid} — {options[tid]}",
    )

def select_tenant(institution_repo):
    institutions = institution_repo.get_all_institutions()
    options = {i["tenant_id"]: i["institution_name"] for i in institutions}
    return st.sidebar.selectbox(
        "Institution",
        options=list(options.keys()),
        format_func=lambda tid: f"{tid} — {options[tid]}",
    )

import pandas as pd
import streamlit as st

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
        df["timestamp"] = pd.to_datetime(df["timestamp"]).dt.strftime(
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
            dt = (pd.to_datetime(detected_at) - pd.to_datetime(fault_at)).total_seconds()
            if dt >= 0:
                detect_times.append(dt)

        if detected_at and resolved_at:
            rt = (pd.to_datetime(resolved_at) - pd.to_datetime(detected_at)).total_seconds()
            if rt >= 0:
                resolve_times.append(rt)

    mttd = round(sum(detect_times) / len(detect_times), 1) if detect_times else None
    mttr = round(sum(resolve_times) / len(resolve_times), 1) if resolve_times else None
    return mttd, mttr
