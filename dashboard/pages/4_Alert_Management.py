import pandas as pd
import streamlit as st
from dashboard.shared import (
    apply_theme_styles,
    calculate_mttd_mttr,
    get_repositories,
    select_tenant,
)

apply_theme_styles()
_, alert_repo, institution_repo = get_repositories()
tenant_id = select_tenant(institution_repo)

st.title(f"Alert Management — {tenant_id}")

incidents = alert_repo.get_incidents_by_tenant(tenant_id)
mttd, mttr = calculate_mttd_mttr(incidents)

c1, c2, c3 = st.columns(3)
c1.metric("Total Incidents", len(incidents))
c2.metric("MTTD (seconds)", f"{mttd}s" if mttd is not None else "N/A")
c3.metric("MTTR (seconds)", f"{mttr}s" if mttr is not None else "N/A")

# Filters
f1, f2 = st.columns(2)
sev_filter = f1.selectbox("Severity Filter", ["All", "CRITICAL", "WARNING"])
status_filter = f2.selectbox("Status Filter", ["All", "OPEN", "ACKNOWLEDGED", "RESOLVED"])

filtered = incidents
if sev_filter != "All":
    filtered = [i for i in filtered if i.get("severity") == sev_filter]
if status_filter != "All":
    filtered = [i for i in filtered if i.get("status") == status_filter]

st.subheader("Correlated Incidents")
if not filtered:
    st.info("No incidents match the selected filters.")
else:
    for inc in filtered:
        with st.container(border=True):
            left, right = st.columns([3, 1])
            with left:
                st.markdown(f"**{inc['incident_id']} · {inc['service_name']}** — `{inc['severity']}` · `{inc['status']}`")
                st.write(inc.get("description", ""))
                anomalies = inc.get("correlated_anomalies", [])
                if anomalies:
                    st.caption(f"{len(anomalies)} correlated anomalies · 1 incident: " + " | ".join(anomalies))
                if inc.get("possible_cause"):
                    st.caption(f"Possible cause: {inc['possible_cause']}")
            with right:
                if inc["status"] == "OPEN":
                    if st.button("Acknowledge", key=f"ack_{inc['incident_id']}"):
                        alert_repo.update_incident_status(inc["incident_id"], "ACKNOWLEDGED", tenant_id=tenant_id)
                        st.rerun()
                if inc["status"] == "ACKNOWLEDGED":
                    if st.button("Resolve", key=f"res_{inc['incident_id']}"):
                        alert_repo.update_incident_status(inc["incident_id"], "RESOLVED", tenant_id=tenant_id)
                        st.rerun()

# Notification History (from SNS status field on each incident)
st.subheader("Notification History (AWS SNS)")
if incidents:
    notif_rows = [
        {
            "Incident": i["incident_id"],
            "Severity": i["severity"],
            "Notification": i.get("notification_status", "Not recorded"),
        }
        for i in incidents
    ]
    st.dataframe(pd.DataFrame(notif_rows), use_container_width=True)
