import math
from datetime import datetime

import pytest

pytestmark = pytest.mark.anyio

FIXTURE = {"home": "Fairhaven FC", "away": "Lakeside Rangers"}


async def test_health_is_public(client, goal_model):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "model_version": goal_model.version, "trained_through": goal_model.trained_through}


async def test_teams(client):
    teams = (await client.get("/teams")).json()
    assert len(teams) == 20 and "Fairhaven FC" in teams and teams == sorted(teams)


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}, {"X-API-Key": "dev-key"}])
async def test_predictions_need_a_valid_key(client, headers):
    """No key, a wrong key, and the published development key (not configured here) are all refused."""
    r = await client.post("/predictions", json=FIXTURE, headers=headers)
    assert r.status_code == 401
    assert (await client.get("/predictions/log", headers=headers)).status_code == 401


async def test_prediction(client, auth, goal_model):
    r = await client.post("/predictions", json=FIXTURE, headers=auth)
    assert r.status_code == 200
    body = r.json()
    probs = body["probabilities"]
    assert math.isclose(probs["home"] + probs["draw"] + probs["away"], 1, abs_tol=1e-3)
    assert body["model_version"] == goal_model.version
    assert math.isclose(body["fair_odds"]["home"], 1 / probs["home"], rel_tol=0.01)
    assert r.headers["X-Request-ID"]


async def test_get_does_not_predict_or_write(client, auth):
    """Predicting writes to the log, so it's a POST; a GET (which caches and prefetchers repeat) is refused."""
    r = await client.get("/predictions", params=FIXTURE, headers=auth)
    assert r.status_code == 405
    assert (await client.get("/predictions/log", headers=auth)).json() == []


async def test_home_advantage(client, auth):
    """The same two teams: each is more likely to win at home."""
    a = (await client.post("/predictions", json={"home": "Ashford City", "away": "Bramley Rovers"}, headers=auth)).json()
    b = (await client.post("/predictions", json={"home": "Bramley Rovers", "away": "Ashford City"}, headers=auth)).json()
    assert a["probabilities"]["home"] > b["probabilities"]["away"]
    assert b["probabilities"]["home"] > a["probabilities"]["away"]


async def test_unknown_team(client, auth):
    r = await client.post("/predictions", json={"home": "Fairhaven FC", "away": "Real Madrid"}, headers=auth)
    assert r.status_code == 404 and "Real Madrid" in r.json()["detail"]


async def test_invalid_fixtures(client, auth):
    for body in [{"home": "Fairhaven FC", "away": "Fairhaven FC"}, {"home": "Fairhaven FC"}, {"home": "", "away": "x"}]:
        assert (await client.post("/predictions", json=body, headers=auth)).status_code == 422, body


async def test_single_prediction_is_logged(client, auth):
    await client.post("/predictions", json=FIXTURE, headers=auth)
    log = (await client.get("/predictions/log", headers=auth)).json()
    assert [(e["home"], e["away"]) for e in log] == [("Fairhaven FC", "Lakeside Rangers")]
    created = datetime.fromisoformat(log[0]["created_at"])
    assert created.utcoffset() is not None and created.utcoffset().total_seconds() == 0   # UTC, with its offset


async def test_batch_and_log(client, auth):
    fixtures = [{"home": "Ashford City", "away": "Bramley Rovers"}, {"home": "Oakvale Rovers", "away": "Kingsport United"}]
    r = await client.post("/predictions/batch", json={"fixtures": fixtures}, headers=auth)
    assert r.status_code == 200 and [p["home"] for p in r.json()] == ["Ashford City", "Oakvale Rovers"]

    log = (await client.get("/predictions/log", headers=auth)).json()
    assert [entry["home"] for entry in log] == ["Oakvale Rovers", "Ashford City"]      # newest first


async def test_log_shows_only_the_callers_predictions(client, auth, other_auth):
    await client.post("/predictions", json={"home": "Ashford City", "away": "Bramley Rovers"}, headers=auth)
    await client.post("/predictions", json={"home": "Oakvale Rovers", "away": "Kingsport United"}, headers=other_auth)
    await client.post("/predictions", json=FIXTURE, headers=auth)

    mine = (await client.get("/predictions/log", headers=auth)).json()
    theirs = (await client.get("/predictions/log", headers=other_auth)).json()
    assert [e["home"] for e in mine] == ["Fairhaven FC", "Ashford City"]
    assert [e["home"] for e in theirs] == ["Oakvale Rovers"]
    assert (await client.get("/predictions/log", params={"limit": 1}, headers=auth)).json()[0]["home"] == "Fairhaven FC"


async def test_batch_limits(client, auth):
    too_many = [{"home": "Ashford City", "away": "Bramley Rovers"}] * 6                # test settings allow 5
    assert (await client.post("/predictions/batch", json={"fixtures": too_many}, headers=auth)).status_code == 422
    assert (await client.post("/predictions/batch", json={"fixtures": []}, headers=auth)).status_code == 422
    same = [{"home": "Ashford City", "away": "Ashford City"}]
    assert (await client.post("/predictions/batch", json={"fixtures": same}, headers=auth)).status_code == 422


async def test_each_test_gets_a_fresh_database(client, auth):
    assert (await client.get("/predictions/log", headers=auth)).json() == []
