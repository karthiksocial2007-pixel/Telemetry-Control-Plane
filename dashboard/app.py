"""Telemetry-Control-Plane Phase 2 — Multi-Tenant Banking Monitoring Dashboard."""

import streamlit as st

st.set_page_config(
    page_title="Telemetry Control Plane · Banking Monitoring",
    page_icon=":material/account_balance:",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    div[data-baseweb="select"] input {
        pointer-events: none;
        caret-color: transparent;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

pages = [
    st.Page("overview.py", title="Executive Overview", icon=":material/dashboard:"),
    st.Page("pages/1_Institution_Monitoring.py", title="Banking Institutions", icon=":material/account_balance:"),
    st.Page("pages/3_Infrastructure_Monitoring.py", title="Microservice Monitoring", icon=":material/dns:"),
    st.Page("pages/2_Transaction_Monitoring.py", title="Transaction Simulator", icon=":material/swap_horiz:"),
    st.Page("pages/5_Historical_Reports.py", title="Telemetry Analytics", icon=":material/analytics:"),
    st.Page("pages/4_Alert_Management.py", title="Incident Management", icon=":material/report_problem:"),
    st.Page("pages/6_Alert_Center.py", title="Alert Center", icon=":material/notifications_active:"),
]

pg = st.navigation(pages)
pg.run()
