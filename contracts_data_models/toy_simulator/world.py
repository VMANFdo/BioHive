"""The warehouse as a graph (NetworkX), loaded from the database layout tables."""
from __future__ import annotations

import math
import sqlite3

import networkx as nx


class World:
    def __init__(self, con: sqlite3.Connection):
        self.g = nx.DiGraph()
        for r in con.execute("SELECT from_node, to_node, distance_m, restricted FROM location_edges"):
            if not r["restricted"]:
                self.g.add_edge(r["from_node"], r["to_node"], weight=r["distance_m"])
        self.xy = {r["location_id"]: (r["x"], r["y"]) for r in con.execute("SELECT location_id, x, y FROM locations")}

    def route(self, a: str, b: str) -> tuple[list[str], float]:
        """Shortest path as (nodes, metres). Raises nx.NetworkXNoPath if unreachable."""
        if a == b:
            return [a], 0.0
        path = nx.shortest_path(self.g, a, b, weight="weight")
        return path, nx.path_weight(self.g, path, weight="weight")

    def distance(self, a: str, b: str) -> float:
        try:
            return self.route(a, b)[1]
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return math.inf

    def edge_len(self, a: str, b: str) -> float:
        return self.g[a][b]["weight"]

    def position(self, node: str, nxt: str | None = None, progress_m: float = 0.0) -> tuple[float, float]:
        x, y = self.xy[node]
        if nxt is None:
            return x, y
        x2, y2 = self.xy[nxt]
        f = min(1.0, progress_m / self.edge_len(node, nxt))
        return x + (x2 - x) * f, y + (y2 - y) * f
