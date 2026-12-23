"""Reusable interactive Plotly visualizations for Phase 2 banking monitoring."""

import pandas as pd
import plotly.graph_objects as go


PALETTE = {
    "HEALTHY": "#10B981",
    "WARNING": "#F59E0B",
    "CRITICAL": "#EF4444",
    "NO_DATA": "#64748B",
    "UNAVAILABLE": "#A855F7",
    "PRIMARY": "#38BDF8",
    "SECONDARY": "#818CF8",
    "SUCCESS": "#10B981",
    "FAILED": "#EF4444",
    "GRID": "#1E293B",
    "TEXT": "#CBD5E1",
}

SERIES_COLORS = [
    "#38BDF8",
    "#818CF8",
    "#10B981",
    "#F59E0B",
    "#EC4899",
    "#14B8A6",
    "#A78BFA",
]


def _apply_fintech_layout(fig, title=None, height=320, yaxis_title=None, xaxis_title=None):
    fig.update_layout(
        title=dict(text=title, font=dict(size=14, color="#F8FAFC")) if title else None,
        height=height,
        margin=dict(l=12, r=12, t=38 if title else 16, b=16),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(15,23,42,0.55)",
        font=dict(color=PALETTE["TEXT"], family="Inter, sans-serif", size=12),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        hovermode="x unified",
        xaxis=dict(
            title=xaxis_title,
            gridcolor=PALETTE["GRID"],
            zerolinecolor=PALETTE["GRID"],
        ),
        yaxis=dict(
            title=yaxis_title,
            gridcolor=PALETTE["GRID"],
            zerolinecolor=PALETTE["GRID"],
        ),
    )
    return fig


def health_distribution_chart(institutions_rows, title="Banking Health Distribution"):
    counts = {"HEALTHY": 0, "WARNING": 0, "CRITICAL": 0, "UNAVAILABLE": 0, "NO_DATA": 0}
    for row in institutions_rows or []:
        st_key = row.get("health_status", "NO_DATA")
        counts[st_key] = counts.get(st_key, 0) + 1

    labels = [k.replace("_", " ").title() for k, v in counts.items() if v > 0]
    values = [v for v in counts.values() if v > 0]
    colors = [PALETTE.get(k, "#64748B") for k, v in counts.items() if v > 0]

    if not values:
        fig = go.Figure()
        return _apply_fintech_layout(fig, title=title, height=300)

    fig = go.Figure(
        data=[
            go.Pie(
                labels=labels,
                values=values,
                hole=0.58,
                marker=dict(colors=colors, line=dict(color="#0B1120", width=2)),
                textinfo="label+value",
            )
        ]
    )
    return _apply_fintech_layout(fig, title=title, height=300)


def transaction_volume_chart(tx_df, title="Transaction Volume Over Time"):
    fig = go.Figure()
    if tx_df is not None and not tx_df.empty:
        fig.add_trace(
            go.Scatter(
                x=tx_df["bucket"],
                y=tx_df["total_transactions"],
                mode="lines+markers",
                name="Total Transactions",
                line=dict(color=PALETTE["PRIMARY"], width=2.5),
                fill="tozeroy",
                fillcolor="rgba(56, 189, 248, 0.14)",
            )
        )
    return _apply_fintech_layout(fig, title=title, yaxis_title="Transactions", height=300)


def success_vs_failed_chart(tx_df, title="Successful vs. Failed Transactions"):
    fig = go.Figure()
    if tx_df is not None and not tx_df.empty:
        fig.add_trace(
            go.Bar(
                x=tx_df["bucket"],
                y=tx_df["successful_transactions"],
                name="Successful",
                marker_color=PALETTE["SUCCESS"],
            )
        )
        fig.add_trace(
            go.Bar(
                x=tx_df["bucket"],
                y=tx_df["failed_transactions"],
                name="Failed",
                marker_color=PALETTE["FAILED"],
            )
        )
        fig.update_layout(barmode="stack")
    return _apply_fintech_layout(fig, title=title, yaxis_title="Count", height=300)


def metric_trend_chart(
    df,
    x_col,
    y_col,
    title,
    yaxis_title="",
    color="#38BDF8",
    warning_line=None,
    critical_line=None,
    anomaly_col=None,
    height=300,
):
    fig = go.Figure()
    if df is not None and not df.empty and y_col in df.columns:
        valid = df.dropna(subset=[y_col])
        if not valid.empty:
            fig.add_trace(
                go.Scatter(
                    x=valid[x_col],
                    y=valid[y_col],
                    mode="lines+markers",
                    name=yaxis_title or y_col,
                    line=dict(color=color, width=2.2),
                    marker=dict(size=5),
                )
            )
            if anomaly_col and anomaly_col in valid.columns:
                abn = valid[valid[anomaly_col].isin(["WARNING", "CRITICAL"])]
                if not abn.empty:
                    fig.add_trace(
                        go.Scatter(
                            x=abn[x_col],
                            y=abn[y_col],
                            mode="markers",
                            name="Abnormality",
                            marker=dict(
                                size=10,
                                color=[PALETTE[s] for s in abn[anomaly_col]],
                                symbol="diamond",
                                line=dict(color="#F8FAFC", width=1),
                            ),
                        )
                    )
    if warning_line is not None:
        fig.add_hline(
            y=warning_line,
            line_dash="dot",
            line_color=PALETTE["WARNING"],
            annotation_text=f"Warning ({warning_line})",
            annotation_position="top right",
        )
    if critical_line is not None:
        fig.add_hline(
            y=critical_line,
            line_dash="dash",
            line_color=PALETTE["CRITICAL"],
            annotation_text=f"Critical ({critical_line})",
            annotation_position="top right",
        )
    return _apply_fintech_layout(fig, title=title, yaxis_title=yaxis_title, height=height)


def multi_series_trend_chart(
    df,
    x_col,
    y_col,
    group_col,
    title,
    yaxis_title="",
    warning_line=None,
    critical_line=None,
    height=340,
):
    fig = go.Figure()
    if df is not None and not df.empty and y_col in df.columns and group_col in df.columns:
        valid = df.dropna(subset=[y_col])
        for idx, (grp_name, grp_df) in enumerate(valid.groupby(group_col, sort=True)):
            ordered = grp_df.sort_values(x_col)
            fig.add_trace(
                go.Scatter(
                    x=ordered[x_col],
                    y=ordered[y_col],
                    mode="lines+markers",
                    name=str(grp_name),
                    line=dict(color=SERIES_COLORS[idx % len(SERIES_COLORS)], width=2.2),
                    marker=dict(size=5),
                )
            )
    if warning_line is not None:
        fig.add_hline(y=warning_line, line_dash="dot", line_color=PALETTE["WARNING"], annotation_text="Warning")
    if critical_line is not None:
        fig.add_hline(y=critical_line, line_dash="dash", line_color=PALETTE["CRITICAL"], annotation_text="Critical")
    return _apply_fintech_layout(fig, title=title, yaxis_title=yaxis_title, height=height)


def comparison_bar_chart(df, x_col, y_col, color_col=None, title="", yaxis_title="", height=300):
    fig = go.Figure()
    if df is not None and not df.empty and y_col in df.columns and x_col in df.columns:
        valid = df.dropna(subset=[y_col])
        if not valid.empty:
            if color_col and color_col in valid.columns and color_col != x_col:
                for idx, (grp_name, grp_df) in enumerate(valid.groupby(color_col, sort=True)):
                    fig.add_trace(
                        go.Bar(
                            x=grp_df[x_col],
                            y=grp_df[y_col],
                            name=str(grp_name),
                            marker_color=SERIES_COLORS[idx % len(SERIES_COLORS)],
                        )
                    )
                fig.update_layout(barmode="group")
            else:
                fig.add_trace(
                    go.Bar(
                        x=valid[x_col],
                        y=valid[y_col],
                        name=yaxis_title or y_col,
                        marker_color=[SERIES_COLORS[i % len(SERIES_COLORS)] for i in range(len(valid))],
                    )
                )
    return _apply_fintech_layout(fig, title=title, yaxis_title=yaxis_title, height=height)


def alert_status_chart(alerts, title="Notification Delivery Status Breakdown"):
    if not alerts:
        return _apply_fintech_layout(go.Figure(), title=title, height=280)
    counts = pd.Series([a.get("delivery_status", "UNKNOWN") for a in alerts]).value_counts()
    status_colors = {
        "SENT": PALETTE["HEALTHY"],
        "PENDING": PALETTE["WARNING"],
        "SENDING": PALETTE["PRIMARY"],
        "FAILED": PALETTE["CRITICAL"],
        "GAVE_UP": "#991B1B",
        "SUPPRESSED": PALETTE["NO_DATA"],
    }
    fig = go.Figure(
        data=[
            go.Bar(
                x=list(counts.index),
                y=list(counts.values),
                marker_color=[status_colors.get(s, "#64748B") for s in counts.index],
                text=list(counts.values),
                textposition="auto",
            )
        ]
    )
    return _apply_fintech_layout(fig, title=title, yaxis_title="Alerts", height=280)
