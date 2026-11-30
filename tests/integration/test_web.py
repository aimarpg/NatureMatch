import json
import re
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from naturematch.service.api.app import WEB_DIR, app

ROOT = Path(__file__).resolve().parents[2]
c = TestClient(app)


def activity_ids() -> set[str]:
    return set(yaml.safe_load((ROOT / "config" / "activity_profiles.yaml").read_text()))


def test_index_and_assets_are_served():
    r = c.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "Find your green space" in r.text
    for path in ("/style.css", "/common.js", "/app.js", "/feedback.html", "/feedback.js"):
        assert c.get(path).status_code == 200, path


def test_api_routes_still_take_precedence():
    assert c.get("/health").json() == {"status": "ok"}
    assert c.get("/openapi.json").status_code == 200


def test_web_activities_match_profiles():
    expected = activity_ids()
    common = (WEB_DIR / "common.js").read_text(encoding="utf-8")
    assert set(re.findall(r"^\s{4}(\w+): \{ label:", common, re.M)) == expected
    index = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert set(re.findall(r'data-activity="(\w+)"', index)) == expected
    feedback = (WEB_DIR / "feedback.html").read_text(encoding="utf-8")
    assert set(re.findall(r'name="activity" value="(\w+)"', feedback)) == expected


def test_demo_data_is_labelled_and_complete():
    data = json.loads((WEB_DIR / "demo" / "demo-data.json").read_text(encoding="utf-8"))
    assert "SIMULATED" in data["_note"]
    expected = activity_ids()
    for place in data["places"]:
        assert set(place["scores"]) == expected, place["place_id"]
        assert set(place["reasons"]) == expected, place["place_id"]
        for m in place["measurements"]:
            assert m["quality"] in {"simulated", "stale", "missing"}
            if m["quality"] == "missing":
                assert m["value"] is None  # missing must not become zero
    examples = [p for p in data["places"] if p["place_id"] != "NM-01"]
    assert all(p["example"] for p in examples)
