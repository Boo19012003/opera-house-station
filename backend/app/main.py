"""FastAPI interface to the station's 3D scene and reference data."""

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from . import db

app = FastAPI(title="Metro Indoor Navigation", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET"], allow_headers=["Content-Type"],
)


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
