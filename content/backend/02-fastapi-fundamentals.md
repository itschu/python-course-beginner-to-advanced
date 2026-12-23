---
title: FastAPI fundamentals
summary: Path and query parameters with type checking, request bodies, status codes, raising HTTP errors, organising routes with APIRouter, and the interactive documentation FastAPI generates for free.
minutes: 50
kind: lesson
---

FastAPI's big idea: describe your inputs with ordinary Python type hints, and it parses, validates, converts and documents them for you. This lesson builds a small read-only API over the course's match data, one feature at a time.

Every cell creates an app and then calls it with an `httpx.AsyncClient`. The helper pattern is always the same:

```python static
async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    response = await client.get("/some/path", params={"key": "value"})
```

## Path parameters

Parts of the path in braces become function arguments. The type hint is enforced: `/teams/abc` can't reach a function expecting an `int`.

```python
import httpx
import pandas as pd
from fastapi import FastAPI

matches = pd.read_csv("data/matches.csv")
TEAMS = sorted(matches["HomeTeam"].unique())

app = FastAPI()

@app.get("/teams")
async def list_teams():
    return [{"id": i, "name": name} for i, name in enumerate(TEAMS)]

@app.get("/teams/{team_id}")
async def get_team(team_id: int):
    return {"id": team_id, "name": TEAMS[team_id]}

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    print((await client.get("/teams")).json()[:3])
    print((await client.get("/teams/5")).json())
    bad = await client.get("/teams/abc")
    print(bad.status_code, bad.json()["detail"][0]["msg"])
```

FastAPI rejected `"abc"` with a **422** and a clear message, before your function ever ran. But try `/teams/99`: it raises an `IndexError` inside the function. On a real server the client gets **500 Internal Server Error**; in this course's runner, httpx's in-memory transport passes the exception straight through, so you see the `IndexError` traceback instead. `/teams/-1` is worse: Python's negative indexing quietly returns the *last* team, a wrong answer with a 200. Handling both properly is next.

## Raising HTTP errors

Raise `HTTPException` to return an error status with a message:

```python
import httpx
import pandas as pd
from fastapi import FastAPI, HTTPException

matches = pd.read_csv("data/matches.csv")
TEAMS = sorted(matches["HomeTeam"].unique())
app = FastAPI()

@app.get("/teams/{team_id}")
async def get_team(team_id: int):
    if not 0 <= team_id < len(TEAMS):          # also rules out negative ids
        raise HTTPException(status_code=404, detail=f"No team with id {team_id}")
    return {"id": team_id, "name": TEAMS[team_id]}

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    for path in ["/teams/5", "/teams/99", "/teams/-1"]:
        r = await client.get(path)
        print(path, r.status_code, r.json())
```

## Query parameters

Function parameters that aren't in the path become **query parameters**. Give them a default to make them optional. `Query(...)` adds constraints, which are validated and documented:

```python
from typing import Literal

import httpx
import pandas as pd
from fastapi import FastAPI, Query

matches = pd.read_csv("data/matches.csv")
app = FastAPI()

@app.get("/matches")
async def list_matches(
    season: str | None = None,
    team: str | None = None,
    result: Literal["H", "D", "A"] | None = None,
    limit: int = Query(10, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    rows = matches
    if season:
        rows = rows[rows["Season"] == season]
    if team:
        rows = rows[(rows["HomeTeam"] == team) | (rows["AwayTeam"] == team)]
    if result:
        rows = rows[rows["FTR"] == result]
    page = rows.iloc[offset:offset + limit]
    return {"total": len(rows), "matches": page[["Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG"]].to_dict(orient="records")}

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    r = await client.get("/matches", params={"season": "2024-25", "team": "Fairhaven FC", "result": "A", "limit": 3})
    print(r.json())
    print((await client.get("/matches", params={"limit": 500})).status_code)     # le=100 -> 422
    print((await client.get("/matches", params={"result": "X"})).status_code)     # not H/D/A -> 422
```

- `limit` and `offset` implement **pagination**: never return an unbounded list from an API.
- `Literal["H", "D", "A"]` restricts a parameter to a fixed set of values.
- Returning the `total` alongside the page lets a client know how many pages there are.

## Request bodies

For `POST`, `PUT` and `PATCH`, data usually arrives as a JSON **body**. Describe its shape with a **Pydantic model** (next lesson covers Pydantic in depth), and FastAPI parses and validates it:

```python
import httpx
from fastapi import FastAPI
from pydantic import BaseModel

class OddsIn(BaseModel):
    home: float
    draw: float
    away: float

app = FastAPI()

@app.post("/odds/fair")
async def fair_probabilities(odds: OddsIn):
    implied = [1 / odds.home, 1 / odds.draw, 1 / odds.away]
    total = sum(implied)
    return {"margin": round(total - 1, 4), "fair": {k: round(p / total, 4) for k, p in zip("HDA", implied)}}

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    r = await client.post("/odds/fair", json={"home": 2.10, "draw": 3.40, "away": 3.60})
    print(r.status_code, r.json())
    r = await client.post("/odds/fair", json={"home": 2.10, "draw": "lots"})
    print(r.status_code, [(e["loc"], e["msg"]) for e in r.json()["detail"]])
```

The invalid request gets a 422 listing **every** problem: `draw` isn't a number and `away` is missing. Your function only ever sees valid data.

## Status codes for success

By default, successful responses are `200 OK`. Creating something should return **201 Created**; deleting usually returns **204 No Content**:

```python
import itertools

import httpx
from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel

class Note(BaseModel):
    text: str

app = FastAPI()
notes: dict[int, str] = {}
next_id = itertools.count(1)          # 1, 2, 3, ... never reused, even after a delete

@app.post("/notes", status_code=status.HTTP_201_CREATED)
async def create_note(note: Note):
    note_id = next(next_id)
    notes[note_id] = note.text
    return {"id": note_id, "text": note.text}

@app.delete("/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_note(note_id: int):
    if note_id not in notes:
        raise HTTPException(status_code=404, detail="Note not found")
    del notes[note_id]

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    created = await client.post("/notes", json={"text": "Back Fairhaven at 3.40+"})
    print(created.status_code, created.json())
    print((await client.delete("/notes/1")).status_code)
    print((await client.delete("/notes/1")).status_code)
    print((await client.post("/notes", json={"text": "Check the team news"})).json())   # id 2, not 1 again
```

Why a counter rather than `len(notes) + 1`? Create notes 1 and 2, delete note 1, and `len(notes) + 1` is 2 again: the next note silently **overwrites** note 2. Ids must never be reused, because clients keep them (in bookmarks, other records, logs). A database hands out ids the same way, from a sequence that only goes up.

## Changing part of a resource: PATCH

`PUT` replaces a whole resource; `PATCH` changes only the fields the client sends. The trap is telling "the client didn't send this field" apart from "the client sent `null`". Give the patch model all-optional fields, and use `model_dump(exclude_unset=True)`, which keeps only the fields that were actually in the request:

```python
import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, ValidationError

class Team(BaseModel):
    name: str = Field(min_length=1)
    stadium: str = Field(min_length=1)
    nickname: str | None = None

class TeamPatch(BaseModel):              # every field optional: send only what changes
    name: str | None = None
    stadium: str | None = None
    nickname: str | None = None

teams = {7: Team(name="Fairhaven FC", stadium="Harbour Road", nickname="The Gulls")}
app = FastAPI()

@app.patch("/teams/{team_id}")
async def update_team(team_id: int, patch: TeamPatch):
    if team_id not in teams:
        raise HTTPException(status_code=404, detail="No such team")
    changes = patch.model_dump(exclude_unset=True)
    try:                                 # re-validate the merged result, so name can't become null
        teams[team_id] = Team.model_validate({**teams[team_id].model_dump(), **changes})
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=[err["msg"] for err in e.errors()])
    return teams[team_id]

print(TeamPatch(stadium="New Park").model_dump())                       # what you'd apply without exclude_unset
print(TeamPatch(stadium="New Park").model_dump(exclude_unset=True))     # what the client actually asked for

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    print((await client.patch("/teams/7", json={"stadium": "New Park"})).json())
    print((await client.patch("/teams/7", json={"nickname": None})).json())          # null clears an optional field
    r = await client.patch("/teams/7", json={"name": None})                          # but not a required one
    print(r.status_code, r.json())
```

Without `exclude_unset`, the first request would have wiped the name and nickname. Merging and then validating the whole object again keeps the rules of the full model (a team must have a name) without repeating them in the patch model.

## Pagination with cursors

`limit` and `offset` are easy, but they have two problems. The database still produces every skipped row, so deep pages get slower; and if new items arrive while a client is paging through a newest-first list, everything shifts down and the client sees some items twice. A **cursor** says "continue after this item" instead:

```python
import httpx
from fastapi import FastAPI, Query

NOTES = [{"id": i, "text": f"note {i}"} for i in range(1, 8)]          # newest = highest id
app = FastAPI()

@app.get("/v1/notes")
async def by_offset(limit: int = Query(3, ge=1, le=100), offset: int = Query(0, ge=0)):
    newest_first = sorted(NOTES, key=lambda n: n["id"], reverse=True)
    return {"items": newest_first[offset:offset + limit]}

@app.get("/v2/notes")
async def by_cursor(limit: int = Query(3, ge=1, le=100), before: int | None = None):
    newest_first = sorted(NOTES, key=lambda n: n["id"], reverse=True)
    items = [n for n in newest_first if before is None or n["id"] < before][:limit]
    return {"items": items, "next_cursor": items[-1]["id"] if len(items) == limit else None}

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    page1 = (await client.get("/v1/notes")).json()["items"]
    cursor_page1 = (await client.get("/v2/notes")).json()
    NOTES.append({"id": 8, "text": "note 8"})                          # a new note arrives
    page2 = (await client.get("/v1/notes", params={"offset": 3})).json()["items"]
    cursor_page2 = (await client.get("/v2/notes", params={"before": cursor_page1["next_cursor"]})).json()["items"]
print("offset:", [n["id"] for n in page1], [n["id"] for n in page2])
print("cursor:", [n["id"] for n in cursor_page1["items"]], [n["id"] for n in cursor_page2])
```

With offsets, note 5 appeared on both pages; with the cursor, every note appears once. Real APIs make the cursor an opaque string, so they can change what's inside it, and sort by a unique key. [Query performance and migrations](/learn/backend/query-performance-and-migrations) shows the database side, where cursors also keep deep pages fast.

## One error format for the whole API

Out of the box, FastAPI's errors come in two shapes: `{"detail": "..."}` for an `HTTPException` and a list of validation problems for a 422. Clients are easier to write when every error has the same shape. **RFC 9457, "Problem Details for HTTP APIs"**, standardises one: a JSON object with `type`, `title`, `status` and `detail`, sent as `application/problem+json`, with room for extra fields. Exception handlers convert every error in one place:

```python
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

app = FastAPI()

def problem(status: int, title: str, detail: str, **extra) -> JSONResponse:
    body = {"type": "about:blank", "title": title, "status": status, "detail": detail, **extra}
    return JSONResponse(status_code=status, content=body, media_type="application/problem+json")

@app.exception_handler(StarletteHTTPException)       # Starlette's class also catches 404s for unknown URLs
async def http_error(request: Request, exc: StarletteHTTPException):
    response = problem(exc.status_code, {404: "Not Found", 409: "Conflict"}.get(exc.status_code, "Error"), str(exc.detail))
    response.headers.update(exc.headers or {})
    return response

@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    errors = [{"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()]
    return problem(422, "Invalid request", f"{len(errors)} field(s) failed validation", errors=errors)

class Booking(BaseModel):
    room: int
    nights: int

@app.post("/bookings")
async def book(booking: Booking):
    raise HTTPException(status_code=409, detail=f"Room {booking.room} is already booked")

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    for r in [await client.post("/bookings", json={"room": 12, "nights": 2}),
              await client.post("/bookings", json={"room": "twelve"}),
              await client.get("/no-such-page")]:
        print(r.status_code, r.headers["content-type"], r.json())
```

Never put stack traces, SQL or internal ids in error messages: they help attackers more than users. Log the details on the server with a request id, and return the id instead.

**Versioning.** Clients you don't control will keep calling your API as it was. Adding fields and endpoints is safe; removing or renaming them, or changing their meaning, breaks clients. Make breaking changes in a new version (a path prefix such as `/v2`, done with `APIRouter(prefix="/v2")`), keep the old one running for a published period, and tell clients it's going (a `Deprecation` or `Sunset` response header, and an email).

## Organising routes with APIRouter

A real API has dozens of endpoints. Group related ones in an `APIRouter` (typically one module per resource) and include them in the app with a prefix:

```python
import httpx
from fastapi import APIRouter, FastAPI

teams = APIRouter(prefix="/teams", tags=["teams"])
odds = APIRouter(prefix="/odds", tags=["odds"])

@teams.get("")
async def list_teams():
    return ["Ashford City", "Bramley Rovers"]

@odds.get("/implied")
async def implied(odds: float):
    return {"implied_probability": round(1 / odds, 4)}

app = FastAPI(title="Match API", version="1.0")
app.include_router(teams)
app.include_router(odds)

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    print((await client.get("/teams")).json())
    print((await client.get("/odds/implied", params={"odds": 4})).json())
```

In a project, `teams` would live in `routers/teams.py` and `main.py` would just create the app and include the routers. The companion project in `backend/` is laid out this way.

## Free documentation

From your type hints, FastAPI generates an **OpenAPI** description of the whole API. On a running server it serves interactive documentation at `/docs` (where you can try every endpoint) and `/redoc`. The raw description is at `/openapi.json`:

```python
import httpx
from fastapi import FastAPI, Query

app = FastAPI(title="Match API", version="1.0")

@app.get("/matches", summary="List matches", tags=["matches"])
async def list_matches(season: str | None = None, limit: int = Query(10, ge=1, le=100)):
    """Matches, optionally filtered by season, newest first."""
    return []

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    spec = (await client.get("/openapi.json")).json()
operation = spec["paths"]["/matches"]["get"]
print(spec["info"])
print(operation["summary"], "-", operation["description"])
for p in operation["parameters"]:
    print(" ", p["name"], p["in"], p["schema"])
```

Client code generators and API tools read this description, so good type hints and docstrings pay off well beyond your own code.

## Practice

:::exercise fa-teams Team lookup with errors
Create `app` with `GET /teams/{name}`, using the provided `TEAMS` dict. Return `{"name": name, "stadium": ...}` for a known team, and a **404** with detail `"Unknown team"` otherwise.

@@starter
from fastapi import FastAPI, HTTPException

TEAMS = {"Fairhaven FC": "Harbour Road", "Lakeside Rangers": "The Boathouse", "Ashford City": "Mill Lane"}
app = FastAPI()

@@solution
from fastapi import FastAPI, HTTPException

TEAMS = {"Fairhaven FC": "Harbour Road", "Lakeside Rangers": "The Boathouse", "Ashford City": "Mill Lane"}
app = FastAPI()

@app.get("/teams/{name}")
async def get_team(name: str):
    if name not in TEAMS:
        raise HTTPException(status_code=404, detail="Unknown team")
    return {"name": name, "stadium": TEAMS[name]}

@@tests
import httpx

async def test_known_team():
    """Returns the stadium"""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r = await client.get("/teams/Fairhaven FC")
        assert r.status_code == 200 and r.json() == {"name": "Fairhaven FC", "stadium": "Harbour Road"}

async def test_unknown_team():
    """404 with the right detail"""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r = await client.get("/teams/Real Madrid")
        assert r.status_code == 404 and r.json() == {"detail": "Unknown team"}
:::

:::exercise fa-paginate Filtering and pagination
Create `app` with `GET /matches` over the provided `MATCHES` list. Query parameters: optional `team` (keep matches where it's the home or away team), `limit` (default 5, between 1 and 50) and `offset` (default 0, at least 0). Return `{"total": <matches after filtering>, "items": <the requested page>}`.

@@starter
from fastapi import FastAPI, Query

MATCHES = [{"home": h, "away": a, "goals": g} for h, a, g in [
    ("Ashford", "Bramley", 3), ("Castleton", "Ashford", 1), ("Bramley", "Dunmore", 2),
    ("Ashford", "Dunmore", 0), ("Dunmore", "Castleton", 4), ("Bramley", "Ashford", 2),
    ("Castleton", "Bramley", 1), ("Dunmore", "Ashford", 3),
]]
app = FastAPI()

@@solution
from fastapi import FastAPI, Query

MATCHES = [{"home": h, "away": a, "goals": g} for h, a, g in [
    ("Ashford", "Bramley", 3), ("Castleton", "Ashford", 1), ("Bramley", "Dunmore", 2),
    ("Ashford", "Dunmore", 0), ("Dunmore", "Castleton", 4), ("Bramley", "Ashford", 2),
    ("Castleton", "Bramley", 1), ("Dunmore", "Ashford", 3),
]]
app = FastAPI()

@app.get("/matches")
async def list_matches(team: str | None = None, limit: int = Query(5, ge=1, le=50), offset: int = Query(0, ge=0)):
    rows = [m for m in MATCHES if team is None or team in (m["home"], m["away"])]
    return {"total": len(rows), "items": rows[offset:offset + limit]}

@@tests
import httpx

async def get(params):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        return await client.get("/matches", params=params)

async def test_default_page():
    """First five, total of all"""
    r = await get({})
    assert r.status_code == 200 and r.json()["total"] == 8 and len(r.json()["items"]) == 5

async def test_filter_and_offset():
    """Ashford played in 5 matches; a second page of 3 has the last 2"""
    body = (await get({"team": "Ashford", "limit": 3, "offset": 3})).json()
    assert body["total"] == 5
    assert body["items"] == [{"home": "Bramley", "away": "Ashford", "goals": 2}, {"home": "Dunmore", "away": "Ashford", "goals": 3}]

async def test_limits_validated():
    """Out-of-range values are rejected"""
    assert (await get({"limit": 0})).status_code == 422
    assert (await get({"limit": 51})).status_code == 422
    assert (await get({"offset": -1})).status_code == 422
:::

:::exercise fa-create Create with 201
Create `app` with `POST /bets` that accepts a JSON body with `match` (str), `pick` (str) and `stake` (float), stores it in the `BETS` list with an `id` (1 for the first bet, 2 for the second…), and returns the stored bet (including its `id`) with status **201**.

@@starter
from fastapi import FastAPI
from pydantic import BaseModel

BETS = []
app = FastAPI()

@@solution
from fastapi import FastAPI, status
from pydantic import BaseModel

BETS = []
app = FastAPI()

class BetIn(BaseModel):
    match: str
    pick: str
    stake: float

@app.post("/bets", status_code=status.HTTP_201_CREATED)
async def create_bet(bet: BetIn):
    stored = {"id": len(BETS) + 1, **bet.model_dump()}
    BETS.append(stored)
    return stored

@@tests
import httpx

async def test_create_two():
    """Ids increase and the response is 201"""
    BETS.clear()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r1 = await client.post("/bets", json={"match": "Ashford v Bramley", "pick": "H", "stake": 10})
        r2 = await client.post("/bets", json={"match": "Dunmore v Castleton", "pick": "D", "stake": 5.5})
    assert r1.status_code == 201 and r1.json() == {"id": 1, "match": "Ashford v Bramley", "pick": "H", "stake": 10.0}
    assert r2.json()["id"] == 2 and len(BETS) == 2

async def test_invalid_body():
    """Missing or wrongly typed fields give 422"""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post("/bets", json={"match": "x", "pick": "H"})).status_code == 422
        assert (await client.post("/bets", json={"match": "x", "pick": "H", "stake": "ten"})).status_code == 422
:::

:::exercise fa-patch Partial updates with PATCH
A clinic's patient portal lets people update their contact details. Create `app` with `PATCH /patients/{patient_id}` over the provided `PATIENTS` dict:

- the body may contain any of `email` (string), `phone` (string or `null`) and `sms_reminders` (bool);
- change only the fields that were sent; `"phone": null` clears the phone number;
- `"email": null` is invalid (every patient needs an email): return **422** and change nothing;
- unknown patients get **404**;
- return the patient's full, updated record.

Watch out for `"sms_reminders": false`: it's a real change, even though it's falsy.

@@starter
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

PATIENTS = {
    1: {"email": "r.okafor@example.com", "phone": "07700 900123", "sms_reminders": True},
}
app = FastAPI()

@@solution
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

PATIENTS = {
    1: {"email": "r.okafor@example.com", "phone": "07700 900123", "sms_reminders": True},
}
app = FastAPI()

class PatientPatch(BaseModel):
    email: str | None = None
    phone: str | None = None
    sms_reminders: bool | None = None

@app.patch("/patients/{patient_id}")
async def update_patient(patient_id: int, patch: PatientPatch):
    if patient_id not in PATIENTS:
        raise HTTPException(status_code=404, detail="Unknown patient")
    changes = patch.model_dump(exclude_unset=True)
    if "email" in changes and changes["email"] is None:
        raise HTTPException(status_code=422, detail="email can't be null")
    if "sms_reminders" in changes and changes["sms_reminders"] is None:
        raise HTTPException(status_code=422, detail="sms_reminders can't be null")
    PATIENTS[patient_id].update(changes)
    return PATIENTS[patient_id]

@@tests
import httpx

ORIGINAL = {"email": "r.okafor@example.com", "phone": "07700 900123", "sms_reminders": True}

async def _patch(patient_id, body):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        return await client.patch(f"/patients/{patient_id}", json=body)

def _reset():
    PATIENTS.clear()
    PATIENTS[1] = dict(ORIGINAL)

async def test_only_sent_fields_change():
    """Sending just the phone leaves the other fields alone"""
    _reset()
    r = await _patch(1, {"phone": "07700 900999"})
    assert r.status_code == 200
    assert r.json() == {**ORIGINAL, "phone": "07700 900999"}, r.json()

async def test_null_clears_phone():
    """phone: null clears the phone number"""
    _reset()
    r = await _patch(1, {"phone": None})
    assert r.status_code == 200 and r.json()["phone"] is None and r.json()["email"] == ORIGINAL["email"]

async def test_false_is_a_change():
    """sms_reminders: false is applied"""
    _reset()
    r = await _patch(1, {"sms_reminders": False})
    assert r.status_code == 200 and r.json()["sms_reminders"] is False

async def test_email_cannot_be_null():
    """email: null is a 422, and nothing changes"""
    _reset()
    r = await _patch(1, {"email": None, "phone": "07700 900000"})
    assert r.status_code == 422, f"expected 422, got {r.status_code}"
    assert PATIENTS[1] == ORIGINAL, "a rejected request must not change anything"

async def test_unknown_patient_and_bad_types():
    """Unknown patients are 404; a non-boolean sms_reminders is 422"""
    _reset()
    assert (await _patch(99, {"phone": None})).status_code == 404
    assert (await _patch(1, {"sms_reminders": "sometimes"})).status_code == 422

@@hint
Make a model whose fields all default to `None`, and apply `patch.model_dump(exclude_unset=True)`: it contains only the keys the client sent, including those sent as `null`.

@@hint
Check for `"email" in changes and changes["email"] is None` **before** updating anything.
:::

:::quiz fa-quiz Quick check
? A request to `/teams/abc` hits an endpoint declared as `async def get_team(team_id: int)`. What happens?
- [x] FastAPI returns 422 without calling the function
- [ ] The function receives the string "abc"
- [ ] The server crashes with a 500 error
> Type hints are validated before your code runs.

? How do you return a 404 from an endpoint?
- [x] `raise HTTPException(status_code=404, detail="...")`
- [ ] `return 404`
- [ ] `print("404")`
> HTTPException turns into a proper error response.

? Why should list endpoints be paginated?
- [x] So a single request can't return an unbounded amount of data
- [ ] Because JSON can't hold long lists
- [ ] FastAPI requires it
> limit/offset (or cursor-based) pagination keeps responses fast and predictable.

? A `PATCH /teams/7` with body `{"stadium": "New Park"}` sets the team's name to `null`. What's the likely bug?
- [x] The endpoint applied `patch.model_dump()` instead of `patch.model_dump(exclude_unset=True)`
- [ ] PATCH requests must send every field
- [ ] The client should have used PUT
> Without `exclude_unset`, fields the client didn't send come through as their defaults (`None`) and overwrite real data.

? Where does FastAPI's interactive documentation come from?
- [x] It's generated from your routes, type hints, models and docstrings
- [ ] You write it by hand in a separate file
- [ ] It's downloaded from the FastAPI website
> Served at /docs and /redoc, described at /openapi.json.
:::
