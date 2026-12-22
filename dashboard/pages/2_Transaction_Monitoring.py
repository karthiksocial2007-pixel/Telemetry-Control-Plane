import pandas as pd
import streamlit as st
from dashboard.shared import get_repositories, select_tenant

telemetry_repo, _, institution_repo = get_repositories()
tenant_id = select_tenant(institution_repo)

st.title(f"Transaction Monitoring — {tenant_id}")
events = telemetry_repo.get_telemetry_by_tenant(tenant_id)
if events:
    df = pd.DataFrame(events)
    cols = [c for c in ("service_name", "total_requests", "failed_requests", "response_time_ms", "timestamp") if c in df.columns]
    st.dataframe(df[cols], use_container_width=True)
    if "failed_requests" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], format="mixed", utc=True)
        st.line_chart(df.sort_values("timestamp").set_index("timestamp")[["failed_requests"]])
else:
    st.info("No transaction metrics available for this institution.")
