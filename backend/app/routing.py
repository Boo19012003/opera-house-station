"""Deterministic network routing, independent from database or web layer.

Input edge rows are prefiltered by station, status, permission, profile and
closures. The DB adapter is responsible for these restrictions.
"""
from __future__ import annotations

import math
from typing import Any, Sequence

import networkx as nx


class RouteNotFound(ValueError):
    """No directed route between the selected endpoints."""


def _length_xyz(coords: Sequence[Sequence[float]]) -> float:
    return sum(
        math.dist(a[:3], b[:3])
        for a, b in zip(coords, coords[1:])
    )


def shortest_route(
    edges: list[dict[str, Any]],
    start_node: str,
    target_nodes: Sequence[str],
    *,
    by_distance: bool = False,
) -> dict[str, Any]:
    """Find a directed path by travel time or route length.

    Parallel edges are kept and the edge used by the chosen metric is returned.
    Geometries are expected in the from_node -> to_node orientation.
    """
    goals = {str(node) for node in target_nodes}
    if not goals:
        raise RouteNotFound("Destination has no access nodes")

    graph = nx.MultiDiGraph()
    graph.add_node(str(start_node))
    for target in goals:
        graph.add_node(target)

    for edge in edges:
        cost = float(edge["cost_seconds"])
        if not math.isfinite(cost) or cost <= 0:
            raise ValueError(f"Invalid non-positive edge cost: {edge['id']}")
        coords = edge["coordinates"]
        if len(coords) < 2 or any(len(pt) != 3 for pt in coords):
            raise ValueError(f"Invalid LineStringZ for edge {edge['id']}")
        length = float(edge["length_m"]) if "length_m" in edge else _length_xyz(coords)
        if not math.isfinite(length) or length < 0:
            raise ValueError(f"Invalid edge length: {edge['id']}")
        u, v, eid = str(edge["from_node_id"]), str(edge["to_node_id"]), str(edge["id"])
        graph.add_edge(
            u, v, key=eid, cost_seconds=cost,
            coordinates=coords,
            edge_type=edge["edge_type"],
            length_m=length,
            cost_estimated=bool(edge.get("cost_estimated", True)),
        )

    metric = "length_m" if by_distance else "cost_seconds"
    lengths, paths = nx.single_source_dijkstra(graph, source=str(start_node), weight=metric)
    reachable = sorted((lengths[g], g) for g in goals if g in lengths)
    if not reachable:
        raise RouteNotFound("No traversable route for the selected profile and access rights")

    _, dest = reachable[0]
    node_path = paths[dest]
    segments: list[dict[str, Any]] = []
    line: list[list[float]] = []
    total_distance = 0.0
    total_seconds = 0.0
    has_estimated_cost = False
    for u, v in zip(node_path, node_path[1:]):
        choices = graph.get_edge_data(u, v)
        key, e = min(choices.items(), key=lambda item: (item[1][metric], item[1]["cost_seconds"], item[0]))
        points = [list(p) for p in e["coordinates"]]
        if line and line[-1] == points[0]:
            line.extend(points[1:])
        else:
            line.extend(points)
        total_distance += e["length_m"]
        total_seconds += e["cost_seconds"]
        has_estimated_cost = has_estimated_cost or e["cost_estimated"]
        segments.append({
            "edge_id": key, "edge_type": e["edge_type"],
            "from_node_id": u, "to_node_id": v,
            "cost_seconds": e["cost_seconds"], "length_m": e["length_m"],
            "coordinates": points,
        })
    return {
        "start_node_id": str(start_node), "end_node_id": dest,
        "node_ids": node_path, "edge_ids": [s["edge_id"] for s in segments],
        "segments": segments, "polyline_xyz": line,
        "distance_m": round(total_distance, 3),
        "estimated_seconds": round(total_seconds, 3),
        "contains_estimated_cost": has_estimated_cost,
    }
