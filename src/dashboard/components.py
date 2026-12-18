import plotly.graph_objects as go
import numpy as np


def build_arena_figure(agents: list[dict], links: list[tuple[int, int]], jamming_zone: dict | None = None) -> go.Figure:
    """2D tactical arena map showing agents, mesh links, trust status, and optional jamming zone."""
    fig = go.Figure()

    # Draw communication links
    for src_idx, dst_idx in links:
        a = agents[src_idx]
        b = agents[dst_idx]
        fig.add_trace(
            go.Scatter(
                x=[a["x"], b["x"]],
                y=[a["y"], b["y"]],
                mode="lines",
                line=dict(color="rgba(120, 144, 156, 0.45)", width=1.5),
                hoverinfo="none",
                showlegend=False,
            )
        )

    # Optional jamming zone circle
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

    # Separate honest vs compromised/faulty agents for clear legend
    honest = [a for a in agents if a["status"] == "honest"]
    compromised = [a for a in agents if a["status"] != "honest"]

    if honest:
        fig.add_trace(
            go.Scatter(
                x=[a["x"] for a in honest],
                y=[a["y"] for a in honest],
                mode="markers+text",
                text=[f"A{a['id']}" for a in honest],
                textposition="top center",
                marker=dict(
                    size=16,
                    color=[a["trust"] for a in honest],
                    colorscale="Tealgrn",
                    cmin=0.0,
                    cmax=1.0,
                    colorbar=dict(title="Trust"),
                    line=dict(width=1.5, color="#0f172a"),
                ),
                name="Honest Agents",
                customdata=[[a["id"], a["trust"], a["belief"]] for a in honest],
                hovertemplate="<b>Agent %{customdata[0]}</b><br>Trust: %{customdata[1]:.2f}<br>Belief: %{customdata[2]:.2f}<extra></extra>",
            )
        )

    if compromised:
        fig.add_trace(
            go.Scatter(
                x=[a["x"] for a in compromised],
                y=[a["y"] for a in compromised],
                mode="markers+text",
                text=[f"A{a['id']}" for a in compromised],
                textposition="top center",
                marker=dict(
                    size=18,
                    symbol="x",
                    color="#ef4444",
                    line=dict(width=2, color="#7f1d1d"),
                ),
                name="Byzantine / Compromised",
                customdata=[[a["id"], a["trust"], a["belief"]] for a in compromised],
                hovertemplate="<b>Agent %{customdata[0]} (Compromised)</b><br>Trust: %{customdata[1]:.2f}<br>Belief: %{customdata[2]:.2f}<extra></extra>",
            )
        )

    fig.update_layout(
        title="SAFER Multi-Agent Mesh Topology",
        xaxis=dict(title="X (m)", range=[0, 100], zeroline=False),
        yaxis=dict(title="Y (m)", range=[0, 100], zeroline=False, scaleanchor="x", scaleratio=1),
        margin=dict(l=20, r=20, t=45, b=20),
        height=480,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return fig


def build_consensus_curve(steps: list[int], safer_error: list[float], baseline_error: list[float]) -> go.Figure:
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
    fig.update_layout(
        title="Consensus Error Over Time",
        xaxis_title="Simulation Step",
        yaxis_title="Mean Absolute Error",
        margin=dict(l=20, r=20, t=45, b=20),
        height=320,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return fig
