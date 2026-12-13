"""Verification suite for the 2027 Goa Prediction Engine, Counterfactual Flip Math & Data Export."""

import json
from pathlib import Path
from starlette.requests import Request

from api.main import app
from api.routes.predictions import (
    SimulateRequest,
    get_constituency_prediction,
    get_prediction_overview,
    run_live_simulation,
)
from prediction_engine.simulator_and_recommendations import PredictionEngine, VIEWER_LENS_PARTIES


def test_engine_40_acs_and_panaji_decomposition():
    eng = PredictionEngine()
    sim = eng.simulate()
    assert len(sim["acs"]) == 40
    assert sim["majority_seats"] == 21
    assert sum(sim["baseline_seats"].values()) == 40

    panaji = next(a for a in sim["acs"] if a["ac_no"] == 11)
    assert panaji["favorite"] == "IND"
    assert panaji["candidates"]["IND"]["decomposition"]["local_connections_pts"] > 10.0
    assert panaji["candidates"]["BJP"]["decomposition"]["party_loyalty_pts"] > 10.0
    for slot in ["BJP", "INC", "IND", "AAP", "SHS", "RGP"]:
        assert slot in panaji["candidates"]


def test_counterfactual_party_lens_and_booths():
    eng = PredictionEngine()
    sim = eng.simulate()
    for p in VIEWER_LENS_PARTIES:
        lens = eng.analyze_party_lens(11, p, sim)
        assert len(lens["flip_conditions"]) >= 2
        assert "swing_booths" in lens["target_booths"]
        assert "high_growth_youth_booths" in lens["target_booths"]


def test_api_handlers_and_homepage_data():
    paths = list(app.openapi()["paths"].keys())
    assert "/api/predictions/overview" in paths
    assert "/api/predictions/constituency/{ac_no}" in paths
    assert "/api/predictions/simulate" in paths
    assert "/api/predictions/signals" in paths

    req = Request({"type": "http", "method": "GET", "path": "/", "headers": [], "client": ("127.0.0.1", 8000)})
    ov = get_prediction_overview(req)
    assert len(ov["acs"]) == 40

    c21 = get_constituency_prediction(req, ac_no=21, party="INC")
    assert c21["constituency"]["seat_status"] == "VACANT_EXPIRED"

    sim_res = run_live_simulation(
        req,
        SimulateRequest(simulations=1000, alliances=[["INC", "GFP"]], state_swing_pts={"INC": 2.0}, focus_ac=30, viewer_party="INC"),
    )
    assert sim_res["constituency"]["ac_no"] == 30

    data = json.loads(Path("/Users/avaneesh/Goa/homepage/assets/data.json").read_text(encoding="utf-8"))
    assert len(data["forecast"]["acs"]) == 40
    assert "SHS" in data["party_meta"]
    for ac in data["forecast"]["acs"]:
        assert set(VIEWER_LENS_PARTIES).issubset(ac["party_lenses"].keys())
