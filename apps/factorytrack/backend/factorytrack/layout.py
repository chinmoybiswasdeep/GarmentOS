"""The floor as a graph: stations are nodes with coordinates; aisles are edges whose length is the straight
distance between their ends unless the file gives one. Shortest paths come from NetworkX (Dijkstra).

The same layout feeds the live floor map and the transport simulation, so both talk about the same places.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx

LAYOUTS = Path(__file__).resolve().parents[2] / "layouts"


class LayoutError(ValueError):
    pass


@dataclass(frozen=True)
class Station:
    code: str
    name: str
    kind: str
    x_m: float
    y_m: float
    capacity: int


@dataclass
class Layout:
    code: str
    version: int
    name: str
    stations: dict[str, Station]
    edges: list[tuple[str, str, float]]
    route: list[str]
    lanes: list[tuple[str, str, float]]
    charger: str
    spec: dict = field(repr=False)

    def graph(self, blocked: frozenset[tuple[str, str]] = frozenset()) -> nx.Graph:
        g = nx.Graph()
        g.add_nodes_from(self.stations)
        for a, b, d in self.edges:
            if (a, b) not in blocked and (b, a) not in blocked:
                g.add_edge(a, b, length=d)
        return g

    def distances(self, blocked: frozenset[tuple[str, str]] = frozenset()) -> dict[str, dict[str, float]]:
        """Shortest aisle distance in metres between every pair of stations that can still reach each other."""
        g = self.graph(blocked)
        # Rounded to the centimetre, so A->B equals B->A whatever order the path lengths were added in.
        return {
            a: {b: round(m, 2) for b, m in d.items()}
            for a, d in nx.all_pairs_dijkstra_path_length(g, weight="length")
        }

    def path(self, a: str, b: str, blocked: frozenset[tuple[str, str]] = frozenset()) -> list[str]:
        return list(nx.dijkstra_path(self.graph(blocked), a, b, weight="length"))


def parse(spec: dict) -> Layout:
    try:
        stations = {
            s["code"]: Station(
                s["code"], s["name"], s["kind"], float(s["x_m"]), float(s["y_m"]), int(s["capacity"])
            )
            for s in spec["stations"]
        }
        if len(stations) != len(spec["stations"]):
            raise LayoutError("Station codes must be unique")
        edges = []
        for e in spec["edges"]:
            a, b = e[0], e[1]
            for code in (a, b):
                if code not in stations:
                    raise LayoutError(f"Aisle {a}-{b} names an unknown station {code}")
            sa, sb = stations[a], stations[b]
            length = float(e[2]) if len(e) > 2 else math.hypot(sa.x_m - sb.x_m, sa.y_m - sb.y_m)
            if length <= 0:
                raise LayoutError(f"Aisle {a}-{b} must have a positive length")
            edges.append((a, b, round(length, 2)))
        lanes = [(x["from"], x["to"], float(x["weight"])) for x in spec["lanes"]]
        route = list(spec["route"])
        charger = spec["charger"]
    except (KeyError, TypeError, IndexError) as e:
        raise LayoutError(f"The layout file is missing or misusing a field: {e}") from e
    for a, b, w in lanes:
        if a not in stations or b not in stations or a == b or w <= 0:
            raise LayoutError(f"Transport lane {a}->{b} is not valid")
    for code in [*route, charger]:
        if code not in stations:
            raise LayoutError(f"{code} is not a station")
    layout = Layout(
        spec["code"], int(spec["version"]), spec["name"], stations, edges, route, lanes, charger, spec
    )
    if not nx.is_connected(layout.graph()):
        raise LayoutError("Every station must be reachable from every other")
    return layout


def load(code: str = "knit-floor") -> Layout:
    path = LAYOUTS / f"{code}.json"
    if not path.is_file():
        raise LayoutError(f"No layout file {path.name}")
    return parse(json.loads(path.read_text(encoding="utf-8")))
