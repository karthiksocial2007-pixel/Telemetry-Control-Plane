import pandas as pd
import streamlit as st
from dashboard.shared import get_repositories, select_tenant

telemetry_repo, _, institution_repo = get_repositories()
tenant_id = select_tenant(institution_repo)

st.title(f"Infrastructure Monitoring — {tenant_id}")
events = telemetry_repo.get_telemetry_by_tenant(tenant_id)
if events:
    df = pd.DataFrame(events)
    df["timestamp"] = pd.to_datetime(df["timestamp"], format="mixed", utc=True)
    df = df.sort_values("timestamp").set_index("timestamp")
    chart_cols = [c for c in ("cpu_usage", "memory_usage") if c in df.columns]
    if chart_cols:
        st.line_chart(df[chart_cols])
    if "response_time_ms" in df.columns:
        st.line_chart(df[["response_time_ms"]])
else:
    st.info("No infrastructure metrics available yet.")
