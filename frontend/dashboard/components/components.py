import plotly.graph_objects as go
import numpy as np


def build_arena_figure(agents: list[dict], links: list[tuple[int, int]], jamming_zone: dict | None = None) -> go.Figure:
    """2D tactical arena map showing agents, mesh links, trust status, and optional jamming zone."""
    fig = go.Figure()

    link_x = []
    link_y = []
    for src_idx, dst_idx in links:
        source = agents[src_idx]
        target = agents[dst_idx]
        link_x.extend([source["x"], target["x"], None])
        link_y.extend([source["y"], target["y"], None])
    if link_x:
        fig.add_trace(
            go.Scatter(
                x=link_x,
                y=link_y,
                mode="lines",
                line=dict(color="rgba(120, 144, 156, 0.35)", width=1),
                hoverinfo="skip",
                showlegend=False,
            )
        )

    if jamming_zone:
        theta = np.linspace(0, 2 * np.pi, 60)
        jx = jamming_zone["x"] + jamming_zone["radius"] * np.cos(theta)
        jy = jamming_zone["y"] + jamming_zone["radius"] * np.sin(theta)
        fig.add_trace(
            go.Scatter(
                x=jx,
                y=jy,
                fill="toself",
                fillcolor="rgba(239, 68, 68, 0.14)",
                line=dict(color="rgba(239, 68, 68, 0.7)", dash="dash"),
                name="Jamming Zone",
                hoverinfo="name",
            )
        )

    honest = [a for a in agents if a["status"] == "honest"]
    compromised = [a for a in agents if a["status"] != "honest"]

    if honest:
        fig.add_trace(
            go.Scatter(
                x=[a["x"] for a in honest],
                y=[a["y"] for a in honest],
                mode="markers",
                marker=dict(
                    size=12,
                    color="#38bdf8",
                    symbol="circle",
                    line=dict(width=1.5, color="#e0f2fe"),
                ),
                name="Cooperative",
                customdata=[
                    [
                        a.get("agent_id", f"A{a['id']}"),
                        a.get("sensor_type", "N/A"),
                        a["trust"],
                        a["x"],
                        a["y"],
                    ]
                    for a in honest
                ],
                hovertemplate=(
                    "<b>%{customdata[0]}</b><br>Sensor: %{customdata[1]}"
                    "<br>Configured status: Cooperative"
                    "<br>Trust: %{customdata[2]:.3f}"
                    "<br>Position: (%{customdata[3]:.1f}, %{customdata[4]:.1f})"
                    "<extra></extra>"
                ),
            )
        )

    if compromised:
        fig.add_trace(
            go.Scatter(
                x=[a["x"] for a in compromised],
                y=[a["y"] for a in compromised],
                mode="markers",
                marker=dict(
                    size=14,
                    symbol="diamond",
                    color="#fb7185",
                    line=dict(width=1.5, color="#ffe4e6"),
                ),
                name="Byzantine",
                customdata=[
                    [
                        a.get("agent_id", f"A{a['id']}"),
                        a.get("sensor_type", "N/A"),
                        a["trust"],
                        a["x"],
                        a["y"],
                    ]
                    for a in compromised
                ],
                hovertemplate=(
                    "<b>%{customdata[0]}</b><br>Sensor: %{customdata[1]}"
                    "<br>Configured status: Byzantine"
                    "<br>Trust: %{customdata[2]:.3f}"
                    "<br>Position: (%{customdata[3]:.1f}, %{customdata[4]:.1f})"
                    "<extra></extra>"
                ),
            )
        )

    if agents:
        x_values = [float(agent["x"]) for agent in agents]
        y_values = [float(agent["y"]) for agent in agents]
        x_padding = max((max(x_values) - min(x_values)) * 0.08, 5.0)
        y_padding = max((max(y_values) - min(y_values)) * 0.08, 5.0)
        x_range = [min(x_values) - x_padding, max(x_values) + x_padding]
        y_range = [min(y_values) - y_padding, max(y_values) + y_padding]
    else:
        x_range = [0, 100]
        y_range = [0, 100]

    fig.update_layout(
        title=dict(text="Agent Network Topology", x=0.02, xanchor="left"),
        xaxis=dict(title="X position (m)", range=x_range, zeroline=False),
        yaxis=dict(
            title="Y position (m)",
            range=y_range,
            zeroline=False,
            scaleanchor="x",
            scaleratio=1,
        ),
        margin=dict(l=55, r=20, t=65, b=100),
        height=440,
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.33,
            xanchor="left",
            x=0,
        ),
        font=dict(size=11),
        hovermode="closest",
    )
    return fig


def build_consensus_curve(
    steps: list[int],
    safer_error: list[float | None],
    baseline_error: list[float | None],
) -> go.Figure:
    """Line chart comparing SAFER reconciliation error against a naive average baseline."""
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=steps,
            y=safer_error,
            mode="lines+markers",
            name="SAFER (Byzantine-Resilient)",
            line=dict(color="#10b981", width=2.5),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=steps,
            y=baseline_error,
            mode="lines",
            name="Naive Mean Baseline",
            line=dict(color="#f97316", width=2, dash="dash"),
        )
    )
    if not any(value is not None for value in safer_error + baseline_error):
        fig.add_annotation(
            text="No valid estimates in this run",
            x=0.5,
            y=0.5,
            xref="paper",
            yref="paper",
            showarrow=False,
            font=dict(color="#98a8bc", size=13),
        )
    fig.update_layout(
        title=dict(text="Estimate Error by Simulation Tick", x=0.02, xanchor="left"),
        xaxis_title="Simulation Step",
        yaxis_title="Absolute error (m)",
        margin=dict(l=55, r=20, t=70, b=50),
        height=360,
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.18,
            xanchor="left",
            x=0,
        ),
        font=dict(size=11),
        hovermode="x unified",
    )
    return fig


def build_trust_history_figure(trust_states: list[dict]) -> go.Figure:
    """Compare agent trust values while encoding configured status by marker shape."""
    fig = go.Figure()
    if not trust_states:
        fig.update_layout(title="Agent Trust Scores")
        return fig
    ordered = sorted(
        trust_states,
        key=lambda item: (-float(item["trust"]), str(item.get("agent_id", ""))),
    )
    for configured_byzantine, label, symbol in (
        (False, "Cooperative", "circle"),
        (True, "Byzantine", "diamond"),
    ):
        group = [
            item
            for item in ordered
            if (item["status"] != "honest") is configured_byzantine
        ]
        if not group:
            continue
        fig.add_trace(
            go.Scatter(
                x=[float(item["trust"]) for item in group],
                y=[item.get("agent_id", f"A{item['id']}") for item in group],
                mode="markers",
                name=label,
                marker=dict(
                    size=11,
                    symbol=symbol,
                    color="#38bdf8",
                    line=dict(width=1.5, color="#e0f2fe"),
                ),
                customdata=[
                    [
                        item.get("sensor_type", "N/A"),
                        "Byzantine" if item["status"] != "honest" else "Cooperative",
                    ]
                    for item in group
                ],
                hovertemplate=(
                    "<b>%{y}</b><br>Trust: %{x:.3f}"
                    "<br>Sensor: %{customdata[0]}"
                    "<br>Configured status: %{customdata[1]}<extra></extra>"
                ),
            )
        )
    fig.add_vline(
        x=0.70,
        line_dash="dash",
        line_color="#34d399",
    )
    fig.add_vline(
        x=0.50,
        line_dash="dot",
        line_color="#fbbf24",
    )
    fig.update_layout(
        title=dict(text="Agent Trust Scores", x=0.02, xanchor="left"),
        xaxis_title="Trust score",
        yaxis_title="Agent",
        xaxis=dict(range=[0.0, 1.0]),
        height=430,
        margin=dict(l=80, r=20, t=70, b=55),
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.16,
            xanchor="left",
            x=0,
        ),
        font=dict(size=11),
        hovermode="closest",
    )
    return fig


def build_trust_history_over_time(records: list[dict]) -> go.Figure:
    """Plot persisted trust updates by agent without rendering empty series."""
    fig = go.Figure()
    agents = sorted({
        str(record["agent_id"])
        for record in records
        if record.get("agent_id")
        and record.get("timestamp") is not None
        and isinstance(record.get("trust_value"), (int, float))
        and np.isfinite(float(record["trust_value"]))
    })
    for agent_id in agents:
        agent_records = sorted(
            (
                record
                for record in records
                if str(record.get("agent_id")) == agent_id
                and record.get("timestamp") is not None
                and isinstance(record.get("trust_value"), (int, float))
                and np.isfinite(float(record["trust_value"]))
            ),
            key=lambda record: record["timestamp"],
        )
        fig.add_trace(
            go.Scatter(
                x=[record["timestamp"] for record in agent_records],
                y=[float(record["trust_value"]) for record in agent_records],
                mode="lines+markers",
                name=agent_id,
                line=dict(width=1.5),
                marker=dict(size=6),
                hovertemplate=(
                    "<b>%{fullData.name}</b><br>%{x|%Y-%m-%d %H:%M:%S}"
                    "<br>Trust: %{y:.3f}<extra></extra>"
                ),
            )
        )
    fig.update_layout(
        title=dict(text="Trust History by Agent", x=0.02, xanchor="left"),
        xaxis=dict(
            title="Timestamp",
            tickformat="%H:%M:%S",
            nticks=6,
        ),
        yaxis_title="Trust score",
        yaxis=dict(range=[0, 1]),
        height=300,
        margin=dict(l=55, r=20, t=65, b=55),
        font=dict(size=11),
        hovermode="x unified",
        showlegend=len(agents) <= 8,
    )
    if not agents:
        fig.add_annotation(
            text="No recorded trust updates for this run",
            x=0.5,
            y=0.5,
            xref="paper",
            yref="paper",
            showarrow=False,
            font=dict(color="#98a8bc", size=13),
        )
    return fig
