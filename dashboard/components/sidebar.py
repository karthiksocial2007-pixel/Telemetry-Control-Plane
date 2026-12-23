"""Reusable sidebar filter controls for Phase 2 banking telemetry dashboard."""

from dashboard.services.data_service import TIME_WINDOWS


def render_time_range_filter(default="All", key="time_window_filter"):
    import streamlit as st

    options = list(TIME_WINDOWS.keys())
    idx = options.index(default) if default in options else len(options) - 1
    return st.sidebar.selectbox("Time Range", options=options, index=idx, key=key)


def render_institution_filter(institutions, allow_all=True, key="inst_filter", label="Institution"):
    import streamlit as st

    if not institutions:
        return None
    mapping = {
        i["tenant_id"]: i.get("institution_name", i["tenant_id"])
        for i in sorted(institutions, key=lambda x: x.get("tenant_id", ""))
    }
    options = (["All"] if allow_all else []) + list(mapping.keys())
    return st.sidebar.selectbox(
        label,
        options=options,
        format_func=lambda t: "All Institutions" if t == "All" else f"{t} — {mapping[t]}",
        key=key,
    )


def render_service_filter(services, allow_all=True, key="svc_filter", label="Service"):
    import streamlit as st

    options = (["All"] if allow_all else []) + list(services)
    return st.sidebar.selectbox(label, options=options, key=key)
