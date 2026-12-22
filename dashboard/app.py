import streamlit as st

st.set_page_config(
    page_title="Banking Infrastructure Monitoring",
    layout="wide",
)

# Disable typing inside all st.selectbox dropdowns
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
    st.Page("overview.py", title="Overview", icon=":material/home:"),
    st.Page("pages/1_Institution_Monitoring.py", title="Institution Monitoring", icon=":material/account_balance:"),
    st.Page("pages/2_Transaction_Monitoring.py", title="Transaction Monitoring", icon=":material/swap_horiz:"),
    st.Page("pages/3_Infrastructure_Monitoring.py", title="Infrastructure Monitoring", icon=":material/memory:"),
    st.Page("pages/4_Alert_Management.py", title="Alert Management", icon=":material/warning:"),
    st.Page("pages/5_Historical_Reports.py", title="Historical Reports", icon=":material/monitoring:"),
]

pg = st.navigation(pages)
pg.run()
