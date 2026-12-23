"""Reusable KPI cards, health badges, mode banners, error & empty-state notices."""

STATUS_LABELS = {
    "HEALTHY": ("HEALTHY", "healthy"),
    "WARNING": ("WARNING", "warning"),
    "CRITICAL": ("CRITICAL", "critical"),
    "NO_DATA": ("NO TELEMETRY", "no_data"),
    "UNAVAILABLE": ("UNAVAILABLE", "unavailable"),
    "SENT": ("SENT", "healthy"),
    "FAILED": ("FAILED", "critical"),
    "GAVE_UP": ("GAVE UP", "critical"),
    "PENDING": ("PENDING", "warning"),
    "SENDING": ("SENDING", "warning"),
    "SUPPRESSED": ("SUPPRESSED", "no_data"),
    "OPEN": ("OPEN", "critical"),
    "ACKNOWLEDGED": ("ACKNOWLEDGED", "warning"),
    "RESOLVED": ("RESOLVED", "healthy"),
}


def status_badge_html(status):
    norm = str(status or "NO_DATA").upper()
    label, css = STATUS_LABELS.get(norm, (norm, "no_data"))
    return f"<span class='status-badge {css}'>{label}</span>"


def format_metric_value(value, suffix="", decimals=1, empty="N/A"):
    if value is None:
        return empty
    if isinstance(value, int) and decimals == 0:
        return f"{value:,}{suffix}"
    try:
        num = float(value)
        if decimals == 0:
            return f"{int(round(num)):,}{suffix}"
        return f"{num:,.{decimals}f}{suffix}"
    except (TypeError, ValueError):
        return empty


def render_kpi_row(items):
    import streamlit as st

    if not items:
        return
    cols = st.columns(len(items))
    for col, item in zip(cols, items):
        label = item[0]
        value = item[1]
        delta = item[2] if len(item) > 2 else None
        if delta is not None:
            col.metric(label, value, delta=delta)
        else:
            col.metric(label, value)


def render_mode_banner(mode, live_error=None):
    import streamlit as st

    if mode == "DEMO":
        note = "Backend storage unavailable locally — viewing safe simulation." if live_error else "Interactive demonstration mode active."
        st.markdown(
            f"<div class='mode-banner mode-demo'>"
            f"<div><strong>MODE B · DEMONSTRATION / SIMULATION DATA</strong> — "
            f"All metrics, transactions, and notifications shown are simulated locally. {note}</div>"
            f"<div><span class='status-badge no_data'>LOCAL ONLY · NO AWS CALLS</span></div>"
            f"</div>",
            unsafe_allow_html=True,
        )
    else:
        if live_error:
            st.error(
                "Mode A (Live AWS Data) could not connect to backend AWS storage. "
                "Verify storage connectivity and configuration, or switch to Mode B "
                "(Demonstration / Simulation Data) in the sidebar for local evaluation."
            )
        else:
            st.markdown(
                "<div class='mode-banner mode-live'>"
                "<div><strong>MODE A · LIVE AWS DATA</strong> — "
                "Displaying records queried directly from configured AWS DynamoDB repositories. "
                "No simulated metrics are mixed into live views.</div>"
                "<div><span class='status-badge healthy'>LIVE REPOSITORIES</span></div>"
                "</div>",
                unsafe_allow_html=True,
            )


def render_storage_error(errors, context="backend storage"):
    """Display an explicit, sanitized storage-unavailable alert without leaking internals."""
    import streamlit as st

    if not errors:
        return
    if isinstance(errors, str):
        details = errors
    else:
        details = " ".join(dict.fromkeys(str(e) for e in errors if e))
    st.error(
        f"**Data Unavailable ({context})** — {details} "
        "This is a storage read failure, not an empty or healthy state."
    )


def render_empty_state(title, message):
    import streamlit as st

    st.info(f"**{title}** — {message}")
