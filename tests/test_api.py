import os

import pytest

os.environ["FRAMESCOPE_LLM"] = "offline"


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    d = tmp_path_factory.mktemp("fs")
    os.environ["FRAMESCOPE_DB"] = f"sqlite:///{d / 'api.db'}"
    from fastapi.testclient import TestClient

    from framescope import api, db, synth
    from framescope.ingest import read_directory

    synth.generate(d / "caps", drivers=("1.0", "2.0"), runs=3, seconds=10, presets=("high",),
                   regressed_driver="2.0")
    api._eng = db.engine()
    caps, errors = read_directory(d / "caps")
    assert not errors
    for c in caps:
        db.save_capture(api._eng, c)
    return TestClient(api.app)


def test_values_and_captures(client):
    v = client.get("/values").json()
    assert v["driver"] == ["1.0", "2.0"] and v["any_synthetic"] is True
    caps = client.get("/captures", params={"driver": "1.0"}).json()
    assert len(caps) == 9 and "low_1pct_fps" in caps[0]["metrics"]
    frames = client.get(f"/captures/{caps[0]['id']}/frames", params={"max_points": 200}).json()
    assert 0 < len(frames) <= 200


def test_compare_and_regressions(client):
    r = client.post("/compare", json={"baseline": "1.0", "candidate": "2.0", "n_boot": 300}).json()
    assert r["summary"]["generated_by"] == "template"
    assert {e["verdict"] for e in r["evidence"]} <= {"regression", "improvement", "no_change", "inconclusive"}
    regs = client.get("/regressions").json()
    assert all(e["verdict"] == "regression" for e in regs)
    assert client.get("/trend", params={"metric": "nope"}).status_code == 400
