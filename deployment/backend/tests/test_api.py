"""
End-to-end integration tests for the Goa Election & Electors Data API against live MongoDB.
Starts an ephemeral uvicorn process if API_BASE_URL is not already provided.
"""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEPLOYMENT_DIR = BACKEND_DIR.parent
explicit_env = os.getenv("ENV_FILE", "").strip()
if explicit_env and Path(explicit_env).is_file():
    load_dotenv(explicit_env, override=False)
else:
    for env_path in (BACKEND_DIR / ".env", DEPLOYMENT_DIR / ".env"):
        if env_path.is_file():
            load_dotenv(env_path, override=False)

API_KEY = os.getenv("API_KEY", "")
SHOW_PII = os.getenv("EXPLORER_SHOW_PII", "false").strip().lower() in {"1", "true", "yes", "on"}


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


BASE_URL = os.getenv("API_BASE_URL", "")
_TEST_PORT: int | None = None


def request_json(path: str, api_key: str | None = API_KEY) -> tuple[int, dict, float]:
    req = urllib.request.Request(f"{BASE_URL}{path}")
    if api_key is not None:
        req.add_header("X-API-Key", api_key)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return resp.status, body, (time.perf_counter() - t0) * 1000
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"raw": raw}
        return e.code, body, (time.perf_counter() - t0) * 1000


@pytest.fixture(scope="session", autouse=True)
def api_server():
    global BASE_URL
    if BASE_URL:
        yield
        return
    port = _find_free_port()
    BASE_URL = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(BACKEND_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            code, _, _ = request_json("/health", api_key=None)
            if code == 200:
                break
        except Exception:
            time.sleep(0.3)
    else:
        proc.terminate()
        raise RuntimeError("Uvicorn test server failed to start")
    yield
    proc.terminate()
    proc.wait(timeout=5)


def test_health_and_auth():
    code, body, _ = request_json("/health", api_key=None)
    assert code == 200
    assert body["mongodb"] == "connected"

    code, _, _ = request_json("/api/databases", api_key=None)
    assert code == 401

    code, _, _ = request_json("/api/databases", api_key="wrong-key")
    assert code == 403


def test_discovery_and_pii_redaction():
    code, body, _ = request_json("/api/databases")
    assert code == 200
    db_names = {d["database"] for d in body["databases"]}
    assert db_names == {"goa_electors_db", "goa_elections_db"}

    code, body, _ = request_json("/api/databases/goa_electors_db/collections")
    assert code == 200
    cols = {c["collection"]: c for c in body["collections"]}
    assert cols["voters"]["exact_count"] == 1091047
    assert cols["households"]["exact_count"] == 355837
    assert cols["booth_stats"]["exact_count"] == 1731

    code, body, _ = request_json("/api/databases/goa_electors_db/collections/voters/schema?sample_size=50")
    assert code == 200
    assert "epic_number" in body["fields"]

    # PII is redacted unless the official-use override is enabled
    code, body, _ = request_json("/api/databases/goa_electors_db/collections/voters/sample?limit=2")
    assert code == 200
    if SHOW_PII:
        assert body["pii_redacted"] is False
        for doc in body["data"]:
            assert doc["epic_number"] != "[REDACTED]"
            assert doc["voter_name"] != "[REDACTED]"
    else:
        assert body["pii_redacted"] is True
        for doc in body["data"]:
            assert doc["epic_number"] in ("[REDACTED]", "", None)
            assert doc["voter_name"] in ("[REDACTED]", "", None)
        assert any(doc["epic_number"] == "[REDACTED]" for doc in body["data"])

    # System DB blocked
    code, _, _ = request_json("/api/databases/admin/collections")
    assert code == 403


def test_collection_records_pagination_and_pii_redaction():
    code, body, _ = request_json(
        "/api/databases/goa_elections_db/collections/assembly_results/records?limit=100"
    )
    assert code == 200
    assert body["count"] == 100
    assert body["total_count"] == 169
    assert body["has_more"] is True
    assert body["pii_redacted"] is False
    assert body["sort"]["label"] == "Year ↓ · AC No. ↑"
    assert [doc["year"] for doc in body["data"]] == sorted(
        [doc["year"] for doc in body["data"]], reverse=True
    )
    cursor = body["next_cursor"]
    assert cursor

    code, page2, _ = request_json(
        f"/api/databases/goa_elections_db/collections/assembly_results/records?limit=100&cursor={cursor}"
    )
    assert code == 200
    assert page2["count"] == 69
    assert page2["offset"] == 100
    assert page2["has_more"] is False
    assert page2["data"][0]["_id"] != body["data"][0]["_id"]

    code, pii, _ = request_json(
        "/api/databases/goa_electors_db/collections/voters/records?limit=5"
    )
    assert code == 200
    assert pii["total_count"] == 1091047
    if SHOW_PII:
        assert pii["pii_redacted"] is False
        for doc in pii["data"]:
            assert doc["voter_name"] != "[REDACTED]"
            assert doc["epic_number"] != "[REDACTED]"
    else:
        assert pii["pii_redacted"] is True
        for doc in pii["data"]:
            assert doc["voter_name"] in ("[REDACTED]", "", None)
            assert doc["epic_number"] in ("[REDACTED]", "", None)
        assert any(doc["epic_number"] == "[REDACTED]" for doc in pii["data"])


def test_collection_filters_search_and_filtered_records():
    code, body, _ = request_json("/api/databases/goa_electors_db/collections/voters/filters")
    assert code == 200
    fields = {f["field"]: f for f in body["filters"]}
    field_order = [f["field"] for f in body["filters"]]
    assert field_order[:5] == [
        "assembly_constituency.number",
        "assembly_constituency.name",
        "district",
        "part_number",
        "gender",
    ]
    assert fields["gender"]["type"] == "select"
    assert fields["assembly_constituency.number"]["value_type"] == "int"
    assert fields["age"]["type"] == "number"
    assert fields["epic_number"]["type"] == "text"
    part_numbers = [int(option["value"]) for option in fields["part_number"]["options"]]
    assert part_numbers == sorted(part_numbers)
    assert body["search"]["enabled"] is True
    assert body["search"]["mode"] == "text"

    code, sorted_body, _ = request_json(
        "/api/databases/goa_electors_db/collections/voters/records?limit=10"
    )
    assert sorted_body["sort"]["label"] == "AC No. ↑ · Part No. ↑"
    pairs = [
        (doc["assembly_constituency"]["number"], doc["part_number"])
        for doc in sorted_body["data"]
    ]
    assert pairs == sorted(pairs)

    code, _, _ = request_json(
        "/api/databases/goa_electors_db/collections/voters/records?limit=10&cursor=not-a-token"
    )
    assert code == 400

    code, body, _ = request_json(
        "/api/databases/goa_electors_db/collections/voters/records?limit=10&f_gender=Female"
    )
    assert code == 200
    assert 0 < body["total_count"] < 1091047
    assert body["count"] == 10
    assert all(doc["gender"] == "Female" for doc in body["data"])

    code, body, _ = request_json(
        "/api/databases/goa_electors_db/collections/voters/records?limit=10&q=Nuvem"
    )
    assert code == 200
    assert body["total_count"] > 0
    assert body["count"] > 0

    code, body, _ = request_json(
        "/api/databases/goa_electors_db/collections/voters/records?limit=1&f_age=not-a-number"
    )
    assert code == 400


def test_legacy_pii_blocking():
    code, _, _ = request_json("/api/db/goa_electors_db/voters?limit=5")
    assert code == 403
    code, _, _ = request_json("/api/db/goa_electors_db/households/export")
    assert code == 403
    code, body, _ = request_json("/api/db/goa_elections_db/assembly_results?year=2022&limit=5")
    assert code == 200
    assert body["count"] == 5


def test_administrative_endpoints():
    code, body, _ = request_json("/api/administrative/state")
    assert code == 200
    assert body["total_assembly_constituencies"] == 40
    assert body["boundary_available"] is False

    code, body, _ = request_json("/api/administrative/districts?scheme=electoral")
    assert code == 200
    assert body["count"] == 3  # North Goa, South Goa, Kushavati

    code, body, _ = request_json("/api/administrative/districts?scheme=elections")
    assert code == 200
    assert body["count"] == 2  # North Goa, South Goa

    code, body, _ = request_json("/api/administrative/constituencies?limit=40")
    assert code == 200
    assert body["pagination"]["total"] == 40
    by_no = {c["ac_no"]: c for c in body["data"]}
    assert by_no[13]["ac_name"] == "St. Cruz"
    assert by_no[14]["ac_name"] == "St. Andre"

    code, body, _ = request_json("/api/administrative/municipalities")
    assert code == 200
    assert body["pagination"]["total"] == 14
    assert all(m["ac_mapping_available"] for m in body["data"])

    code, body, _ = request_json("/api/administrative/municipalities?district=Kushavati")
    assert code == 200
    assert {m["body_short"] for m in body["data"]} == {"Canacona", "Curchorem-Cacora", "Quepem", "Sanguem"}


def test_electoral_endpoints():
    code, body, _ = request_json("/api/electoral/summary")
    assert code == 200
    assert body["total_electors"] == 1091047
    assert body["total_booths"] == 1731

    code, body, _ = request_json("/api/electoral/booths?ac_no=11&limit=10")
    assert code == 200
    assert body["pagination"]["total"] > 0
    assert body["data"][0]["coordinates_available"] is False

    code, body, _ = request_json("/api/electoral/booths/11-1")
    assert code == 200
    assert body["booth_id"] == "11-1"

    code, _, _ = request_json("/api/electoral/booths/bad_id")
    assert code == 400

    code, body, _ = request_json("/api/electoral/gender-distribution?group_by=district")
    assert code == 200
    assert len(body["data"]) == 3

    code, body, _ = request_json("/api/electoral/age-distribution?group_by=state")
    assert code == 200
    assert body["data"][0]["anomalies"]["under_18"] == 17
    assert body["data"][0]["anomalies"]["missing_or_null"] == 1567
    assert body["data"][0]["anomalies"]["over_105"] == 81

    # New voters must honestly report 501 unavailable
    code, body, _ = request_json("/api/electoral/new-voters")
    assert code == 501
    assert body["status"] == "unavailable"


def test_elections_endpoints():
    code, body, _ = request_json("/api/elections")
    assert code == 200
    assert len(body["tiers"]) == 5

    code, body, _ = request_json("/api/elections/years")
    assert code == 200
    assert "assembly" in body["years_by_tier"]

    code, body, _ = request_json("/api/elections/results?election_type=assembly&year=2022&limit=10")
    assert code == 200
    assert body["pagination"]["total"] == 40

    # Kushavati district narrows assembly results to ACs 36-40 and municipal to Kushavati talukas
    code, body, _ = request_json("/api/elections/results?election_type=assembly&year=2022&district=Kushavati")
    assert code == 200
    assert body["pagination"]["total"] == 5
    assert {r["ac_no"] for r in body["data"]} == {36, 37, 38, 39, 40}

    # Verify 2021 Municipal turnout now covers all 197 contested general wards (1 was unopposed; previously 11 were missing)
    code, body, _ = request_json("/api/elections/turnout?election_type=municipal&year=2021")
    assert code == 200
    assert body["yearly_summary"][0]["races_with_turnout"] == 197

    code, body, _ = request_json("/api/elections/constituency/11?election_type=assembly")
    assert code == 200
    assert body["parliament_2024_ac_segment_lead"] is not None

    code, body, _ = request_json("/api/elections/booth/11-1")
    assert code == 501
    assert body["status"] == "unavailable"

    code, body, _ = request_json("/api/elections/victory-margins?election_type=assembly&year=2022")
    assert code == 200
    assert body["summary"]["count"] == 40

    code, body, _ = request_json("/api/elections/turnout?election_type=parliament")
    assert code == 200
    assert len(body["yearly_summary"]) == 4

    code, body, _ = request_json("/api/elections/electoral-size?election_type=assembly")
    assert code == 200
    assert body["current_2026_electoral_roll"]["total_booths"] == 1731


def test_infrastructure_unavailable():
    for path in ("/api/infrastructure/roads", "/api/infrastructure/hospitals", "/api/infrastructure/police-stations"):
        code, body, _ = request_json(path)
        assert code == 501
        assert body["status"] == "unavailable"
        assert len(body["required_external_sources"]) >= 1


def test_analysis_and_privacy():
    code, body, _ = request_json("/api/analysis/households?ac_no=11&limit=5")
    assert code == 200
    assert body["privacy_mode"] == "de-identified"
    assert "unassigned_or_placeholder_voters" in body["summary"]
    assert len(body["data"]) == 5
    first = body["data"][0]
    assert "house_number" not in first
    assert "member_epics" not in first

    hh_id = first["household_id"]
    code, detail, _ = request_json(f"/api/analysis/households/{hh_id}/summary")
    assert code == 200
    assert detail["family_tree"]["identifiable_tree_exposed"] is False
    assert detail["family_tree"]["deidentified_graph_exposed"] is True
    assert "graph_completeness_pct" in detail["family_tree"]
    assert isinstance(detail["family_tree"]["nodes"], list)
    assert isinstance(detail["family_tree"]["edges"], list)
    assert "house_number" not in detail

    code, body, _ = request_json("/api/analysis/historical-turnout?election_type=assembly")
    assert code == 200
    assert len(body["yearly_trends"]) == 3  # 2012, 2017, 2022 post-2008

    code, body, _ = request_json("/api/analysis/electoral-size-trends?election_type=assembly")
    assert code == 200
    assert len(body["trends"]) == 3

    code, body, _ = request_json("/api/analysis/victory-margins?election_type=assembly")
    assert code == 200
    assert len(body["trends"]) == 3

    code, body, _ = request_json("/api/analysis/constituency-comparison?ac_nos=1,11")
    assert code == 200
    assert body["count"] == 2


def test_map_summaries():
    code, body, _ = request_json("/api/maps/booth-summary?ac_no=11&limit=10")
    assert code == 200
    assert body["geospatial_status"]["coordinates_available"] is False
    assert body["pagination"]["total"] > 0
    assert "clean_households_count" in body["data"][0]

    code, body, ms = request_json("/api/maps/constituency-summary")
    assert code == 200
    assert body["count"] == 40
    assert body["data"][0]["historical_elections_summary"]["lok_sabha_2024_segment_lead"]["margin_votes"] is not None
    assert body["geospatial_status"]["boundary_available"] is False
    # Second cached call should be very fast
    code2, _, ms2 = request_json("/api/maps/constituency-summary")
    assert code2 == 200
    assert ms2 < 500


def test_public_homepage_is_public_and_aggregate_only():
    for path in ("/", "/home", "/home/"):
        req = urllib.request.Request(f"{BASE_URL}{path}")
        with urllib.request.urlopen(req, timeout=10) as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
            assert "Goa Election Atlas" in html
            assert "No voter-level data on this page." in html

    for asset in ("/home/assets/styles.css", "/home/assets/app.js", "/home/assets/data.json"):
        req_a = urllib.request.Request(f"{BASE_URL}{asset}")
        with urllib.request.urlopen(req_a, timeout=10) as resp:
            assert resp.status == 200

    code, data, _ = request_json("/home/assets/data.json", api_key=None)
    assert code == 200
    assert data["headline"]["total_electors"] == 1091047
    assert data["headline"]["polling_parts"] == 1731
    assert data["headline"]["assembly_constituencies"] == 40
    assert len(data["constituencies"]) == 40
    assert data["forecast"]["simulations"] == 20000
    assert data["forecast"]["seed"] == 2027
    assert "aggregate counts only" in data["meta"]["privacy"]

    raw = json.dumps(data)
    for field in ("epic_number", "voter_name", "relative_name", "member_epics", "house_number"):
        assert f'"{field}"' not in raw


def test_explorer_openapi_and_readiness():
    code, body, _ = request_json("/api/layers/readiness")
    assert code == 200
    assert len(body["layers"]) >= 20

    code, openapi, _ = request_json("/openapi.json", api_key=None)
    assert code == 200
    assert "/api/administrative/state" in openapi["paths"]
    assert "/api/maps/constituency-summary" in openapi["paths"]

    req = urllib.request.Request(f"{BASE_URL}/explorer")
    with urllib.request.urlopen(req, timeout=10) as resp:
        assert resp.status == 200
        html = resp.read().decode("utf-8")
        assert "Goa Database Explorer" in html
        assert "6-Layer Readiness Matrix" not in html
        assert "API Endpoint Tester" not in html
        assert "colBreadcrumb" not in html
        assert "colNote" not in html
        assert "colBadges" not in html

    for asset in ("/explorer/assets/styles.css", "/explorer/assets/app.js"):
        req_a = urllib.request.Request(f"{BASE_URL}{asset}")
        with urllib.request.urlopen(req_a, timeout=10) as resp:
            assert resp.status == 200

    # Invalid input handling checks
    code, _, _ = request_json("/api/electoral/summary?district=NoSuchDistrict")
    assert code == 400
    code, _, _ = request_json("/api/analysis/households/not-an-objectid/summary")
    assert code == 400
    code, _, _ = request_json("/api/analysis/constituency-comparison?ac_nos=99")
    assert code == 400
