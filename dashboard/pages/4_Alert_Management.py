"""Module 6 — Incident Management: Lifecycle triage, details, acknowledge & resolve."""

import streamlit as st

from dashboard.components.alert_table import render_incident_table
from dashboard.components.metric_cards import (
    format_metric_value,
    render_empty_state,
    render_kpi_row,
    render_mode_banner,
    render_storage_error,
    status_badge_html,
)
from dashboard.shared import (
    apply_theme_styles,
    calculate_mttd_mttr,
    resolve_dashboard_context,
    select_tenant,
)
from database.alert_repository import IncidentConflict, IncidentNotFound

apply_theme_styles()
service, _, alert_repo, institution_repo, live_error = resolve_dashboard_context()

institutions = service.list_institutions()
allow_all = len(institutions) > 1
selected_tenant = select_tenant(institution_repo, allow_all=allow_all, label="Institution Filter")
if selected_tenant is None:
    st.stop()

st.title(
    f"Incident Management — {selected_tenant}"
    if selected_tenant != "All"
    else "Incident Management — All Banking Institutions"
)
st.caption("Repository-backed incident lifecycle with optimistic concurrency protection")
render_mode_banner(service.mode, live_error=live_error)


def _apply_status_change(inc_tenant_id, incident_id, new_status, button_key=None):
    """Execute conditional incident update; record stale conflict warning on race.

    Invoked via Streamlit's `on_click` callback BEFORE script rerun so that even
    when another operator resolves or updates an incident before the rerun
    (causing the stale action button to disappear), the stale click is detected,
    rejected by repository optimistic concurrency, and clearly reported to the user.
    """
    if button_key is not None:
        st.session_state["_handled_incident_action_key"] = button_key
    try:
        service.update_incident_status(inc_tenant_id, incident_id, new_status)
    except (IncidentConflict, IncidentNotFound):
        st.session_state["stale_incident"] = incident_id
        st.session_state["stale_incident_action"] = new_status
    except Exception:
        st.session_state["incident_action_error"] = (
            f"Unable to update incident {incident_id} in backend storage. "
            "Please refresh and try again."
        )


def change_status(inc_tenant_id, incident_id, new_status, button_key=None):
    """Fallback handler for environments/stubs that do not invoke button `on_click`."""
    _apply_status_change(inc_tenant_id, incident_id, new_status, button_key=button_key)
    st.rerun()


# Fallback stale-click check if a test harness sets session_state[btn_key]=True
# without triggering Streamlit's `on_click` callback registry.
_handled_key = st.session_state.get("_handled_incident_action_key")
for _btn_key, _action in list(st.session_state.get("_rendered_incident_actions", {}).items()):
    if _btn_key != _handled_key and st.session_state.get(_btn_key) is True:
        _apply_status_change(_action[0], _action[1], _action[2], button_key=_btn_key)
        _handled_key = _btn_key
        break

stale = st.session_state.pop("stale_incident", None)
stale_action = st.session_state.pop("stale_incident_action", None)
if stale:
    action_label = f" ({stale_action})" if stale_action else ""
    st.warning(
        f"Incident {stale} had already changed by another user or operation, so your "
        f"action{action_label} was not applied. The view below has been refreshed with its current state."
    )

action_err = st.session_state.pop("incident_action_error", None)
if action_err:
    st.error(action_err)

f1, f2, f3 = st.columns([1, 1, 1.6])
sev_filter = f1.selectbox("Severity Filter", ["All", "CRITICAL", "WARNING"], key="inc_sev_filter")
status_filter = f2.selectbox("Status Filter", ["All", "OPEN", "ACKNOWLEDGED", "RESOLVED"], key="inc_status_filter")
search_query = f3.text_input("Search by Incident ID / Description", value="", key="inc_search")

all_incidents = service.get_incidents(tenant_filter=selected_tenant)
read_failed = service.had_storage_error
if read_failed:
    render_storage_error(service.last_storage_errors, context="Incident Management")

filtered = service.filter_incidents(
    all_incidents,
    severity_filter=sev_filter,
    status_filter=status_filter,
    search_query=search_query,
)

if read_failed:
    render_kpi_row(
        [
            ("Total Incidents", "Unavailable"),
            ("Open", "Unavailable"),
            ("Acknowledged", "Unavailable"),
            ("Critical", "Unavailable"),
            ("MTTD / MTTR", "Unavailable"),
        ]
    )
else:
    mttd, mttr = calculate_mttd_mttr(all_incidents)
    open_count = sum(1 for i in all_incidents if i.get("status") == "OPEN")
    ack_count = sum(1 for i in all_incidents if i.get("status") == "ACKNOWLEDGED")
    crit_count = sum(1 for i in all_incidents if i.get("severity") == "CRITICAL")

    render_kpi_row(
        [
            ("Total Incidents", format_metric_value(len(all_incidents), decimals=0)),
            ("Open", format_metric_value(open_count, decimals=0)),
            ("Acknowledged", format_metric_value(ack_count, decimals=0)),
            ("Critical", format_metric_value(crit_count, decimals=0)),
            ("MTTD / MTTR", f"{mttd}s / {mttr}s" if (mttd is not None or mttr is not None) else "N/A"),
        ]
    )

st.divider()

st.subheader("Incident Register")
if read_failed:
    render_storage_error(service.last_storage_errors, context="Incident Register")
else:
    render_incident_table(filtered)

st.divider()

st.subheader("Interactive Triage & Details")
rendered_actions = {}
if read_failed:
    render_storage_error(service.last_storage_errors, context="Incident Triage")
elif not filtered:
    render_empty_state("No Matching Incidents", "No incidents match the selected severity, status, or search filters.")
else:
    for inc in filtered:
        inc_id = inc["incident_id"]
        inc_tenant = inc.get("tenant_id", selected_tenant)
        with st.container(border=True):
            left, right = st.columns([3.2, 1.2])
            with left:
                st.markdown(
                    f"**{inc_id}** · `{inc_tenant}` · **{inc.get('service_name', 'Unknown')}** "
                    f"{status_badge_html(inc.get('severity'))} {status_badge_html(inc.get('status'))}",
                    unsafe_allow_html=True,
                )
                st.write(inc.get("description", ""))
                meta_parts = []
                if inc.get("resource_id"):
                    meta_parts.append(f"Resource: `{inc['resource_id']}`")
                if inc.get("metric_name"):
                    meta_parts.append(f"Metric: `{inc['metric_name']}`")
                if inc.get("metric_value") is not None:
                    meta_parts.append(f"Observed: `{inc['metric_value']}` (Threshold: `{inc.get('threshold', 'N/A')}`)")
                if inc.get("detected_at") or inc.get("timestamp"):
                    meta_parts.append(f"First Detected: `{inc.get('detected_at') or inc.get('timestamp')}`")
                if inc.get("updated_at") or inc.get("last_seen_at"):
                    meta_parts.append(f"Last Updated: `{inc.get('updated_at') or inc.get('last_seen_at')}`")
                if meta_parts:
                    st.caption(" · ".join(meta_parts))

                with st.expander(f"Inspect Details — {inc_id}"):
                    d1, d2 = st.columns(2)
                    d1.write({
                        "incident_id": inc_id,
                        "tenant_id": inc_tenant,
                        "service_name": inc.get("service_name"),
                        "resource_id": inc.get("resource_id"),
                        "metric_name": inc.get("metric_name"),
                        "severity": inc.get("severity"),
                        "status": inc.get("status"),
                        "occurrence_count": inc.get("occurrence_count", 1),
                        "incident_generation": inc.get("incident_generation"),
                    })
                    d2.write({
                        "detected_at": inc.get("detected_at") or inc.get("timestamp"),
                        "acknowledged_at": inc.get("acknowledged_at"),
                        "resolved_at": inc.get("resolved_at"),
                        "last_seen_at": inc.get("last_seen_at"),
                        "notification_status": inc.get("notification_status", "Not recorded"),
                        "notification_attempt_count": inc.get("notification_attempt_count", 0),
                        "notification_error": inc.get("notification_error"),
                    })
            with right:
                if inc["status"] == "OPEN":
                    ack_key = f"ack_{inc_id}"
                    rendered_actions[ack_key] = (inc_tenant, inc_id, "ACKNOWLEDGED")
                    if st.button(
                        "Acknowledge",
                        key=ack_key,
                        use_container_width=True,
                        on_click=_apply_status_change,
                        args=(inc_tenant, inc_id, "ACKNOWLEDGED", ack_key),
                    ):
                        if st.session_state.get("_handled_incident_action_key") != ack_key:
                            change_status(inc_tenant, inc_id, "ACKNOWLEDGED", button_key=ack_key)

                    res_open_key = f"res_open_{inc_id}"
                    rendered_actions[res_open_key] = (inc_tenant, inc_id, "RESOLVED")
                    if st.button(
                        "Resolve",
                        key=res_open_key,
                        use_container_width=True,
                        on_click=_apply_status_change,
                        args=(inc_tenant, inc_id, "RESOLVED", res_open_key),
                    ):
                        if st.session_state.get("_handled_incident_action_key") != res_open_key:
                            change_status(inc_tenant, inc_id, "RESOLVED", button_key=res_open_key)
                elif inc["status"] == "ACKNOWLEDGED":
                    res_key = f"res_{inc_id}"
                    rendered_actions[res_key] = (inc_tenant, inc_id, "RESOLVED")
                    if st.button(
                        "Resolve",
                        key=res_key,
                        use_container_width=True,
                        on_click=_apply_status_change,
                        args=(inc_tenant, inc_id, "RESOLVED", res_key),
                    ):
                        if st.session_state.get("_handled_incident_action_key") != res_key:
                            change_status(inc_tenant, inc_id, "RESOLVED", button_key=res_key)
                else:
                    st.caption("Resolved (immutable)")

st.session_state["_rendered_incident_actions"] = rendered_actions
st.session_state.pop("_handled_incident_action_key", None)
