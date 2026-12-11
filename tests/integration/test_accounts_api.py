"""Accounts, NFC visit links and check-in counts through the API (in-memory SQLite and
storage, simulated check-ins). No phone, reader or InfluxDB involved."""
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from naturematch.common.models import CheckinEvent, Quality
from naturematch.service.accounts import AccountStore
from naturematch.service.api.app import app
from naturematch.service.checkin_summary import summarize

S1, S2, S3 = "a1" * 8, "b2" * 8, "c3" * 8


@pytest.fixture
def c(monkeypatch):
    monkeypatch.delenv("NM_INFLUX_URL", raising=False)
    monkeypatch.delenv("NM_ACCOUNTS_DB", raising=False)
    monkeypatch.setenv("NM_PASSWORD_ITERATIONS", "1000")     # fast tests; production 600 000
    with TestClient(app) as client:
        yield client


def signup(c, email="ana@example.com", name="Ana", password="longpassword1"):
    r = c.post("/auth/register", json={"name": name, "email": email, "password": password})
    assert r.status_code == 201, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def event(i, session, kind="in", minutes_ago=10.0, activity="relaxing"):
    return CheckinEvent(id=f"e{i}", station_id="NM-01", session=session, activity=activity,
                        event=kind, ts=datetime.now(UTC) - timedelta(minutes=minutes_ago),
                        quality=Quality.SIMULATED).model_dump(mode="json")


def test_register_login_me_logout(c):
    auth = signup(c, email="  Ana@Example.COM ")
    assert c.get("/auth/me", headers=auth).json() == {"name": "Ana", "email": "ana@example.com"}
    r = c.post("/auth/login", json={"email": "ANA@example.com", "password": "longpassword1"})
    assert r.status_code == 200 and r.json()["account"]["name"] == "Ana"
    assert c.post("/auth/logout", headers=auth).status_code == 204
    assert c.get("/auth/me", headers=auth).status_code == 401
    assert c.get("/auth/me").status_code == 401


def test_registration_errors_use_the_shared_messages(c):
    r = c.post("/auth/register", json={"name": " ", "email": "bad", "password": "short"})
    assert r.status_code == 422
    assert r.json()["errors"] == {
        "name": "Enter your name.",
        "email": "Enter a valid email address.",
        "password": "Use at least 8 characters.",
    }
    signup(c)
    r = c.post("/auth/register", json={"name": "B", "email": "ana@example.com",
                                       "password": "otherpassword"})
    assert r.status_code == 409 and "already an account" in r.json()["errors"]["email"]


def test_wrong_password_and_unknown_email_look_the_same(c):
    signup(c)
    wrong = c.post("/auth/login", json={"email": "ana@example.com", "password": "nopenopenope"})
    unknown = c.post("/auth/login", json={"email": "who@example.com", "password": "nopenopenope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Email or password is incorrect."}


def test_passwords_and_tokens_are_not_stored_in_plain_text():
    store = AccountStore(iterations=1000)
    user, token = store.register("Ana", "ana@example.com", "longpassword1")
    dump = "\n".join(store._db.iterdump())
    assert "longpassword1" not in dump and token not in dump
    assert store.user_for_token(token) == user


def test_people_are_counted_once_and_identities_stay_private(c):
    ana, ben = signup(c), signup(c, email="ben@example.com", name="Ben")
    assert c.post("/me/visits", json={"session": S1}, headers=ana).status_code == 201
    assert c.post("/me/visits", json={"session": S1}, headers=ana).status_code == 200  # again
    assert c.post("/me/visits", json={"session": S2}, headers=ana).status_code == 201
    assert c.post("/me/visits", json={"session": S3}, headers=ben).status_code == 201
    assert c.post("/me/visits", json={"session": S3}, headers=ana).status_code == 409   # not hers
    c.post("/checkins", json=[
        event(1, S1, minutes_ago=120), event(2, S1, "out", minutes_ago=90),   # Ana, visit 1
        event(3, S2, minutes_ago=30, activity="exercising"),  # Ana, visit 2, still inside
        event(4, S3, minutes_ago=20),                                           # Ben, inside
        event(5, "d4" * 8, minutes_ago=5),                                      # no account
    ])
    summary = c.get("/stations/NM-01/checkins/summary").json()
    assert summary["visits"] == 4 and summary["people"] == 2 and summary["unlinked_visits"] == 1
    assert summary["checked_in_now"] == 3 and summary["people_total"] == 2
    assert summary["by_activity"] == {"relaxing": 3, "exercising": 1}
    assert "ana" not in str(summary).lower() and S1 not in str(summary)
    assert "Not an occupancy estimate" in summary["note"]
    assert c.get("/stations/NM-01/crossings").json() == []

    mine = c.get("/me/visits", params={"station_id": "NM-01"}, headers=ana).json()
    assert {e["session"] for e in mine} == {S1, S2}


def test_deleting_an_account_makes_its_visits_anonymous(c):
    ana = signup(c)
    c.post("/me/visits", json={"session": S1}, headers=ana)
    c.post("/checkins", json=[event(1, S1)])
    assert c.get("/stations/NM-01/checkins/summary").json()["people"] == 1
    assert c.delete("/auth/me", headers=ana).status_code == 204
    after = c.get("/stations/NM-01/checkins/summary").json()
    assert after["people"] == 0 and after["visits"] == 1 and after["unlinked_visits"] == 1
    assert c.post("/auth/login", json={"email": "ana@example.com",
                                       "password": "longpassword1"}).status_code == 401


def test_link_rejects_anything_but_a_visit_session(c):
    ana = signup(c)
    for bad in ("", "12345", "zz" * 8, "a1" * 9):
        assert c.post("/me/visits", json={"session": bad}, headers=ana).status_code == 422
    assert c.post("/me/visits", json={"session": S1}).status_code == 401


def test_summary_expires_old_entries_and_respects_the_window():
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)

    def ev(i, kind, hours_ago, session):
        return CheckinEvent(id=str(i), station_id="NM-01", session=session, activity="relaxing",
                            event=kind, ts=now - timedelta(hours=hours_ago))

    checkins = [ev(1, "in", 30, S1), ev(2, "in", 5, S2), ev(3, "in", 1, S3)]
    summary = summarize("NM-01", checkins, {S1: "u1", S3: "u1"}, now)
    assert summary.visits == 2 and summary.people == 1 and summary.people_total == 1
    assert summary.checked_in_now == 1                  # S2 entered 5 h ago: past the 4 h expiry


def test_accounts_survive_a_restart(tmp_path):
    path = tmp_path / "accounts.sqlite3"
    first = AccountStore(path, iterations=1000)
    first.register("Ana", "ana@example.com", "longpassword1")
    first.close()
    second = AccountStore(path, iterations=1000)
    assert second.login("ana@example.com", "longpassword1")[0].name == "Ana"


def test_summary_matches_taps_with_entrance_crossings(c):
    now = datetime.now(UTC)
    c.post("/checkins", json=[event(1, S1, minutes_ago=2, activity="socialising")])
    crossing = {"id": "x1", "station_id": "NM-01", "direction": "in",
                "ts": (now - timedelta(minutes=2) + timedelta(seconds=5)).isoformat()}
    assert c.post("/batches", json={"events": [crossing]}).status_code < 300
    body = c.get("/stations/NM-01/checkins/summary").json()
    assert body["with_activity_inside"] == 1
    assert body["with_activity_by_activity"] == {"socialising": 1}
    assert body["match_window_s"] == 20
    assert "session" not in str(body)            # totals only
