"""Module 4 — Interactive Transaction Simulator (SIMULATION ONLY)."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.components.metric_cards import (
    format_metric_value,
    render_empty_state,
    render_kpi_row,
    render_mode_banner,
)
from dashboard.services.transaction_simulator import (
    SCENARIO_PROFILES,
    TRANSACTION_TYPES,
    TransactionSimulator,
)
from dashboard.shared import (
    apply_theme_styles,
    get_demo_environment,
    resolve_dashboard_context,
    select_tenant,
)

apply_theme_styles()
service, telemetry_repo, alert_repo, institution_repo, live_error = resolve_dashboard_context()

selected_tenant = select_tenant(institution_repo, allow_all=False, label="Target Institution")
if selected_tenant is None:
    st.stop()

st.title("Transaction Simulator & Monitoring Bridge")
st.caption(
    "Generate controlled normal and abnormal banking transactions to demonstrate real-time threshold detection, "
    "incident creation, and alert generation"
)
render_mode_banner(service.mode, live_error=live_error)

st.warning(
    "**SIMULATION ONLY:** This module generates synthetic transactions strictly in memory. "
    "It never connects to real banking payment systems, never executes real financial transfers, "
    "and never writes simulated records to production AWS DynamoDB or AWS SNS."
)

st.subheader("Configure Simulation Scenario")
c1, c2, c3, c4 = st.columns(4)
with c1:
    tx_type = st.selectbox("Transaction Type", options=list(TRANSACTION_TYPES), key="sim_tx_type")
with c2:
    amount = st.number_input(
        "Transaction Amount ($)",
        min_value=1.0,
        max_value=1_000_000.0,
        value=1250.0,
        step=50.0,
        key="sim_amount",
    )
with c3:
    tx_count = st.slider("Number of Transactions", min_value=5, max_value=100, value=25, step=5, key="sim_count")
with c4:
    scenario = st.selectbox(
        "Scenario Profile",
        options=list(SCENARIO_PROFILES.keys()),
        format_func=lambda k: SCENARIO_PROFILES[k]["label"],
        key="sim_scenario",
    )

st.caption(f"Selected scenario: {SCENARIO_PROFILES[scenario]['description']}")

opt_l, opt_r = st.columns([2, 1])
with opt_l:
    if service.is_demo:
        feed_pipeline = st.checkbox(
            "Feed generated telemetry into Phase B monitoring pipeline (creates real local incidents & alerts)",
            value=True,
            key="sim_feed_pipeline",
        )
    else:
        feed_pipeline = st.checkbox(
            "Feed into isolated local sandbox pipeline (Live AWS tables remain untouched)",
            value=True,
            key="sim_feed_pipeline_live",
        )
with opt_r:
    sns_behavior = st.selectbox(
        "Local Notification Behavior (Demo SNS)",
        options=["succeed", "fail", "suppress"],
        format_func=lambda b: {
            "succeed": "Deliver Successfully (Local)",
            "fail": "Simulate Delivery Failure (Triggers Retry Queue)",
            "suppress": "Simulate Suppressed Notification",
        }[b],
        key="sim_sns_behavior",
    )

btn_l, btn_r, _ = st.columns([1.2, 1.2, 3.6])
run_clicked = btn_l.button("Run Simulation", type="primary", key="sim_run_btn", use_container_width=True)
clear_clicked = btn_r.button("Clear Simulated Batch", key="sim_clear_btn", use_container_width=True)

if clear_clicked:
    st.session_state.pop("sim_last_result", None)
    st.info("Cleared the displayed simulation batch.")

simulator = TransactionSimulator()

if run_clicked:
    demo_env = service.demo_env if service.is_demo else get_demo_environment()
    if feed_pipeline:
        prev_behavior = demo_env.notifier.behavior
        try:
            demo_env.notifier.behavior = sns_behavior
            result = simulator.simulate_and_monitor(
                tenant_id=selected_tenant,
                store=demo_env.store,
                alert_repository=demo_env.alert_repo,
                notifier=demo_env.notifier,
                transaction_type=tx_type,
                amount=float(amount),
                count=int(tx_count),
                scenario=scenario,
            )
        finally:
            demo_env.notifier.behavior = prev_behavior
        demo_env.transactions.extend(result["transactions"])
    else:
        result = simulator.simulate_batch(
            tenant_id=selected_tenant,
            transaction_type=tx_type,
            amount=float(amount),
            count=int(tx_count),
            scenario=scenario,
        )
        result["telemetry_events"] = []
        result["monitoring_counts"] = None

    st.session_state["sim_last_result"] = result

last_result = st.session_state.get("sim_last_result")
if last_result:
    summary = last_result["summary"]
    st.divider()
    st.subheader("Simulation Summary Statistics (SIMULATED)")
    render_kpi_row(
        [
            ("Total Generated", format_metric_value(summary["total_generated"], decimals=0)),
            ("Successful", format_metric_value(summary["successful"], decimals=0)),
            ("Failed", format_metric_value(summary["failed"], decimals=0)),
            ("Average Latency", format_metric_value(summary["avg_latency_ms"], suffix=" ms")),
            ("Failure Percentage", format_metric_value(summary["failure_rate_pct"], suffix="%")),
        ]
    )

    counts = last_result.get("monitoring_counts")
    if counts is not None:
        st.success(
            f"**Phase B Monitoring Pipeline Executed (`process_banking_events`):** "
            f"{counts['saved']} telemetry event(s) stored · "
            f"{counts['incidents_created']} incident(s) created · "
            f"{counts['recurring_updates']} recurring update(s) · "
            f"{counts['escalations']} escalation(s) · "
            f"{counts['notifications_sent']} local alert(s) delivered · "
            f"{counts['notifications_failed']} failed · "
            f"{counts['notifications_suppressed']} suppressed."
        )
        if not service.is_demo:
            st.caption(
                "Live AWS Isolation: These simulated events were evaluated inside the local sandbox store "
                "and never written to Live AWS DynamoDB or AWS SNS. Switch to Mode B to inspect them in Incident Management & Alert Center."
            )

    tx_df = pd.DataFrame(last_result["transactions"])
    ch1, ch2 = st.columns(2)
    with ch1:
        fig_lat = go.Figure()
        for st_lbl, st_color in (("SUCCESS", "#10B981"), ("FAILED", "#EF4444")):
            sub = tx_df[tx_df["status"] == st_lbl]
            if not sub.empty:
                fig_lat.add_trace(
                    go.Scatter(
                        x=sub["timestamp"],
                        y=sub["latency_ms"],
                        mode="markers",
                        name=st_lbl,
                        marker=dict(color=st_color, size=8),
                        text=sub["transaction_id"],
                    )
                )
        fig_lat.update_layout(
            title="Simulated Transaction Latency (ms)",
            height=300,
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(15,23,42,0.55)",
            font=dict(color="#CBD5E1"),
            yaxis_title="Latency (ms)",
        )
        st.plotly_chart(fig_lat, use_container_width=True)
    with ch2:
        outcome_counts = tx_df["status"].value_counts()
        colors_map = {"SUCCESS": "#10B981", "FAILED": "#EF4444"}
        fig_bar = go.Figure(
            data=[
                go.Bar(
                    x=list(outcome_counts.index),
                    y=list(outcome_counts.values),
                    marker_color=[colors_map.get(s, "#38BDF8") for s in outcome_counts.index],
                    text=list(outcome_counts.values),
                    textposition="auto",
                )
            ]
        )
        fig_bar.update_layout(
            title="Simulated Outcome Distribution",
            height=300,
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(15,23,42,0.55)",
            font=dict(color="#CBD5E1"),
            yaxis_title="Count",
        )
        st.plotly_chart(fig_bar, use_container_width=True)

    st.subheader("Generated Simulated Transactions")
    show_df = tx_df[
        [
            "transaction_id",
            "tenant_id",
            "transaction_type",
            "amount",
            "status",
            "timestamp",
            "latency_ms",
            "failure_reason",
            "data_source",
        ]
    ].rename(
        columns={
            "transaction_id": "Transaction ID",
            "tenant_id": "Institution",
            "transaction_type": "Transaction Type",
            "amount": "Amount ($)",
            "status": "Status",
            "timestamp": "Timestamp (UTC)",
            "latency_ms": "Simulated Latency (ms)",
            "failure_reason": "Failure Reason",
            "data_source": "Source",
        }
    )
    st.dataframe(show_df, use_container_width=True, hide_index=True)
else:
    render_empty_state(
        "Ready to Simulate",
        "Configure an institution, transaction type, amount, count, and scenario above, then click 'Run Simulation' "
        "to generate synthetic transactions and observe real-time monitoring behavior.",
    )
