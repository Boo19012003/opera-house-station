import pytest
from app.routing import RouteNotFound, shortest_route


def edge(key, u, v, cost, edge_type="WALK", xyz=None):
    return {"id":key,"from_node_id":u,"to_node_id":v,"cost_seconds":cost,
            "coordinates":xyz or [[0,0,0],[1,0,0]],"edge_type":edge_type,
            "length_m":2.0,"cost_estimated":True}


def test_directed_route_and_geometry():
    route=shortest_route([
        edge("a","A","B",2,xyz=[[0,0,0],[1,0,0]]),
        edge("b","B","C",3,xyz=[[1,0,0],[1,1,-5]])
    ],"A",["C"])
    assert route["edge_ids"]==["a","b"]
    assert route["polyline_xyz"]==[[0,0,0],[1,0,0],[1,1,-5]]
    assert route["estimated_seconds"]==5
    with pytest.raises(RouteNotFound):
        shortest_route([edge("a","A","B",2)],"B",["A"])


def test_parallel_edges_choose_cheapest():
    r=shortest_route([edge("slow","A","B",9),edge("fast","A","B",2)],"A",["B"])
    assert r["edge_ids"]==["fast"]


def test_nearest_poi_access_node():
    r=shortest_route([edge("a","S","X",10),edge("b","S","Y",3)],"S",["X","Y"])
    assert r["end_node_id"]=="Y"


def test_category_prefers_the_shortest_reachable_path_and_reports_its_time():
    edges = [
        dict(edge("fast", "S", "N", 2), length_m=20),
        dict(edge("short", "S", "N", 8), length_m=4),
        dict(edge("to_near", "N", "NEAR", 3), length_m=1),
        dict(edge("to_far", "S", "FAR", 1), length_m=15),
    ]
    targets = ["UNREACHABLE", "FAR", "NEAR"]
    assert shortest_route(edges, "S", targets)["end_node_id"] == "FAR"
    route = shortest_route(edges, "S", targets, by_distance=True)
    assert route["end_node_id"] == "NEAR"
    assert route["edge_ids"] == ["short", "to_near"]
    assert route["distance_m"] == 5
    assert route["estimated_seconds"] == 11


def test_step_free_profile_example():
    ordinary=[edge("stair","G","B1",5,"STAIRS"),edge("lift","G","B1",15,"ELEVATOR")]
    step_free=[x for x in ordinary if x["edge_type"]!="STAIRS"]
    assert shortest_route(ordinary,"G",["B1"])["edge_ids"]==["stair"]
    assert shortest_route(step_free,"G",["B1"])["edge_ids"]==["lift"]


def test_closure_filters_before_routing():
    # DB adapter excludes active closures before passing edges to this function.
    open_edges=[edge("lift","G","B1",15,"ELEVATOR")]
    assert shortest_route(open_edges,"G",["B1"])["edge_ids"]==["lift"]


def test_reject_bad_cost():
    with pytest.raises(ValueError):
        shortest_route([edge("a","A","B",0)],"A",["B"])


def test_unreachable_node():
    with pytest.raises(RouteNotFound):
        shortest_route([edge("a","A","B",1)],"A",["Z"])


def test_same_origin_and_destination():
    r=shortest_route([],"A",["A"])
    assert r["estimated_seconds"]==0 and r["segments"]==[]
