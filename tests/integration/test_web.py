import json
import re
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from naturematch.service.api.app import WEB_DIR, app

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def c(monkeypatch):
    monkeypatch.delenv("NM_INFLUX_URL", raising=False)   # in-memory store, as in test_api
    with TestClient(app) as client:
        yield client


def activity_ids() -> set[str]:
    return set(yaml.safe_load((ROOT / "config" / "activity_profiles.yaml").read_text()))


def test_index_and_assets_are_served(c):
    r = c.get("/index.html")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "Find your green space" in r.text
    for path in ("/style.css", "/common.js", "/app.js", "/feedback.html", "/feedback.js",
                 "/login.html", "/login.js", "/auth.js"):
        assert c.get(path).status_code == 200, path


def test_api_routes_still_take_precedence(c):
    assert c.get("/health").json() == {"status": "ok"}
    assert c.get("/openapi.json").status_code == 200
    assert "SwaggerUIBundle" in c.get("/").text     # / is the API's Swagger page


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


def test_visitor_pages_require_login_and_login_page_does_not():
    # Prototype accounts (docs/accounts.md): auth.js in <head> redirects to login.html when
    # there is no session, before the page scripts run.
    for page in ("index.html", "feedback.html"):
        html = (WEB_DIR / page).read_text(encoding="utf-8")
        head = html.split("</head>")[0]
        assert '<script src="auth.js" data-require-login></script>' in head, page
        assert 'id="account"' in html, page
    login = (WEB_DIR / "login.html").read_text(encoding="utf-8")
    assert "data-require-login" not in login
    assert 'type="password"' in login and 'autocomplete="new-password"' in login
    assert "Prototype" in login  # labelled as a prototype, not real security


def test_auth_uses_the_api_and_keeps_no_passwords():
    # Accounts live in the API's SQLite store (docs/accounts.md). The browser keeps only the
    # bearer token and display name, never a password or a password hash.
    js = (WEB_DIR / "auth.js").read_text(encoding="utf-8")
    assert '"/auth/register"' in js and '"/auth/login"' in js and '"/auth/me"' in js
    stored = js.split("function saveSession(")[1].split("}")[0]
    assert "password" not in stored
    assert "nm.accounts.v1" in js  # old local accounts are removed, not migrated


def test_live_page_uses_recommendations_and_keeps_checkins_apart():
    js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert "/recommendations?activity=" in js
    assert "/checkins/summary" in js
    assert "/api/v1/assessments" not in js
    assert "not the people estimate" in js
    assert "not available yet" in js
