import heapq
import math
import random
from typing import Dict, List, Optional, Tuple
import networkx as nx
from backend.core.models import (
    MeshAgentState as AgentState,
    MeshNetworkMessage as NetworkMessage,
    MeshObservation as Observation,
)


class JammingZone:
    def __init__(self, center: Tuple[float, float], radius: float, drop_boost: float = 0.85):
        self.center = center
        self.radius = radius
        self.drop_boost = drop_boost  # Extra packet drop probability inside zone


class DecentralizedMeshNetwork:
    """Module C: Dynamic proximity graph + async delay/loss/bandwidth simulator."""

    def __init__(
        self,
        base_packet_loss: float = 0.05,
        min_delay: int = 1,
        max_delay: int = 4,
        max_msgs_per_tick: int = 4,
        min_change_threshold: float = 0.75,
        seed: int = 42,
    ):
        self.base_packet_loss = base_packet_loss
        self.min_delay = min_delay
        self.max_delay = max_delay
        self.max_msgs_per_tick = max_msgs_per_tick
        self.min_change_threshold = min_change_threshold
        self.rng = random.Random(seed)

        self.graph = nx.Graph()
        self._in_flight: List[Tuple[int, int, NetworkMessage]] = []  # (deliver_tick, seq, msg)
        self._seq = 0
        self.jamming_zones: List[JammingZone] = []
        self.last_broadcast_est: Dict[str, Tuple[float, float]] = {}

        # Telemetry counters for Module D (Navya) & Module E (Kiran)
        self.total_sent = 0
        self.total_delivered = 0
        self.total_dropped = 0
        self.total_throttled = 0
        self.total_bytes = 0

    def update_topology(self, agents: Dict[str, AgentState]) -> nx.Graph:
        """Rebuilds dynamic proximity graph based on agent positions & comm_range."""
        self.graph.clear()
        agent_ids = list(agents.keys())

        for aid, state in agents.items():
            self.graph.add_node(aid, pos=state.position, attack=state.attack_type.value)

        for i in range(len(agent_ids)):
            for j in range(i + 1, len(agent_ids)):
                a1, a2 = agents[agent_ids[i]], agents[agent_ids[j]]
                dist = math.hypot(
                    a1.position[0] - a2.position[0],
                    a1.position[1] - a2.position[1],
                )
                effective_range = min(a1.comm_range, a2.comm_range)
                if dist <= effective_range:
                    self.graph.add_edge(a1.agent_id, a2.agent_id, distance=round(dist, 2))

        return self.graph

    def get_neighbors(self, agent_id: str) -> List[str]:
        if agent_id not in self.graph:
            return []
        return list(self.graph.neighbors(agent_id))

    def add_jamming_zone(
        self, x: float, y: float, radius: float = 180.0, drop_boost: float = 0.85
    ) -> None:
        self.jamming_zones.append(
            JammingZone(center=(x, y), radius=radius, drop_boost=drop_boost)
        )

    def clear_jamming_zones(self) -> None:
        self.jamming_zones.clear()

    def _effective_drop_prob(
        self, pos_a: Tuple[float, float], pos_b: Tuple[float, float]
    ) -> float:
        mid_x, mid_y = (pos_a[0] + pos_b[0]) / 2.0, (pos_a[1] + pos_b[1]) / 2.0
        drop_prob = self.base_packet_loss
        for zone in self.jamming_zones:
            if math.hypot(mid_x - zone.center[0], mid_y - zone.center[1]) <= zone.radius:
                drop_prob = min(1.0, drop_prob + zone.drop_boost)
        return drop_prob

    def broadcast(
        self,
        tick: int,
        sender: AgentState,
        observation: Observation,
        consensus_estimate: Optional[Tuple[float, float]],
        all_agents: Dict[str, AgentState],
    ) -> int:
        """Queues messages to neighbors subject to throttling, bandwidth caps, loss, and delay."""
        # Event-triggered throttling: skip if estimate barely changed (heartbeat every 5 ticks)
        if consensus_estimate is not None and sender.agent_id in self.last_broadcast_est:
            prev_x, prev_y = self.last_broadcast_est[sender.agent_id]
            delta = math.hypot(consensus_estimate[0] - prev_x, consensus_estimate[1] - prev_y)
            if delta < self.min_change_threshold and tick % 5 != 0:
                self.total_throttled += 1
                return 0

        if consensus_estimate is not None:
            self.last_broadcast_est[sender.agent_id] = consensus_estimate

        neighbors = self.get_neighbors(sender.agent_id)
        if not neighbors:
            return 0

        # Bandwidth cap: send to at most max_msgs_per_tick neighbors
        if len(neighbors) > self.max_msgs_per_tick:
            neighbors = self.rng.sample(neighbors, self.max_msgs_per_tick)

        queued_count = 0
        for nbr_id in neighbors:
            self.total_sent += 1
            nbr = all_agents[nbr_id]
            drop_prob = self._effective_drop_prob(sender.position, nbr.position)

            if self.rng.random() < drop_prob:
                self.total_dropped += 1
                continue

            delay = self.rng.randint(self.min_delay, self.max_delay)
            msg = NetworkMessage(
                sender_id=sender.agent_id,
                receiver_id=nbr_id,
                sent_tick=tick,
                deliver_tick=tick + delay,
                observation=observation,
                consensus_estimate=consensus_estimate,
            )
            self._seq += 1
            heapq.heappush(self._in_flight, (msg.deliver_tick, self._seq, msg))
            self.total_bytes += 64  # Compact 64-byte state vector overhead
            queued_count += 1

        return queued_count

    def deliver_due_messages(self, current_tick: int) -> Dict[str, List[NetworkMessage]]:
        """Pops all messages whose deliver_tick <= current_tick, grouped by receiver_id."""
        inbox: Dict[str, List[NetworkMessage]] = {}
        while self._in_flight and self._in_flight[0][0] <= current_tick:
            _, _, msg = heapq.heappop(self._in_flight)
            self.total_delivered += 1
            inbox.setdefault(msg.receiver_id, []).append(msg)
        return inbox

    def get_metrics(self) -> Dict[str, float | int | None]:
        pdr = self.total_delivered / self.total_sent if self.total_sent > 0 else None
        packet_loss = self.total_dropped / self.total_sent if self.total_sent > 0 else None
        partitions = nx.number_connected_components(self.graph) if len(self.graph) > 0 else 0
        return {
            "packet_delivery_ratio": round(pdr, 3) if pdr is not None else None,
            "packet_loss_ratio": round(packet_loss, 3) if packet_loss is not None else None,
            "total_sent": self.total_sent,
            "total_delivered": self.total_delivered,
            "total_dropped": self.total_dropped,
            "total_bytes": self.total_bytes,
            "total_throttled": self.total_throttled,
            "partitions": partitions,
            "in_flight": len(self._in_flight),
        }

    def get_topology_snapshot(self) -> Dict:
        """Returns nodes, active links, jamming zones, and metrics for Navya's Plotly map."""
        return {
            "nodes": list(self.graph.nodes(data=True)),
            "edges": [(u, v, d["distance"]) for u, v, d in self.graph.edges(data=True)],
            "jamming_zones": [
                {"center": z.center, "radius": z.radius, "drop_boost": z.drop_boost}
                for z in self.jamming_zones
            ],
            "metrics": self.get_metrics(),
        }