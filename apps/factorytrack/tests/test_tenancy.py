"""A person of another factory sees none of this factory's floor: lists are empty, guessed codes and ids are not
found, and figures count nothing. The factory comes from the signed-in identity, never from the request."""

from __future__ import annotations


def test_another_factory_sees_no_floor_record(as_user):
    ours = as_user("owner")
    batch = ours.get("/api/v1/batches").json()[0]["code"]
    other = as_user("owner", factory=2)
    assert other.get("/api/v1/batches").json() == []
    assert other.get(f"/api/v1/batches/{batch}").status_code == 404
    floor = other.get("/api/v1/floor").json()
    assert floor["devices"] == [] and floor["recent"] == [] and floor["alerts"] == []
    assert other.get("/api/v1/transport/tasks", params={"state": "all"}).json() == []
    figures = {m["key"]: m["value"] for m in other.get("/api/v1/kpis").json()["metrics"]}
    assert figures == {"transport_backlog": 0, "batches_on_hold": 0, "readers_down": 0, "floor_alerts": 0}
    assert other.get("/api/v1/timeline", params={"batch": batch}).json()["events"] == []
    source = as_user("admin", factory=2).get("/api/v1/reconciliation/source").json()
    assert source["batches"] == [] and source["movements"] == []
    # Writing to another factory's batch is refused as if it did not exist.
    held = as_user("quality", factory=2).post(
        f"/api/v1/batches/{batch}/hold", json={"inspection_id": 1, "reason": "Guessing a code"}
    )
    assert held.status_code == 404
