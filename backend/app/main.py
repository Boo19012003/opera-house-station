"""FastAPI interface to the station's simplified 3D navigation graph."""
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator

from . import db
from .routing import RouteNotFound, shortest_route

app = FastAPI(title="Metro Indoor Navigation", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST"], allow_headers=["Content-Type"],
)

WALK_EDGE_TYPES = ["WALK", "GATE", "DOOR", "ENTRANCE"]
MOVEMENT_EDGE_TYPES = {
    "ELEVATOR_ONLY": [*WALK_EDGE_TYPES, "ELEVATOR"],
    "STEP_FREE": [*WALK_EDGE_TYPES, "ELEVATOR"],
    "STAIRS_ONLY": [*WALK_EDGE_TYPES, "STAIRS"],
    "WALK_ONLY": WALK_EDGE_TYPES,
}


class RouteRequest(BaseModel):
    start_node_id: UUID
    destination_node_id: UUID | None = None
    destination_poi_id: UUID | None = None
    destination_category: str | None = Field(
        default=None, min_length=1, description="Category code from /pois; choose the shortest reachable route in the group.",
    )
    profile: str = Field(default="DEFAULT", pattern=r"^[A-Z_]+$")
    has_valid_ticket: bool = False

    @model_validator(mode="after")
    def exactly_one_destination(self):
        destinations = (self.destination_node_id, self.destination_poi_id, self.destination_category)
        if sum(value is not None for value in destinations) != 1:
            raise ValueError("Exactly one destination_node_id, destination_poi_id or destination_category is required")
        return self


def station_or_404(conn, code: str):
    station = db.get_station(conn, code)
    if station is None:
        raise HTTPException(404, "Station not found")
    return station


@app.get("/health")
def health():
    with db.connection() as conn:
        conn.execute("SELECT 1")
    return {"ok": True}


@app.get("/stations")
def stations():
    with db.connection() as conn:
        return db.all_(conn, "SELECT code,name,graph_revision FROM stations ORDER BY code")


@app.get("/stations/{code}/scene")
def scene(code: str):
    with db.connection() as conn:
        station = station_or_404(conn, code)
        return {"station": station, **db.get_scene(conn, station["id"])}


@app.get("/stations/{code}/nodes")
def nodes(code: str):
    with db.connection() as conn:
        station = station_or_404(conn, code)
        return db.list_nodes(conn, station["id"])


@app.get("/stations/{code}/pois")
def pois(code: str, category: str | None = Query(default=None)):
    with db.connection() as conn:
        station = station_or_404(conn, code)
        return db.list_pois(conn, station["id"], category)


@app.post("/stations/{code}/route")
def route(code: str, request: RouteRequest):
    destinations_by_node = {}
    with db.connection() as conn:
        station = station_or_404(conn, code)
        sid = station["id"]
        if not db.active_node_in_station(conn, sid, request.start_node_id):
            raise HTTPException(404, "Start node is unavailable or unverified")
        if request.destination_node_id is not None:
            if not db.active_node_in_station(conn, sid, request.destination_node_id):
                raise HTTPException(404, "Destination node is unavailable or unverified")
            targets = [str(request.destination_node_id)]
        else:
            access = db.destination_access_nodes(conn, sid, poi_id=request.destination_poi_id,
                                                 category=request.destination_category)
            for row in access:
                node_id = str(row.pop("node_id"))
                destinations_by_node.setdefault(node_id, row)
            targets = list(destinations_by_node)
            if not targets:
                detail = ("No open destination in this category has an available access node"
                          if request.destination_category else "POI has no currently available access nodes")
                raise HTTPException(404, detail)
        allowed_edge_types = MOVEMENT_EDGE_TYPES.get(request.profile)
        profile = db.get_routing_profile(conn, "DEFAULT" if allowed_edge_types is not None else request.profile)
        if not profile:
            raise HTTPException(404, "Unknown routing profile")
        edges = db.get_active_edges(conn, sid, profile["id"], request.has_valid_ticket,
                                   allowed_edge_types=allowed_edge_types)
    try:
        result = shortest_route(edges, str(request.start_node_id), targets,
                                by_distance=request.destination_category is not None)
    except RouteNotFound as exc:
        raise HTTPException(409, str(exc)) from exc
    result.update({"station_code": code, "profile": request.profile,
                   "graph_revision": station["graph_revision"]})
    if destinations_by_node:
        result["destination"] = destinations_by_node[result["end_node_id"]]
    return result
