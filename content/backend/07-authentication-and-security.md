---
title: Authentication and security
summary: Hash passwords properly, protect endpoints with API keys, issue and verify signed bearer tokens (the JWT format, built from the standard library), restrict access by role, and the security checklist every API needs.
minutes: 60
kind: lesson
---

An API that changes data or reveals anything private must know **who** is calling (**authentication**) and **what they're allowed to do** (**authorisation**). Getting this wrong is how data leaks happen, so this lesson builds each piece from first principles, then shows the standard libraries to use in production.

## Storing passwords: hash, salt, and slow down

Never store passwords as plain text, and never with a fast hash like plain SHA-256: attackers who steal the database can test billions of guesses per second. Use a **slow, salted** password hash such as **bcrypt**:

- A **salt** (random bytes stored with the hash) makes identical passwords hash differently, which defeats precomputed tables.
- A **cost factor** makes each guess deliberately expensive, and can be raised as computers get faster.

```python
import time

import bcrypt

def hash_password(password: str, rounds: int = 12) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=rounds)).decode()

def verify_password(password: str, stored: str) -> bool:
    return bcrypt.checkpw(password.encode(), stored.encode())

stored = hash_password("correct horse battery staple")
print(stored)
print("same password, different hash:", hash_password("correct horse battery staple") != stored)
print("right password:", verify_password("correct horse battery staple", stored))
print("wrong password:", verify_password("Tr0ub4dor&3", stored))

start = time.perf_counter()
verify_password("guess", stored)
print(f"one check takes {1000 * (time.perf_counter() - start):.0f} ms: fine for a login, painful for an attacker")
```

A bcrypt hash is self-describing: `$2b$` is the algorithm version, `12` is the cost (2¹² rounds of work), and the rest is the 22-character salt followed by the hash itself. So `checkpw` needs nothing but the password and the stored string.

bcrypt only ever uses a password's first **72 bytes**. Older versions of the `bcrypt` package silently ignored the rest; version 5 raises `ValueError: password cannot be longer than 72 bytes`, in `hashpw` and in `checkpw`. An endpoint that passes a long password straight in therefore crashes with a 500. Cap the length in your input models, and count **bytes**, not characters: `"é" * 40` is 40 characters but 80 bytes in UTF-8. The login example below shows how. (Argon2, mentioned next, has no such limit.)

:::tip In production
bcrypt is a solid choice. **Argon2** is the newer standard; FastAPI's documentation recommends the `pwdlib` package with Argon2: `PasswordHash.recommended().hash(password)` and `.verify(password, hash)`. Whatever you use, compare secrets with `hmac.compare_digest` (or the library's own check), which takes the same time whether the first or the last character differs, so response times leak nothing.
:::

## API keys

For machine-to-machine access (a trading bot calling your prediction API), an **API key** is simplest: a long random secret the client sends in a header with every request. FastAPI's `APIKeyHeader` reads it, and a dependency checks it:

```python
import hashlib
import secrets

import httpx
from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import APIKeyHeader

# Store only hashes of keys, like passwords (keys are long and random, so a fast hash is fine here)
new_key = "pp_" + secrets.token_urlsafe(24)
KEY_HASHES = {hashlib.sha256(new_key.encode()).hexdigest(): "trading-bot"}

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

async def require_api_key(key: str | None = Security(api_key_header)) -> str:
    client = KEY_HASHES.get(hashlib.sha256(key.encode()).hexdigest()) if key else None
    if client is None:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
    return client

app = FastAPI()

@app.get("/predictions/today")
async def todays_predictions(client: str = Depends(require_api_key)):
    return {"client": client, "predictions": [{"match": "Fairhaven v Lakeside", "H": 0.48}]}

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
    print((await http.get("/predictions/today")).status_code)
    print((await http.get("/predictions/today", headers={"X-API-Key": "wrong"})).status_code)
    r = await http.get("/predictions/today", headers={"X-API-Key": new_key})
    print(r.status_code, r.json())
```

Because the check is a dependency, protecting another endpoint is one extra parameter. You can also protect a whole router: `APIRouter(dependencies=[Depends(require_api_key)])`.

Configure the valid hashes through an environment variable, and make it **required**. The course's companion project (`backend/`) refuses to start without `API_KEY_HASHES`: a default value would be a key that works on every deployment whose owner forgot to set one, and any key printed in documentation is public.

## Bearer tokens for users

For people, the usual flow is:

1. The user logs in once with email and password.
2. The server returns a **token**: a signed message saying "this is user 42, valid until 15:30".
3. The client sends it with every request in the header `Authorization: Bearer <token>`.
4. The server checks the **signature** and expiry. It doesn't need to look anything up, because only the server knows the secret key that makes a valid signature.

The standard format is **JWT** (JSON Web Token): three base64url-encoded parts, `header.payload.signature`. Here's a complete HS256 JWT implementation in the standard library, so nothing is hidden:

```python
import base64
import hashlib
import hmac
import json
import time

SECRET = b"change-me: load this from an environment variable"

def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))

def create_token(user_id: int, role: str, minutes: int = 30) -> str:
    header = b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = b64url(json.dumps({"sub": str(user_id), "role": role, "exp": int(time.time()) + 60 * minutes}).encode())
    signature = hmac.new(SECRET, f"{header}.{payload}".encode(), hashlib.sha256).digest()
    return f"{header}.{payload}.{b64url(signature)}"

def decode_token(token: str) -> dict:
    try:
        header, payload, signature = token.split(".")
    except ValueError:
        raise ValueError("malformed token")
    expected = hmac.new(SECRET, f"{header}.{payload}".encode(), hashlib.sha256).digest()
    # Compare bytes: compare_digest raises TypeError for str containing non-ASCII characters
    if not hmac.compare_digest(b64url(expected).encode(), signature.encode()):
        raise ValueError("bad signature")
    claims = json.loads(b64url_decode(payload))
    if claims["exp"] < time.time():
        raise ValueError("token expired")
    return claims

token = create_token(42, "user")
print(token[:50] + "...")
print(decode_token(token))

# Anyone can READ a JWT (it's only encoded, not encrypted)...
print(json.loads(b64url_decode(token.split(".")[1])))
# ...but changing it breaks the signature
h, p, s = token.split(".")
forged = b64url(json.dumps({"sub": "42", "role": "admin", "exp": 9999999999}).encode())
try:
    decode_token(f"{h}.{forged}.{s}")
except ValueError as e:
    print("forged token rejected:", e)
```

Two consequences: never put secrets in a token's payload (anyone can read it), and keep the signing key secret (anyone with it can forge tokens). In production use the `PyJWT` library, which also handles other algorithms and edge cases: `jwt.encode(claims, SECRET, algorithm="HS256")` and `jwt.decode(token, SECRET, algorithms=["HS256"])`.

## Putting it together: login, current user, roles

```python
import base64
import hashlib
import hmac
import json
import secrets
import time

import bcrypt
import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator

SECRET = secrets.token_bytes(32)

def b64url(data): return base64.urlsafe_b64encode(data).rstrip(b"=").decode()
def b64url_decode(text): return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))

def create_token(claims, minutes=30):
    head = b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = b64url(json.dumps({**claims, "exp": int(time.time()) + 60 * minutes}).encode())
    sig = b64url(hmac.new(SECRET, f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"

def decode_token(token):
    head, body, sig = token.split(".")
    if not hmac.compare_digest(b64url(hmac.new(SECRET, f"{head}.{body}".encode(), hashlib.sha256).digest()).encode(), sig.encode()):
        raise ValueError("bad signature")
    claims = json.loads(b64url_decode(body))
    if claims["exp"] < time.time():
        raise ValueError("expired")
    return claims

def hash_password(pw):
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt(rounds=10)).decode()

def verify_password(pw, stored):
    return bcrypt.checkpw(pw.encode(), stored.encode())

USERS = {
    "ada@example.com": {"id": 1, "role": "admin", "password_hash": hash_password("lovelace-1815")},
    "bob@example.com": {"id": 2, "role": "user", "password_hash": hash_password("builder-2024")},
}
# Checked against when the email is unknown, so every login runs bcrypt once (same cost as real hashes)
DUMMY_HASH = hash_password("no account has this password")

class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=72)

    @field_validator("password")
    @classmethod
    def fits_bcrypt(cls, value: str) -> str:
        if len(value.encode()) > 72:                  # 72 characters can be up to 288 bytes
            raise ValueError("password must be at most 72 bytes")
        return value

bearer = HTTPBearer(auto_error=False)

async def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    try:
        return decode_token(credentials.credentials)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})

async def require_admin(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admins only")
    return user

app = FastAPI()

@app.post("/auth/login")
async def login(body: Login):
    user = USERS.get(body.email)
    # Always run bcrypt: skipping it for unknown emails would make them answer much faster
    password_ok = verify_password(body.password, user["password_hash"] if user else DUMMY_HASH)
    if user is None or not password_ok:
        raise HTTPException(status_code=401, detail="Incorrect email or password")   # same message either way
    return {"access_token": create_token({"sub": str(user["id"]), "role": user["role"]}), "token_type": "bearer"}

@app.get("/me")
async def me(user: dict = Depends(current_user)):
    return {"user_id": user["sub"], "role": user["role"]}

@app.post("/admin/recalculate-ratings")
async def recalculate(admin: dict = Depends(require_admin)):
    return {"status": "started", "by": admin["sub"]}

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    print("wrong password:", (await client.post("/auth/login", json={"email": "bob@example.com", "password": "x"})).status_code)
    print("unknown email: ", (await client.post("/auth/login", json={"email": "eve@example.com", "password": "x"})).status_code)
    print("80-byte password:", (await client.post("/auth/login", json={"email": "bob@example.com", "password": "é" * 40})).status_code)
    bob = (await client.post("/auth/login", json={"email": "bob@example.com", "password": "builder-2024"})).json()["access_token"]
    ada = (await client.post("/auth/login", json={"email": "ada@example.com", "password": "lovelace-1815"})).json()["access_token"]
    print("no token:", (await client.get("/me")).status_code)
    print("bob /me:", (await client.get("/me", headers={"Authorization": f"Bearer {bob}"})).json())
    print("bob admin:", (await client.post("/admin/recalculate-ratings", headers={"Authorization": f"Bearer {bob}"})).status_code)
    print("ada admin:", (await client.post("/admin/recalculate-ratings", headers={"Authorization": f"Bearer {ada}"})).json())
```

Notice the layering: `require_admin` depends on `current_user`, which depends on the bearer header. Each endpoint just declares what it needs. An 80-byte password gets a clean 422 from the `Login` model instead of a crash inside bcrypt (apply the same limit when people choose a password).

### Same message, same time

The login returns the same error for an unknown email and a wrong password, so the **message** doesn't reveal which emails have accounts. The **time** can. A natural first version, `if user is None or not verify_password(...)`, skips bcrypt entirely for unknown emails, so they're answered almost instantly while real accounts take as long as one bcrypt check. That's why the endpoint above checks the password against `DUMMY_HASH` when there's no user. Here are the two versions timed side by side:

```python
import statistics
import time

import bcrypt

def hash_password(pw):
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt(rounds=10)).decode()

def verify_password(pw, stored):
    return bcrypt.checkpw(pw.encode(), stored.encode())

USERS = {"bob@example.com": hash_password("builder-2024")}
DUMMY_HASH = hash_password("no account has this password")

def login_leaky(email, password):
    stored = USERS.get(email)
    return stored is not None and verify_password(password, stored)      # bcrypt only for real accounts

def login_even(email, password):
    stored = USERS.get(email)
    ok = verify_password(password, stored or DUMMY_HASH)                 # bcrypt every time
    return stored is not None and ok

def median_ms(login, email, tries=5):
    times = []
    for _ in range(tries):
        start = time.perf_counter()
        login(email, "wrong guess")
        times.append(1000 * (time.perf_counter() - start))
    return statistics.median(times)

for login in (login_leaky, login_even):
    known, unknown = median_ms(login, "bob@example.com"), median_ms(login, "nobody@example.com")
    print(f"{login.__name__:12} real account {known:7.2f} ms, unknown email {unknown:7.2f} ms")
```

With the leaky version, an attacker can time a list of email addresses and learn which have accounts, then target those with phishing or password guessing. With the dummy hash, both cases cost one bcrypt check and take about the same time. Close the same leak in the other places that reveal accounts: sign-up ("that email is already registered"; send an email to the address instead) and password reset ("if that address has an account, we've sent a link").

FastAPI also provides `OAuth2PasswordBearer`, which plugs the standard OAuth2 password flow into the `/docs` page's **Authorize** button (it needs the `python-multipart` package for form data). The logic is the same as above.

## Object-level authorisation: is this *yours*?

Authentication says who's calling; role checks say what *kind* of thing they may do. Neither answers the question most APIs get wrong: may this user see **this particular** record? An endpoint like `GET /bets/{bet_id}` that checks the token and then returns whatever id was asked for lets any logged-in user read everyone's bets by counting upwards. This is **broken object-level authorisation** (BOLA), first in the OWASP API Security Top 10 below, and it's found in production APIs all the time because every test written by the record's owner passes.

```python
import httpx
from fastapi import Depends, FastAPI, Header, HTTPException

BETS = {
    101: {"id": 101, "owner_id": 1, "match": "Ashford v Bramley", "stake_pence": 1000},
    102: {"id": 102, "owner_id": 2, "match": "Dunmore v Castleton", "stake_pence": 2500},
}

async def current_user_id(x_user_id: int = Header()) -> int:
    """Stands in for the token check above: in real code, decode the bearer token."""
    return x_user_id

app = FastAPI()

@app.get("/leaky/bets/{bet_id}")
async def get_bet_leaky(bet_id: int, user_id: int = Depends(current_user_id)):
    if bet_id not in BETS:
        raise HTTPException(status_code=404, detail="Bet not found")
    return BETS[bet_id]                                  # authenticated, but whose bet is it?

@app.get("/bets/{bet_id}")
async def get_bet(bet_id: int, user_id: int = Depends(current_user_id)):
    bet = BETS.get(bet_id)
    if bet is None or bet["owner_id"] != user_id:        # in SQL: WHERE id = :bet_id AND owner_id = :user_id
        raise HTTPException(status_code=404, detail="Bet not found")
    return bet

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    as_user_1 = {"X-User-Id": "1"}
    print("leaky, user 1 asks for bet 102:", (await client.get("/leaky/bets/102", headers=as_user_1)).json())
    print("fixed, user 1 asks for bet 102:", (await client.get("/bets/102", headers=as_user_1)).status_code)
    print("fixed, user 1 asks for bet 101:", (await client.get("/bets/101", headers=as_user_1)).json()["match"])
```

Habits that prevent it:

- **Scope every query by owner** (`WHERE owner_id = :current_user`), rather than loading the record and checking afterwards; then a forgotten check can't leak anything. Lists, updates and deletes need it just as much as reads.
- **Answer 404, not 403**, for other people's records, so the API doesn't confirm that a record with that id exists.
- Random ids (UUIDs) make guessing harder but are **not** a fix: ids leak through URLs, logs and shared links.
- **Write the test from the attacker's side**: log in as user A, ask for user B's record, expect 404. The project's tests should include one for every endpoint that takes an id.

The same thinking applies to **properties**: a user may update their own profile, but not its `is_admin` or `credit_limit` fields. Separate input models without those fields, as in [Data validation with Pydantic](/learn/backend/pydantic-validation), stop that.

## Refresh tokens and revocation

The signed tokens above have a weakness that's also their strength: the server checks them without looking anything up, so it can't take one back. A stolen token works until it expires. The usual design keeps two tokens:

- a short-lived **access token** (5 to 15 minutes), the signed token above, sent with every request;
- a long-lived **refresh token** (days or weeks), a random string stored by the server (as a hash, like a password), used only to get new access tokens.

The server can revoke a refresh token at any time (logout, password change, a lost phone), and a revoked user loses access within minutes, when their access token expires. **Rotation** makes theft visible: each refresh returns a *new* refresh token and retires the old one. If a retired token is ever used again, either the user or a thief has a copy, and the server can't tell which, so it revokes the whole chain:

```python
import hashlib
import secrets

class RefreshStore:
    """Refresh tokens, stored by hash. Each login starts a 'family'; rotation passes it on."""
    def __init__(self):
        self.tokens, self.revoked_families = {}, set()

    def issue(self, user_id, family=None):
        token = secrets.token_urlsafe(32)
        family = family or secrets.token_hex(8)
        self.tokens[hashlib.sha256(token.encode()).hexdigest()] = {"user": user_id, "family": family, "used": False}
        return token

    def rotate(self, token):
        record = self.tokens.get(hashlib.sha256(token.encode()).hexdigest())
        if record is None or record["family"] in self.revoked_families:
            raise PermissionError("invalid or revoked refresh token")
        if record["used"]:                                   # a retired token came back: someone has a copy
            self.revoked_families.add(record["family"])
            raise PermissionError("refresh token reused: every session from this login is now signed out")
        record["used"] = True
        return self.issue(record["user"], record["family"])  # the caller also gets a fresh access token

store = RefreshStore()
r1 = store.issue(user_id=42)              # login
r2 = store.rotate(r1)                     # the app refreshes: r1 is now retired
stolen = r1                               # ...but malware copied r1 earlier
for who, token in [("attacker with r1", stolen), ("real app with r2", r2)]:
    try:
        store.rotate(token)
        print(who, "-> new tokens")
    except PermissionError as e:
        print(who, "->", e)
```

The real user has to log in again, which is the point: the thief is locked out too. In a real system the store is a database table with expiry times, and logout deletes the family.

Access tokens can still be revoked early, at a price: keep a short-lived denylist of token ids (`jti` claims) until they expire, or store a per-user "tokens issued before this time are invalid" timestamp and check it on each request. Both mean a lookup per request, which gives up the main advantage of signed tokens, so most systems accept a few minutes' delay instead. For browser apps, many teams skip bearer tokens entirely and use a server-side session id in a cookie marked `HttpOnly`, `Secure` and `SameSite`, which JavaScript can't read and the server can revoke instantly.

## Signing in with someone else: OAuth 2.0 and OpenID Connect

"Continue with Google" and "Sign in with GitHub" use **OAuth 2.0**, a standard for letting one service act on a user's behalf at another, and **OpenID Connect** (OIDC), a layer on top that adds who the user is. The flow for a web app, the **authorization code flow with PKCE**:

1. Your app sends the browser to the provider's sign-in page with your client id, a redirect URL, the scopes you want (`openid email`), a random `state` value, and a PKCE challenge (a hash of a secret it keeps).
2. The user signs in there and agrees. Your app never sees their password.
3. The provider redirects back to your URL with a short-lived **code** and the same `state`. Your server checks the `state` matches, which stops attackers feeding it someone else's code.
4. Your server exchanges the code, plus its client secret and the PKCE secret, for tokens directly with the provider.
5. The **ID token** (a JWT signed by the provider) says who the user is; your server verifies its signature, issuer, audience (your client id) and expiry, then creates its own session. The **access token** is for calling the provider's API, not your own.

Never implement this from scratch. Use a maintained library (Authlib in Python), your framework's auth package, or a managed identity service (Auth0, Clerk, Amazon Cognito, Keycloak if you host it yourself), and register exact redirect URLs. The course site itself signs people in with GitHub through Better Auth.

## The OWASP API Security Top 10

OWASP, a non-profit security community, publishes a list of the most common API security risks. The 2023 edition, and where this course deals with each:

| Risk | In short | Where it's handled |
| --- | --- | --- |
| API1 Broken object level authorisation | Reading or changing other users' records by id | Scope queries by owner (above) |
| API2 Broken authentication | Weak login, token or key handling | Password hashing, tokens, the login above |
| API3 Broken object property level authorisation | Exposing or accepting fields a user shouldn't see or set | Output models and separate input models, `extra="forbid"` |
| API4 Unrestricted resource consumption | No limits on request rate, size or cost | Pagination, batch limits, [rate limiting](/learn/backend/caching-and-rate-limiting) |
| API5 Broken function level authorisation | Ordinary users reaching admin functions | Role dependencies such as `require_admin` |
| API6 Unrestricted access to sensitive business flows | Automating a flow to the business's cost (ticket scalping, SMS pumping) | Per-target limits, bot checks, monitoring |
| API7 Server-side request forgery | The server fetching a URL the user supplied, reaching internal systems | Allow-list destinations; never fetch arbitrary user URLs |
| API8 Security misconfiguration | Debug modes, default keys, missing TLS, loose CORS | Settings without unsafe defaults, [deployment](/learn/backend/deployment) |
| API9 Improper inventory management | Forgotten old versions and test endpoints still running | Versioning and retiring old APIs |
| API10 Unsafe consumption of APIs | Trusting data from third-party APIs | Validate their responses like user input; timeouts |

Use it as a review checklist: for each endpoint, go down the table and ask whether it applies.

## A security checklist

- **HTTPS everywhere.** Tokens and passwords travel in headers and bodies; without TLS anyone on the network can read them. Hosting platforms provide HTTPS automatically.
- **Secrets in environment variables**, never in code or git ([Configuration, logging and deployment](/learn/backend/deployment)).
- **Check ownership on every record**, not just that the caller is logged in.
- **Short-lived access tokens** (minutes), with rotating refresh tokens or re-login for longer sessions.
- **Rate-limit** login and expensive endpoints (`429 Too Many Requests`), to slow down guessing and abuse ([Caching and rate limiting](/learn/backend/caching-and-rate-limiting)).
- **Keep dependencies patched**: `pip-audit` (or GitHub's Dependabot) reports packages with known vulnerabilities.
- **Validate all input** (Pydantic) and **return only what's needed** (response models).
- **CORS**: browsers block web pages from calling APIs on other domains unless the API allows it. Allow only your own front-end's origin with FastAPI's `CORSMiddleware`, never `"*"` together with credentials.
- **Log security events** (failed logins, permission denials), but never log passwords or tokens.
- **Don't roll your own crypto in production.** Building it here shows how it works; real systems use maintained libraries (pwdlib, PyJWT) or a managed identity service.

## Practice

:::exercise auth-hash Password hashing with bcrypt
Write three functions:

- `hash_password(password, rounds=12)`: hash with `bcrypt.hashpw` and `bcrypt.gensalt(rounds=rounds)`, returning a `str`.
- `verify_password(password, stored)`: check with `bcrypt.checkpw`, returning a bool.
- `cost_of(stored)`: the cost factor recorded in a bcrypt hash (the number between the second and third `$`), as an int. Apps use this to spot old hashes that should be re-hashed with a higher cost at the user's next login.

@@starter
import bcrypt

def hash_password(password, rounds=12):
    return password

def verify_password(password, stored):
    return password == stored

def cost_of(stored):
    return 0

@@solution
import bcrypt

def hash_password(password, rounds=12):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=rounds)).decode()

def verify_password(password, stored):
    return bcrypt.checkpw(password.encode(), stored.encode())

def cost_of(stored):
    return int(stored.split("$")[2])

@@tests
def test_format():
    """A bcrypt string with the requested cost, and no plain text"""
    stored = hash_password("secret123", rounds=4)
    assert isinstance(stored, str) and stored.startswith("$2b$04$") and "secret123" not in stored
    assert len(stored) == 60

def test_salted():
    """Same password, different hashes"""
    assert hash_password("secret123", rounds=4) != hash_password("secret123", rounds=4)

def test_verify_and_cost():
    """Right password passes, wrong fails; cost is read from the hash"""
    stored = hash_password("correct horse", rounds=5)
    assert verify_password("correct horse", stored) is True
    assert verify_password("correct hors", stored) is False
    assert cost_of(stored) == 5 and cost_of("$2b$12$" + "a" * 53) == 12
:::

:::exercise auth-key Protect a router with an API key
The starter has an app with two endpoints. Write a dependency `require_key` that reads the `X-API-Key` header (use `APIKeyHeader(name="X-API-Key", auto_error=False)`) and raises a **401** unless the key is in `VALID_KEYS`. Apply it to `GET /odds` only, leaving `GET /health` public.

@@starter
from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import APIKeyHeader

VALID_KEYS = {"pp_live_7f3a9c", "pp_test_51b2e0"}
app = FastAPI()

@app.get("/health")
async def health():
    return {"status": "ok"}

@app.get("/odds")
async def odds():
    return {"match": "Fairhaven v Lakeside", "home": 2.1}

@@solution
from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import APIKeyHeader

VALID_KEYS = {"pp_live_7f3a9c", "pp_test_51b2e0"}
app = FastAPI()
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

async def require_key(key: str | None = Security(api_key_header)):
    if key not in VALID_KEYS:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
    return key

@app.get("/health")
async def health():
    return {"status": "ok"}

@app.get("/odds")
async def odds(key: str = Depends(require_key)):
    return {"match": "Fairhaven v Lakeside", "home": 2.1}

@@tests
import httpx

async def call(path, key=None):
    headers = {"X-API-Key": key} if key else {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(path, headers=headers)

async def test_health_public():
    """No key needed for /health"""
    assert (await call("/health")).status_code == 200

async def test_odds_protected():
    """Missing or wrong keys get 401; valid keys work"""
    assert (await call("/odds")).status_code == 401
    assert (await call("/odds", "pp_wrong")).status_code == 401
    r = await call("/odds", "pp_test_51b2e0")
    assert r.status_code == 200 and r.json()["home"] == 2.1
:::

:::exercise auth-token Verify a signed token
Tokens here have the form `"<payload>.<signature>"`, where `payload` is base64url-encoded JSON (no padding) and `signature` is the base64url-encoded (no padding) HMAC-SHA256 of the payload text with `SECRET`. Write `verify_token(token)` that returns the decoded claims dict if the signature is valid (compare with `hmac.compare_digest`) and `claims["exp"]` is in the future, and raises `ValueError` otherwise (including for malformed tokens, and tokens containing non-ASCII characters). A `make_token` helper is provided.

`hmac.compare_digest` raises `TypeError`, not `ValueError`, when given strings with non-ASCII characters, so compare bytes (`.encode()` both sides).

@@starter
import base64
import hashlib
import hmac
import json
import time

SECRET = b"test-secret"

def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

def make_token(claims):
    payload = b64url(json.dumps(claims).encode())
    signature = b64url(hmac.new(SECRET, payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{signature}"

def verify_token(token):
    pass

@@solution
import base64
import hashlib
import hmac
import json
import time

SECRET = b"test-secret"

def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

def make_token(claims):
    payload = b64url(json.dumps(claims).encode())
    signature = b64url(hmac.new(SECRET, payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{signature}"

def verify_token(token):
    parts = token.split(".")
    if len(parts) != 2:
        raise ValueError("malformed token")
    payload, signature = parts
    expected = b64url(hmac.new(SECRET, payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(expected.encode(), signature.encode()):     # bytes: str with non-ASCII raises TypeError
        raise ValueError("bad signature")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    if claims["exp"] <= time.time():
        raise ValueError("expired")
    return claims

@@tests
import base64
import json
import time

def raises(token):
    try:
        verify_token(token)
    except ValueError:
        return True
    return False

def test_valid():
    """A fresh token decodes to its claims"""
    claims = {"sub": "42", "role": "user", "exp": int(time.time()) + 600}
    assert verify_token(make_token(claims)) == claims

def test_tampered_and_expired():
    """Changed payloads, expired tokens and junk are rejected"""
    good = make_token({"sub": "42", "role": "user", "exp": int(time.time()) + 600})
    forged_payload = base64.urlsafe_b64encode(json.dumps({"sub": "42", "role": "admin", "exp": int(time.time()) + 600}).encode()).rstrip(b"=").decode()
    assert raises(forged_payload + "." + good.split(".")[1])
    assert raises(make_token({"sub": "42", "exp": int(time.time()) - 1}))
    assert raises("not-a-token")

def test_non_ascii_token():
    """A token with non-ASCII characters is a ValueError, not a TypeError"""
    good = make_token({"sub": "42", "exp": int(time.time()) + 600})
    payload = good.split(".")[0]
    try:
        verify_token(payload + ".signé")
    except ValueError:
        return
    except TypeError:
        raise AssertionError("TypeError leaked out: compare bytes with hmac.compare_digest, not str")
    raise AssertionError("a forged token with a non-ASCII signature was accepted")

@@hint
Split on `"."`, recompute the signature, compare `expected.encode()` with `signature.encode()` using `hmac.compare_digest`, then decode the payload and check `exp`.
:::

:::exercise auth-owner Only your own invoices
An accounting app has customers and support staff. The starter provides `INVOICES` and a `current_user` dependency (it reads an `X-User-Id` header, standing in for a real token check) that returns `{"id": ..., "role": "customer" or "support"}`. Add two endpoints:

- `GET /invoices/{invoice_id}`: a customer may read **their own** invoices; support staff may read any. Anything else, including an invoice that doesn't exist, is **404** with detail `"Invoice not found"`, so the API never confirms that someone else's invoice exists.
- `DELETE /invoices/{invoice_id}`: only the owning customer may delete, and only while `status` is `"draft"`. Support staff get **403** (they may look, not delete); another customer gets **404**; a non-draft invoice gets **409**. Success is **204**.

@@starter
from fastapi import Depends, FastAPI, Header, HTTPException

USERS = {1: {"id": 1, "role": "customer"}, 2: {"id": 2, "role": "customer"}, 9: {"id": 9, "role": "support"}}
INVOICES = {
    500: {"id": 500, "customer_id": 1, "total_pence": 12000, "status": "draft"},
    501: {"id": 501, "customer_id": 1, "total_pence": 4500, "status": "sent"},
    502: {"id": 502, "customer_id": 2, "total_pence": 9900, "status": "draft"},
}

async def current_user(x_user_id: int = Header()):
    if x_user_id not in USERS:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return USERS[x_user_id]

app = FastAPI()

@app.get("/invoices/{invoice_id}")
async def get_invoice(invoice_id: int, user: dict = Depends(current_user)):
    return INVOICES[invoice_id]

@@solution
from fastapi import Depends, FastAPI, Header, HTTPException

USERS = {1: {"id": 1, "role": "customer"}, 2: {"id": 2, "role": "customer"}, 9: {"id": 9, "role": "support"}}
INVOICES = {
    500: {"id": 500, "customer_id": 1, "total_pence": 12000, "status": "draft"},
    501: {"id": 501, "customer_id": 1, "total_pence": 4500, "status": "sent"},
    502: {"id": 502, "customer_id": 2, "total_pence": 9900, "status": "draft"},
}

async def current_user(x_user_id: int = Header()):
    if x_user_id not in USERS:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return USERS[x_user_id]

app = FastAPI()

def visible_invoice(invoice_id, user):
    invoice = INVOICES.get(invoice_id)
    if invoice is None or (user["role"] != "support" and invoice["customer_id"] != user["id"]):
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice

@app.get("/invoices/{invoice_id}")
async def get_invoice(invoice_id: int, user: dict = Depends(current_user)):
    return visible_invoice(invoice_id, user)

@app.delete("/invoices/{invoice_id}", status_code=204)
async def delete_invoice(invoice_id: int, user: dict = Depends(current_user)):
    invoice = visible_invoice(invoice_id, user)
    if user["role"] != "customer":
        raise HTTPException(status_code=403, detail="Support staff can't delete invoices")
    if invoice["status"] != "draft":
        raise HTTPException(status_code=409, detail="Only draft invoices can be deleted")
    del INVOICES[invoice_id]

@@tests
import httpx

ORIGINAL = {
    500: {"id": 500, "customer_id": 1, "total_pence": 12000, "status": "draft"},
    501: {"id": 501, "customer_id": 1, "total_pence": 4500, "status": "sent"},
    502: {"id": 502, "customer_id": 2, "total_pence": 9900, "status": "draft"},
}

def _reset():
    INVOICES.clear()
    INVOICES.update({k: dict(v) for k, v in ORIGINAL.items()})

async def _call(method, path, user):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        return await client.request(method, path, headers={"X-User-Id": str(user)})

async def test_owner_and_support_can_read():
    """Customers read their own invoices; support reads any"""
    _reset()
    assert (await _call("GET", "/invoices/500", 1)).json()["total_pence"] == 12000
    assert (await _call("GET", "/invoices/502", 9)).status_code == 200

async def test_other_customers_get_404():
    """Another customer's invoice looks exactly like a missing one"""
    _reset()
    theirs = await _call("GET", "/invoices/502", 1)
    missing = await _call("GET", "/invoices/999", 1)
    assert theirs.status_code == 404, f"user 1 read user 2's invoice: {theirs.status_code}"
    assert theirs.json() == missing.json() == {"detail": "Invoice not found"}

async def test_delete_rules():
    """Owner deletes a draft (204); sent invoices 409; support 403; other customers 404"""
    _reset()
    assert (await _call("DELETE", "/invoices/502", 1)).status_code == 404, "user 1 must not delete user 2's invoice"
    assert (await _call("DELETE", "/invoices/500", 9)).status_code == 403, "support can read but not delete"
    assert (await _call("DELETE", "/invoices/501", 1)).status_code == 409, "a sent invoice can't be deleted"
    assert 500 in INVOICES and 501 in INVOICES and 502 in INVOICES, "a refused delete removed something"
    assert (await _call("DELETE", "/invoices/500", 1)).status_code == 204
    assert 500 not in INVOICES

@@hint
Write one helper that loads an invoice and raises the 404 unless the user is support staff or the owner, and use it in both endpoints. Then add the delete-only checks: role, then status.
:::

:::quiz auth-quiz Quick check
? Why use a slow, salted hash such as bcrypt for passwords, rather than plain SHA-256?
- [x] It makes guessing stolen hashes far more expensive, and identical passwords hash differently
- [ ] SHA-256 can't hash text
- [ ] Slow hashes are easier to reverse
> Salts defeat precomputed tables; iterations slow down brute force.

? A JWT's payload says `"role": "user"`. Can the client change it to `"admin"`?
- [x] They can edit it, but the signature will no longer match, so the server rejects it
- [ ] No, the payload is encrypted
- [ ] Yes, and the server will accept it
> JWTs are signed, not encrypted: readable by anyone, unforgeable without the key.

? A logged-in user calls an admin-only endpoint. Which status code should they get?
- [ ] 401
- [x] 403
- [ ] 404
> They're authenticated (we know who they are) but not authorised.

? Why should the login endpoint give the same error for "unknown email" and "wrong password"?
- [x] Different messages would let attackers find out which emails have accounts
- [ ] It's faster
- [ ] HTTP requires it
> Account enumeration is a real attack.

? The login returns the same message for both cases, but answers unknown emails in 1 ms and real ones in 60 ms. What's wrong, and what fixes it?
- [ ] Nothing: the messages are identical
- [x] Response times reveal which emails exist; run bcrypt against a dummy hash when the email is unknown
- [ ] Add a random sleep to every response
> Random delays only add noise that averaging removes. Doing the same work in both cases removes the signal.

? A logged-in customer changes `/orders/1042` to `/orders/1043` in their browser and sees a stranger's order. What's missing?
- [ ] Authentication
- [x] Object-level authorisation: the query must be scoped to the current user's orders
- [ ] Rate limiting
- [ ] HTTPS
> They are authenticated. The API never checked that order 1043 is theirs.

? A refresh token that was already exchanged for a new one is presented again. What should the server do?
- [ ] Accept it: it hasn't expired
- [x] Treat it as theft: revoke every token in that login's chain and make the user sign in again
- [ ] Return a new access token but not a new refresh token
> The server can't tell the user from the thief, so it revokes both copies.
:::
