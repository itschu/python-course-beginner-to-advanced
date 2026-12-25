---
title: Web services with axum and sqlx
summary: Build an HTTP API in Rust with axum and sqlx - routing, extractors and state, validation, mapping errors to responses, tower middleware, connection pools, migrations, compile-time checked queries, transactions, pagination, idempotency keys, tests and observability.
minutes: 90
kind: lesson
language: rust
crates: true
---

In Phase 8 you built APIs with FastAPI, Pydantic and SQLAlchemy. This lesson builds the same kind of service in Rust, with the crates most Rust teams use: [axum](https://docs.rs/axum) for HTTP (from the Tokio project), [sqlx](https://docs.rs/sqlx) for the database, and [tower-http](https://docs.rs/tower-http) for middleware. The ideas carry straight over from [FastAPI fundamentals](/learn/backend/fastapi-fundamentals), [Schema design and transactions](/learn/backend/schema-design-and-transactions) and [Testing APIs](/learn/backend/testing-apis); what changes is how much the compiler checks for you.

The running example is an appointment API for a chain of dental clinics. Receptionists and a patient app book half-hour slots with a dentist; the clinic's screen lists the day's appointments; cancellations must leave an audit trail. Two requirements bite: a dentist must never be double-booked, even when two receptionists click "book" in the same second, and the phone app, which retries when the network drops, must never book the same patient twice.

:::note What runs where
axum and sqlx aren't available on the Rust Playground, so code that uses them is `static` here. It was compiled and tested locally with **axum 0.8.9, sqlx 0.9.1 (SQLite), tower-http 0.7.1 and Tokio 1.54**, the current releases in December 2026. To run it, create a project with `cargo new clinic-api` and use the `Cargo.toml` below. Everything that isn't HTTP or SQL (validation, error mapping, pagination, idempotency) is plain Rust with serde, and runs here; the exercises are graded on those parts, which is also where most of a real service's bugs live.
:::

## The shape of the service

Keep the same three layers as in Phase 8 and in [Designing errors](/learn/professional-rust/designing-errors):

1. **HTTP** (axum handlers): pull data out of the request, call the service, turn the result or error into a response. No business rules.
2. **Domain**: validated types (`NewAppointment`), business rules and errors in the business's vocabulary (`SlotTaken`, not "unique constraint violated").
3. **Storage** (sqlx): SQL, connection pools, transactions. It translates database errors into domain errors.

```toml
[dependencies]
axum = "0.8.9"
tokio = { version = "1", features = ["full"] }
serde = { version = "1", features = ["derive"] }
serde_json = "1"
sqlx = { version = "0.9.1", default-features = false, features = ["runtime-tokio", "sqlite", "macros", "migrate"] }
tower = "0.5"
tower-http = { version = "0.7.1", features = ["trace", "timeout", "limit", "request-id"] }
tracing = "0.1"
tracing-subscriber = { version = "0.3", features = ["env-filter"] }
thiserror = "2"
anyhow = "1"

[dev-dependencies]
http-body-util = "0.1"
tower = { version = "0.5", features = ["util"] }
```

This lesson uses SQLite so you can run everything without a database server. For PostgreSQL, swap the `sqlite` feature for `postgres`, `SqlitePool` for `PgPool`, and write placeholders as `$1, $2` instead of `?`; the rest is the same. sqlx 0.9 needs Rust 1.94 or newer.

## Routes, handlers and extractors

A handler is an `async fn` whose arguments are **extractors**: types that know how to pull something out of a request. Its return type implements `IntoResponse`:

```rust static
use axum::{extract::{Path, Query, State}, routing::get, Json, Router};

async fn get_appointment(State(state): State<AppState>, Path(id): Path<i64>) -> Result<Json<Appointment>, AppError> {
    Ok(Json(find_appointment(&state.pool, id).await?))
}

fn app(state: AppState) -> Router {
    Router::new()
        .route("/appointments", post(create_appointment))
        .route("/appointments/{id}", get(get_appointment).delete(delete_appointment))
        .route("/clinics/{clinic_id}/appointments", get(clinic_day))
        .route("/healthz", get(|| async { "ok" }))
        .route("/readyz", get(ready))
        .with_state(state)
}
```

| FastAPI | axum | Pulls out |
| --- | --- | --- |
| `appointment_id: int` in the path | `Path(id): Path<i64>` | path parameters, parsed |
| query parameters | `Query(q): Query<DayQuery>` | the query string, into a `Deserialize` struct |
| a Pydantic body | `Json(body): Json<NewAppointment>` | the JSON body, into a `Deserialize` type |
| `Depends(get_db)` | `State(state): State<AppState>` | shared application state |
| `request: Request` | `HeaderMap`, `Method`, `Request` | headers and the rest |

Three rules catch everyone once:

- **Path syntax is `{id}`** since axum 0.8. Older tutorials write `/:id`, which 0.8 rejects with a panic when the router is built.
- **The body extractor goes last.** The body can only be read once, so `Json<T>` (or `String`, `Bytes`, `Form<T>`) must be the final argument. Get it wrong and the error is a long trait-bound message; `#[axum::debug_handler]` on the handler (with axum's `macros` feature) turns it into a readable one.
- **State is cloned for every request**, so it should be cheap to clone: an `SqlitePool` or `PgPool` is a handle to a shared pool (an `Arc` inside), so `#[derive(Clone)] struct AppState { pool: SqlitePool }` is fine. Wrap anything else in an `Arc`.

## Validation: parse, don't validate

FastAPI validates with Pydantic before your handler runs. In Rust, serde does the same job if you make invalid values impossible to construct. Use the `try_from` pattern from [Serde and data formats](/learn/professional-rust/serde-and-data-formats): deserialise into a raw struct, then convert into a validated one, so a handler that receives a `NewAppointment` knows it's valid:

```rust crates
use serde::Deserialize;

#[derive(Debug, Deserialize)]
struct RawAppointment {
    clinic_id: i64,
    dentist_id: i64,
    patient_email: String,
    slot: String,
}

#[derive(Debug, Deserialize)]
#[serde(try_from = "RawAppointment")]
struct NewAppointment {
    clinic_id: i64,
    dentist_id: i64,
    patient_email: String,
    slot: String,
}

impl TryFrom<RawAppointment> for NewAppointment {
    type Error = String;

    fn try_from(raw: RawAppointment) -> Result<Self, String> {
        let email = raw.patient_email.trim().to_lowercase();
        match email.split_once('@') {
            Some((user, domain)) if !user.is_empty() && domain.contains('.') => {}
            _ => return Err(format!("{:?} isn't an email address", raw.patient_email)),
        }
        let minutes = raw.slot.get(14..16);
        if raw.slot.len() != 16 || !matches!(minutes, Some("00") | Some("30")) {
            return Err(format!("slot {:?} must look like 2027-03-01T09:30, on the hour or half past", raw.slot));
        }
        Ok(NewAppointment { clinic_id: raw.clinic_id, dentist_id: raw.dentist_id, patient_email: email, slot: raw.slot })
    }
}

fn main() {
    let ok = r#"{"clinic_id": 4, "dentist_id": 17, "patient_email": " A.Osei@Example.com ", "slot": "2027-03-01T09:30"}"#;
    let booking = serde_json::from_str::<NewAppointment>(ok).unwrap();
    println!("{} with dentist {} at clinic {}, {}", booking.patient_email, booking.dentist_id, booking.clinic_id, booking.slot);

    let bad_email = r#"{"clinic_id": 4, "dentist_id": 17, "patient_email": "nobody", "slot": "2027-03-01T09:30"}"#;
    println!("{}", serde_json::from_str::<NewAppointment>(bad_email).unwrap_err());

    let missing = r#"{"clinic_id": 4, "dentist_id": 17, "patient_email": "a@b.com"}"#;
    println!("{}", serde_json::from_str::<NewAppointment>(missing).unwrap_err());
}
```

In axum, `Json<NewAppointment>` runs exactly this. When it fails, axum **rejects** the request before your handler runs: 400 for malformed JSON, 415 for a missing `Content-Type: application/json`, 422 for JSON of the wrong shape or that fails your `TryFrom`. The default rejection body is plain text, which isn't what API clients expect. Take the extractor as a `Result` and convert the rejection into your own error type, which keeps all error responses in one format:

```rust static
async fn create_appointment(
    State(state): State<AppState>,
    payload: Result<Json<NewAppointment>, JsonRejection>,     // the rejection, instead of axum's default
) -> Result<(StatusCode, Json<Appointment>), AppError> {
    let Json(new) = payload?;                                // From<JsonRejection> for AppError
    let appointment = insert_appointment(&state.pool, &new).await?;
    tracing::info!(id = appointment.id, clinic = appointment.clinic_id, "appointment booked");
    Ok((StatusCode::CREATED, Json(appointment)))
}
```

## Errors become responses

This is the error-mapping pattern from [Designing errors](/learn/professional-rust/designing-errors), wired into axum. One `AppError` type implements `IntoResponse`; every handler returns `Result<_, AppError>` and uses `?`:

```rust static
#[derive(Debug, Error)]
enum AppError {
    #[error("{message}")]
    BadBody { status: StatusCode, message: String },
    #[error("{0}")]
    Invalid(String),
    #[error("appointment {0} doesn't exist")]
    NotFound(i64),
    #[error("that dentist is already booked at that time")]
    SlotTaken,
    #[error("internal error")]
    Internal(#[from] anyhow::Error),
}

impl From<JsonRejection> for AppError {
    fn from(rejection: JsonRejection) -> Self {
        AppError::BadBody { status: rejection.status(), message: rejection.body_text() }
    }
}

impl IntoResponse for AppError {
    fn into_response(self) -> Response {
        let (status, code) = match &self {
            AppError::BadBody { status, .. } => (*status, "invalid_body"),
            AppError::Invalid(_) => (StatusCode::UNPROCESSABLE_ENTITY, "invalid_request"),
            AppError::NotFound(_) => (StatusCode::NOT_FOUND, "not_found"),
            AppError::SlotTaken => (StatusCode::CONFLICT, "slot_taken"),
            AppError::Internal(e) => {
                tracing::error!(error = format!("{e:#}"), "request failed");   // the full chain, logged once
                (StatusCode::INTERNAL_SERVER_ERROR, "internal")
            }
        };
        // Display for Internal is just "internal error": nothing from the chain reaches the client.
        (status, Json(json!({ "error": { "code": code, "message": self.to_string() } }))).into_response()
    }
}
```

These are the responses the running service gave (the 500 case aside):

```text
POST /appointments  (a new slot)            201 {"id":1,"clinic_id":4,"dentist_id":17,"patient_email":"a.osei@example.com","slot":"2027-03-01T09:30"}
POST /appointments  (the same slot again)   409 {"error":{"code":"slot_taken","message":"that dentist is already booked at that time"}}
POST /appointments  (no "slot" field)       422 {"error":{"code":"invalid_body","message":"Failed to deserialize the JSON body into the target type: missing field `slot` at line 1 column 63"}}
POST /appointments  (no Content-Type)       415 {"error":{"code":"invalid_body","message":"Expected request with `Content-Type: application/json`"}}
```

The `code` field is for client programs, which should never parse `message`. The status codes follow the same rules as Phase 8: 4xx means the client can fix it, 5xx means you have to, and only 5xx are logged as errors.

## The database: pools and migrations

A connection pool keeps a few open connections and lends one to each query. Create it once at start-up, with limits, and run migrations before serving traffic:

```rust static
#[tokio::main]
async fn main() -> anyhow::Result<()> {
    tracing_subscriber::fmt().with_env_filter(tracing_subscriber::EnvFilter::from_default_env()).init();

    let url = std::env::var("DATABASE_URL").context("DATABASE_URL must be set")?;
    let pool = SqlitePoolOptions::new()
        .max_connections(5)                          // per process: multiply by your replicas
        .acquire_timeout(Duration::from_secs(3))     // fail fast when the pool is exhausted
        .connect(&url)
        .await?;
    sqlx::migrate!().run(&pool).await?;              // the files in ./migrations, embedded at compile time

    let listener = tokio::net::TcpListener::bind("0.0.0.0:3000").await?;
    axum::serve(listener, app(AppState { pool }))
        .with_graceful_shutdown(async { let _ = tokio::signal::ctrl_c().await; })
        .await?;
    Ok(())
}
```

`axum::serve(...).with_graceful_shutdown(signal)` stops accepting connections when the signal future completes and waits for in-flight requests to finish, the same sequence as in [Tokio in practice](/learn/professional-rust/tokio-in-practice).

Migrations are numbered SQL files, created with the sqlx command-line tool (`cargo install sqlx-cli`, then `sqlx migrate add create_appointments`):

```sql
-- migrations/20270104090000_create_appointments.sql
CREATE TABLE appointments (
    id            INTEGER PRIMARY KEY,
    clinic_id     INTEGER NOT NULL,
    dentist_id    INTEGER NOT NULL,
    patient_email TEXT    NOT NULL,
    slot          TEXT    NOT NULL,              -- 'YYYY-MM-DDTHH:MM', the clinic's local time
    created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    CONSTRAINT appointments_slot_key UNIQUE (dentist_id, slot)
);

CREATE INDEX appointments_by_clinic ON appointments (clinic_id, slot, id);
```

The **unique constraint** is what really prevents double booking. A "check, then insert" in Rust code has a race: two requests both check, both see a free slot, both insert. The database enforces the constraint atomically, so the second insert fails, and the storage layer turns that failure into `SlotTaken`. Half-hour slots make a simple `UNIQUE` enough; with appointments of different lengths, PostgreSQL's exclusion constraints (`EXCLUDE USING gist (dentist_id WITH =, tsrange(starts_at, ends_at) WITH &&)`) refuse overlapping ranges in the same way. [Schema design and transactions](/learn/backend/schema-design-and-transactions) covers the reasoning.

`sqlx::migrate!()` records applied migrations in a `_sqlx_migrations` table and refuses to run if an applied file has since changed. Never edit a migration that has run in production; add a new one.

## Queries the compiler checks

sqlx's `query!` and `query_as!` macros send each query to a real database **at compile time** to check that the SQL is valid, that the columns exist, and that their types match your Rust types:

```rust static
async fn insert_appointment(pool: &SqlitePool, new: &NewAppointment) -> Result<Appointment, AppError> {
    let inserted = sqlx::query_as!(
        Appointment,
        r#"INSERT INTO appointments (clinic_id, dentist_id, patient_email, slot)
           VALUES (?, ?, ?, ?)
           RETURNING id, clinic_id, dentist_id, patient_email, slot"#,
        new.clinic_id,
        new.dentist_id,
        new.patient_email,
        new.slot,
    )
    .fetch_one(pool)
    .await;
    match inserted {
        Ok(appointment) => Ok(appointment),
        Err(sqlx::Error::Database(e)) if e.is_unique_violation() => Err(AppError::SlotTaken),
        Err(e) => Err(anyhow::Error::new(e).context("inserting an appointment").into()),
    }
}
```

Misspell a column and the **build** fails with the database's own error message; change a column from `INTEGER` to `TEXT` and every query that reads it into an `i64` stops compiling. Parameters are always sent separately from the SQL, so injection isn't possible through them. (sqlx 0.9 goes further: the non-macro `sqlx::query()` only accepts a `&'static str`, so building SQL with `format!` needs an explicit `AssertSqlSafe(...)` that reviewers will notice.)

The catch is that compiling needs a database. Locally, put `DATABASE_URL=sqlite:dev.db` in a `.env` file and run `sqlx database create && sqlx migrate run`. In CI, run `cargo sqlx prepare` locally, commit the `.sqlx/` folder it writes, and build with `SQLX_OFFLINE=true`; a CI job running `cargo sqlx prepare --check` fails when someone changes a query without updating it.

The `match` above is the storage layer translating a database error into a domain error. Match on the **constraint name** when a table has several unique constraints (`e.constraint() == Some("appointments_slot_key")`); otherwise a duplicate email might be reported as a double booking.

## Transactions

Cancelling an appointment deletes it and writes an audit record. Both must happen, or neither. `pool.begin()` returns a `Transaction` guard which, like the one you built in [Resources and API patterns](/learn/professional-rust/resources-and-api-patterns), **rolls back when dropped** unless `commit()` was called, so every early return and `?` is safe:

```rust static
async fn cancel_appointment(pool: &SqlitePool, id: i64, reason: &str) -> Result<Appointment, AppError> {
    let mut tx = pool.begin().await.map_err(|e| anyhow::Error::new(e).context("starting a transaction"))?;
    let cancelled = sqlx::query_as!(
        Appointment,
        "DELETE FROM appointments WHERE id = ? RETURNING id, clinic_id, dentist_id, patient_email, slot",
        id
    )
    .fetch_optional(&mut *tx)
    .await
    .map_err(|e| anyhow::Error::new(e).context("deleting an appointment"))?
    .ok_or(AppError::NotFound(id))?;          // returning here drops `tx`, which rolls back
    let detail = format!("appointment {id} at {}: {reason}", cancelled.slot);
    sqlx::query!("INSERT INTO audit_log (action, detail) VALUES ('cancel', ?)", detail)
        .execute(&mut *tx)
        .await
        .map_err(|e| anyhow::Error::new(e).context("writing the audit log"))?;
    tx.commit().await.map_err(|e| anyhow::Error::new(e).context("committing the cancellation"))?;
    Ok(cancelled)
}
```

Queries inside the transaction run on `&mut *tx` rather than on the pool. Keep transactions short and never wait on anything slow (an HTTP call, a user) inside one: it holds a pooled connection and, in PostgreSQL, row locks the whole time.

## Middleware with tower

Cross-cutting concerns (request ids, logging, timeouts, body limits, CORS, compression) are **layers** from the [tower](https://docs.rs/tower) ecosystem, which axum is built on. A layer wraps the whole router, or a group of routes:

```rust static
fn app(state: AppState) -> Router {
    Router::new()
        .route("/appointments", post(create_appointment))
        // ... the other routes ...
        .with_state(state)
        .layer(
            ServiceBuilder::new()                                    // the first layer listed sees the request first
                .layer(SetRequestIdLayer::x_request_id(MakeRequestUuid))
                .layer(TraceLayer::new_for_http().make_span_with(|request: &Request<Body>| {
                    let request_id = request.headers().get("x-request-id").and_then(|v| v.to_str().ok()).unwrap_or("-");
                    tracing::info_span!("request", method = %request.method(), path = request.uri().path(), request_id)
                }))
                .layer(PropagateRequestIdLayer::x_request_id())         // copy the id onto the response
                .layer(TimeoutLayer::with_status_code(StatusCode::SERVICE_UNAVAILABLE, Duration::from_secs(10)))
                .layer(RequestBodyLimitLayer::new(16 * 1024)),        // 16 KiB is plenty for a booking
        )
}
```

Every request gets an `x-request-id` (generated, or kept from the caller), every log line inside the request carries it, and the response returns it, so a support ticket quoting the id finds the logs. Order matters: the request id must be set before the trace span reads it. axum also applies a 2 MB body limit by default (`DefaultBodyLimit`); set your own to what the endpoint needs. Authentication works the same way, with a layer or an extractor that checks the token, following [Authentication and security](/learn/backend/authentication-and-security).

## Pagination

The clinic's screen asks for one day's appointments, 20 at a time. **Offset** pagination (`LIMIT 20 OFFSET 40`) is easy but slow on big tables (the database still walks the skipped rows) and unstable: if an appointment is booked earlier in the day between two page loads, everything shifts by one and the receptionist sees a row twice. **Keyset** (cursor) pagination asks for rows *after the last one you saw*:

```sql
SELECT id, clinic_id, dentist_id, patient_email, slot FROM appointments
WHERE clinic_id = ? AND slot BETWEEN ? AND ? AND (slot, id) > (?, ?)
ORDER BY slot, id
LIMIT ?
```

The response includes a `next` cursor built from the last row's `(slot, id)`, and the index on `(clinic_id, slot, id)` makes each page as fast as the first. The `id` breaks ties between appointments in the same slot with different dentists, so no row is skipped or repeated. You'll implement the logic in the exercises.

## Idempotency keys

The phone app books, the network drops before the response arrives, and the app retries. Without care that's two bookings. The fix, from [Schema design and transactions](/learn/backend/schema-design-and-transactions), is an `Idempotency-Key` header: the client generates a unique key per *intended* booking and sends it on every retry. The server stores the key with the response:

- a **new key**: mark it "in progress", do the work, store the response;
- the **same key and the same request**: return the stored response without doing the work again;
- the same key while the first request is **still running**: 409, try again shortly;
- the same key with a **different request body**: refuse (422), because the client has a bug;
- if the work failed with a 5xx, forget the key so a retry can succeed.

In production the keys live in a database table with a `UNIQUE` key and an expiry (24 hours is common), so every replica sees them. The last exercise builds the logic in memory.

## Testing the service

Three levels of tests, as in Phase 8:

- **Unit tests** for validation, error mapping and business rules: plain Rust, no HTTP or database (the exercises below).
- **Router tests** that send requests to the app in memory, with no network, using `tower::ServiceExt::oneshot`: the equivalent of FastAPI's `TestClient`.
- **Database tests** with `#[sqlx::test]`, which gives each test a fresh database with the migrations applied, and throws it away afterwards.

```rust static
#[cfg(test)]
mod tests {
    use super::*;
    use http_body_util::BodyExt;
    use tower::ServiceExt;

    async fn send(app: &Router, request: Request<Body>) -> (StatusCode, serde_json::Value) {
        let response = app.clone().oneshot(request).await.unwrap();
        let status = response.status();
        let bytes = response.into_body().collect().await.unwrap().to_bytes();
        (status, serde_json::from_slice(&bytes).unwrap_or(serde_json::Value::Null))
    }

    fn post_json(uri: &str, body: serde_json::Value) -> Request<Body> {
        Request::post(uri).header("content-type", "application/json").body(Body::from(body.to_string())).unwrap()
    }

    #[sqlx::test]
    async fn books_then_refuses_the_same_slot(pool: SqlitePool) {
        let app = app(AppState { pool });
        let booking = json!({ "clinic_id": 4, "dentist_id": 17, "patient_email": "A.Osei@example.com", "slot": "2027-03-01T09:30" });

        let (status, body) = send(&app, post_json("/appointments", booking.clone())).await;
        assert_eq!(status, StatusCode::CREATED);
        assert_eq!(body["patient_email"], "a.osei@example.com");

        let (status, body) = send(&app, post_json("/appointments", booking)).await;
        assert_eq!(status, StatusCode::CONFLICT);
        assert_eq!(body["error"]["code"], "slot_taken");
    }
}
```

The local test suite for this service (double booking, validation, a cancellation with its audit row, and walking a day page by page) ran in 0.02 seconds. Add a test that sends two bookings for the same slot **concurrently** with `tokio::join!` and checks that exactly one gets 201: that's the test that proves the race is handled by the constraint rather than by luck.

## Observability and operations

- **Logs**: the `TraceLayer` span gives every request a line with method, path, status and latency; set `RUST_LOG=info,tower_http=debug` to see them. In production, `tracing_subscriber::fmt().json()` for your log platform.
- **Metrics**: rate, errors and duration per route, exactly as in [Observability](/learn/backend/observability). The `metrics` crate with a Prometheus exporter, or OpenTelemetry through `tracing-opentelemetry`, are the usual choices.
- **Health**: `/healthz` answers if the process is alive (liveness); `/readyz` runs `SELECT 1` on the pool and returns 503 if the database is unreachable (readiness), so the load balancer stops sending traffic to an instance that can't serve it.
- **Pool sizing**: five connections per process across ten replicas is fifty connections; check the database's limit before scaling out.

## Common mistakes

- **Check-then-insert for uniqueness.** It races. Let a constraint decide, and map its error.
- **Returning `sqlx::Error` (or its message) to the client.** It can contain SQL, table names and host names. Map it, log it once, return a generic 500.
- **Holding a transaction open across slow work.** It pins a connection and holds locks.
- **`/:id` route syntax** from older tutorials; axum 0.8 uses `/{id}`.
- **Creating a pool per request**, or no `acquire_timeout`, so an exhausted pool makes requests hang instead of failing fast.
- **Offset pagination on a large, changing table.**
- **No body limit** on endpoints that accept uploads, or a timeout so long that slow clients tie up the server.
- **Building SQL with `format!`** from request data. Use parameters; sqlx 0.9 makes the unsafe path deliberately awkward.

## How it's done at work

A typical Rust service repository has `src/main.rs` (configuration, pool, router, serve), `src/routes/` (thin handlers), `src/domain/` (types and rules, no axum or sqlx imports), `src/db/` (queries), `migrations/` and a committed `.sqlx/` folder. CI runs `cargo fmt --check`, `cargo clippy -- -D warnings`, `cargo test` against a real database container, and `cargo sqlx prepare --check` (see [Shipping Rust](/learn/professional-rust/shipping-rust)).

What reviewers look for: Is every input validated into a type before use? Does every error map to the right status without leaking internals? Are uniqueness and money rules enforced by the database, not only by Rust code? Are transactions short? Is there a timeout on every outbound call and a body limit on every inbound route? Do the tests cover the conflict and retry paths, not just the happy path?

## Practice

:::exercise prust-web-validate Validate a booking request
Write `TryFrom<RawBooking> for NewBooking`, used through `#[serde(try_from = "RawBooking")]`. The clinic is open 08:00 to 18:00 and books half-hour slots. Rules:

- `clinic_id` must be at least 1;
- `patient_email` is trimmed and lower-cased; it must contain exactly one `@`, with something before it, and a domain after it that contains a `.` and doesn't start or end with one;
- `slot` must be exactly `YYYY-MM-DDTHH:MM` (digits where the letters are, `-`, `T` and `:` in their places), with minutes `00` or `30`, and start no earlier than `08:00` and no later than `17:30`.

Return a `String` error that names the field (`"clinic_id ..."`, `"patient_email ..."`, `"slot ..."`): serde includes it in the deserialisation error, and the tests look for it there.

@@starter
use serde::Deserialize;

#[derive(Debug, Deserialize)]
struct RawBooking {
    clinic_id: u32,
    patient_email: String,
    slot: String,
}

#[derive(Debug, Deserialize, PartialEq)]
#[serde(try_from = "RawBooking")]
struct NewBooking {
    clinic_id: u32,
    patient_email: String,
    slot: String,
}

impl TryFrom<RawBooking> for NewBooking {
    type Error = String;

    fn try_from(raw: RawBooking) -> Result<Self, String> {
        todo!()
    }
}

@@solution
use serde::Deserialize;

#[derive(Debug, Deserialize)]
struct RawBooking {
    clinic_id: u32,
    patient_email: String,
    slot: String,
}

#[derive(Debug, Deserialize, PartialEq)]
#[serde(try_from = "RawBooking")]
struct NewBooking {
    clinic_id: u32,
    patient_email: String,
    slot: String,
}

fn valid_email(email: &str) -> bool {
    let Some((user, domain)) = email.split_once('@') else {
        return false;
    };
    !user.is_empty()
        && !domain.contains('@')
        && domain.contains('.')
        && !domain.starts_with('.')
        && !domain.ends_with('.')
}

fn valid_slot(slot: &str) -> bool {
    let bytes = slot.as_bytes();
    if bytes.len() != 16 {
        return false;
    }
    for (i, &b) in bytes.iter().enumerate() {
        let ok = match i {
            4 | 7 => b == b'-',
            10 => b == b'T',
            13 => b == b':',
            _ => b.is_ascii_digit(),
        };
        if !ok {
            return false;
        }
    }
    let minutes = &slot[14..16];
    (minutes == "00" || minutes == "30") && ("08:00"..="17:30").contains(&&slot[11..16])
}

impl TryFrom<RawBooking> for NewBooking {
    type Error = String;

    fn try_from(raw: RawBooking) -> Result<Self, String> {
        if raw.clinic_id == 0 {
            return Err("clinic_id must be at least 1".to_string());
        }
        let email = raw.patient_email.trim().to_lowercase();
        if !valid_email(&email) {
            return Err(format!("patient_email {:?} isn't a valid address", raw.patient_email));
        }
        if !valid_slot(&raw.slot) {
            return Err(format!("slot {:?} must be a half-hour slot between 08:00 and 17:30, like 2027-03-01T09:30", raw.slot));
        }
        Ok(NewBooking { clinic_id: raw.clinic_id, patient_email: email, slot: raw.slot })
    }
}

@@tests
fn parse(clinic: u32, email: &str, slot: &str) -> Result<NewBooking, String> {
    let json = serde_json::json!({ "clinic_id": clinic, "patient_email": email, "slot": slot });
    serde_json::from_value::<NewBooking>(json).map_err(|e| e.to_string())
}

/// A valid booking, with the email normalised
#[test]
fn valid() {
    assert_eq!(
        parse(4, "  A.Osei@Example.COM ", "2027-03-01T09:30"),
        Ok(NewBooking { clinic_id: 4, patient_email: "a.osei@example.com".into(), slot: "2027-03-01T09:30".into() })
    );
    assert!(parse(1, "x@y.co", "2027-12-31T08:00").is_ok(), "08:00 is the first slot");
    assert!(parse(1, "x@y.co", "2027-12-31T17:30").is_ok(), "17:30 is the last slot");
}

/// Bad emails are refused, and the error names the field
#[test]
fn emails() {
    for email in ["nobody", "@example.com", "a@b@example.com", "a@localhost", "a@.example.com", "a@example.", ""] {
        let err = parse(4, email, "2027-03-01T09:30").expect_err(email);
        assert!(err.contains("patient_email"), "{email:?}: {err}");
    }
}

/// Slots must be well-formed half hours within opening times
#[test]
fn slots() {
    for slot in ["2027-03-01T09:15", "2027-03-01T07:30", "2027-03-01T18:00", "2027-3-1T9:30", "2027-03-01 09:30", "2027-03-01T09:30Z", "abcd-ef-ghTij:kl", ""] {
        let err = parse(4, "a@b.com", slot).expect_err(slot);
        assert!(err.contains("slot"), "{slot:?}: {err}");
    }
}

/// clinic_id 0 is refused; missing fields still fail
#[test]
fn other_fields() {
    assert!(parse(0, "a@b.com", "2027-03-01T09:30").unwrap_err().contains("clinic_id"));
    let missing = serde_json::from_str::<NewBooking>(r#"{"clinic_id": 1, "patient_email": "a@b.com"}"#);
    assert!(missing.unwrap_err().to_string().contains("slot"));
}

@@hint
Write two helpers, `valid_email(&str) -> bool` and `valid_slot(&str) -> bool`, and test them on the failing examples one at a time.

@@hint
For the slot, walk `slot.as_bytes()` with `enumerate()`: positions 4 and 7 must be `-`, 10 must be `T`, 13 must be `:`, the rest digits. Then compare the `HH:MM` text: `("08:00"..="17:30").contains(&&slot[11..16])` works because zero-padded times sort as text.
:::

:::exercise prust-web-errors From database errors to HTTP responses
The storage layer reports `StoreError`s. Write:

1. `impl From<StoreError> for BookingError`: a `UniqueViolation` on the constraint `"appointments_slot_key"` is `SlotTaken`; `PoolTimedOut` is `Busy`; **anything else** (another constraint, a lost connection) is `Storage`, keeping the original as its source.
2. `to_response(error: &BookingError, request_id: &str) -> (u16, serde_json::Value)` returning the status and a body `{"error": {"code": ..., "message": ..., "request_id": ...}}`:

| Error | Status | code | message |
| --- | --- | --- | --- |
| `NotFound(id)` | 404 | `not_found` | the error's `Display` |
| `SlotTaken` | 409 | `slot_taken` | the error's `Display` |
| `Busy` | 503 | `busy` | the error's `Display` |
| `Storage(_)` | 500 | `internal` | `internal error` (nothing from the source) |

@@starter
use serde_json::json;
use thiserror::Error;

#[derive(Debug, Error)]
enum StoreError {
    #[error("unique constraint {constraint} violated")]
    UniqueViolation { constraint: String },
    #[error("connection pool timed out after {0} ms")]
    PoolTimedOut(u64),
    #[error("connection to {host} lost")]
    ConnectionLost { host: String },
}

#[derive(Debug, Error)]
enum BookingError {
    #[error("appointment {0} doesn't exist")]
    NotFound(u64),
    #[error("that dentist is already booked at that time")]
    SlotTaken,
    #[error("the booking service is busy, please try again shortly")]
    Busy,
    #[error("storage failure")]
    Storage(#[source] StoreError),
}

impl From<StoreError> for BookingError {
    fn from(error: StoreError) -> Self {
        todo!()
    }
}

fn to_response(error: &BookingError, request_id: &str) -> (u16, serde_json::Value) {
    todo!()
}

@@solution
use serde_json::json;
use thiserror::Error;

#[derive(Debug, Error)]
enum StoreError {
    #[error("unique constraint {constraint} violated")]
    UniqueViolation { constraint: String },
    #[error("connection pool timed out after {0} ms")]
    PoolTimedOut(u64),
    #[error("connection to {host} lost")]
    ConnectionLost { host: String },
}

#[derive(Debug, Error)]
enum BookingError {
    #[error("appointment {0} doesn't exist")]
    NotFound(u64),
    #[error("that dentist is already booked at that time")]
    SlotTaken,
    #[error("the booking service is busy, please try again shortly")]
    Busy,
    #[error("storage failure")]
    Storage(#[source] StoreError),
}

impl From<StoreError> for BookingError {
    fn from(error: StoreError) -> Self {
        match error {
            StoreError::UniqueViolation { constraint } if constraint == "appointments_slot_key" => BookingError::SlotTaken,
            StoreError::PoolTimedOut(_) => BookingError::Busy,
            other => BookingError::Storage(other),
        }
    }
}

fn to_response(error: &BookingError, request_id: &str) -> (u16, serde_json::Value) {
    let (status, code, message) = match error {
        BookingError::NotFound(_) => (404, "not_found", error.to_string()),
        BookingError::SlotTaken => (409, "slot_taken", error.to_string()),
        BookingError::Busy => (503, "busy", error.to_string()),
        BookingError::Storage(_) => (500, "internal", "internal error".to_string()),
    };
    (status, json!({ "error": { "code": code, "message": message, "request_id": request_id } }))
}

@@tests
use std::error::Error as _;

fn unique(constraint: &str) -> StoreError {
    StoreError::UniqueViolation { constraint: constraint.into() }
}

/// The slot constraint becomes SlotTaken, a 409
#[test]
fn slot_taken() {
    let e = BookingError::from(unique("appointments_slot_key"));
    assert!(matches!(e, BookingError::SlotTaken));
    let (status, body) = to_response(&e, "req-1");
    assert_eq!(status, 409);
    assert_eq!(body["error"]["code"], "slot_taken");
    assert_eq!(body["error"]["message"], "that dentist is already booked at that time");
    assert_eq!(body["error"]["request_id"], "req-1");
}

/// Another unique constraint is NOT a double booking
#[test]
fn other_constraint() {
    let e = BookingError::from(unique("patients_email_key"));
    assert!(matches!(e, BookingError::Storage(_)), "only appointments_slot_key means the slot is taken");
    assert_eq!(e.source().unwrap().to_string(), "unique constraint patients_email_key violated", "keep the cause as the source");
}

/// A pool timeout is a 503 the client may retry
#[test]
fn busy() {
    let (status, body) = to_response(&BookingError::from(StoreError::PoolTimedOut(3000)), "req-2");
    assert_eq!(status, 503);
    assert_eq!(body["error"]["code"], "busy");
}

/// Storage failures are a 500 that leaks nothing
#[test]
fn internal() {
    let e = BookingError::from(StoreError::ConnectionLost { host: "db-eu-west-2.internal".into() });
    let (status, body) = to_response(&e, "req-3");
    assert_eq!(status, 500);
    assert_eq!(body, json!({ "error": { "code": "internal", "message": "internal error", "request_id": "req-3" } }));
}

/// Not found carries the id in its message
#[test]
fn not_found() {
    let (status, body) = to_response(&BookingError::NotFound(812), "req-4");
    assert_eq!(status, 404);
    assert_eq!(body["error"]["message"], "appointment 812 doesn't exist");
}

@@hint
In `from`, a match guard checks the constraint name: `StoreError::UniqueViolation { constraint } if constraint == "appointments_slot_key" => BookingError::SlotTaken`. The catch-all arm `other => BookingError::Storage(other)` keeps the cause.

@@hint
In `to_response`, match to a `(status, code, message)` triple first, then build the body once with `json!`.
:::

:::exercise prust-web-pagination Keyset pagination
Implement the clinic-day listing's paging in memory, the way the SQL query does it. `appointments` may be in any order; pages are in `(slot, id)` order.

- `page(appointments: &[Appointment], after: Option<&str>, limit: usize) -> Result<Page, PageError>`
- the cursor is the text `"<slot>~<id>"` of the last appointment on the previous page; return the first `limit` appointments that come **after** it in `(slot, id)` order (all of them from the start when `after` is `None`);
- `next` is the cursor of the last item **if more appointments follow it**, otherwise `None`;
- a cursor that doesn't split on `~` into a slot and a number is `PageError::BadCursor`; a `limit` of 0 or over 100 is `PageError::BadLimit`.

Because the cursor is a position in the order rather than a count, a booking added on an earlier page between two requests can't make a row appear twice.

@@starter
#[derive(Debug, Clone, PartialEq)]
struct Appointment {
    id: u64,
    slot: String,
}

#[derive(Debug, PartialEq)]
struct Page {
    items: Vec<Appointment>,
    next: Option<String>,
}

#[derive(Debug, PartialEq)]
enum PageError {
    BadCursor,
    BadLimit,
}

fn page(appointments: &[Appointment], after: Option<&str>, limit: usize) -> Result<Page, PageError> {
    todo!()
}

@@solution
#[derive(Debug, Clone, PartialEq)]
struct Appointment {
    id: u64,
    slot: String,
}

#[derive(Debug, PartialEq)]
struct Page {
    items: Vec<Appointment>,
    next: Option<String>,
}

#[derive(Debug, PartialEq)]
enum PageError {
    BadCursor,
    BadLimit,
}

fn parse_cursor(cursor: &str) -> Result<(String, u64), PageError> {
    let (slot, id) = cursor.split_once('~').ok_or(PageError::BadCursor)?;
    let id = id.parse().map_err(|_| PageError::BadCursor)?;
    Ok((slot.to_string(), id))
}

fn page(appointments: &[Appointment], after: Option<&str>, limit: usize) -> Result<Page, PageError> {
    if limit == 0 || limit > 100 {
        return Err(PageError::BadLimit);
    }
    let after = after.map(parse_cursor).transpose()?;
    let mut sorted: Vec<&Appointment> = appointments.iter().collect();
    sorted.sort_by(|a, b| (&a.slot, a.id).cmp(&(&b.slot, b.id)));
    let remaining: Vec<&Appointment> = sorted
        .into_iter()
        .filter(|a| match &after {
            None => true,
            Some((slot, id)) => (&a.slot, a.id) > (slot, *id),
        })
        .collect();
    let items: Vec<Appointment> = remaining.iter().take(limit).map(|a| (*a).clone()).collect();
    let next = if remaining.len() > limit {
        items.last().map(|a| format!("{}~{}", a.slot, a.id))
    } else {
        None
    };
    Ok(Page { items, next })
}

@@tests
fn appt(id: u64, time: &str) -> Appointment {
    Appointment { id, slot: format!("2027-03-01T{time}") }
}

fn day() -> Vec<Appointment> {
    vec![appt(5, "11:30"), appt(1, "09:00"), appt(3, "09:30"), appt(2, "09:00"), appt(4, "10:00")]
}

/// The first page, in (slot, id) order, with a cursor
#[test]
fn first_page() {
    let p = page(&day(), None, 2).unwrap();
    assert_eq!(p.items, vec![appt(1, "09:00"), appt(2, "09:00")]);
    assert_eq!(p.next.as_deref(), Some("2027-03-01T09:00~2"));
}

/// Walking every page returns each appointment exactly once, and the last page has no cursor
#[test]
fn walk() {
    let data = day();
    let mut seen = Vec::new();
    let mut cursor: Option<String> = None;
    for _ in 0..10 {
        let p = page(&data, cursor.as_deref(), 2).unwrap();
        seen.extend(p.items.iter().map(|a| a.id));
        cursor = p.next;
        if cursor.is_none() {
            break;
        }
    }
    assert_eq!(seen, vec![1, 2, 3, 4, 5]);
    assert_eq!(page(&data, None, 5).unwrap().next, None, "nothing follows the last item");
}

/// A booking added earlier in the day between requests causes no duplicates
#[test]
fn stable_under_inserts() {
    let mut data = day();
    let first = page(&data, None, 2).unwrap();
    data.push(appt(6, "08:30"));
    let second = page(&data, first.next.as_deref(), 2).unwrap();
    let ids: Vec<u64> = second.items.iter().map(|a| a.id).collect();
    assert_eq!(ids, vec![3, 4]);
}

/// Bad cursors and limits are errors
#[test]
fn errors() {
    assert_eq!(page(&day(), Some("2027-03-01T09:00"), 2), Err(PageError::BadCursor));
    assert_eq!(page(&day(), Some("2027-03-01T09:00~two"), 2), Err(PageError::BadCursor));
    assert_eq!(page(&day(), None, 0), Err(PageError::BadLimit));
    assert_eq!(page(&day(), None, 101), Err(PageError::BadLimit));
    assert_eq!(page(&[], None, 10), Ok(Page { items: vec![], next: None }));
}

@@hint
Tuples compare element by element, so `(&a.slot, a.id) > (slot, *id)` is exactly "comes after the cursor". Sort with the same key: `sort_by(|a, b| (&a.slot, a.id).cmp(&(&b.slot, b.id)))`.

@@hint
Collect everything after the cursor, take `limit` of it, and set `next` only if more than `limit` remained.
:::

:::exercise prust-web-idempotency Idempotency keys
Make booking safe to retry. `IdempotencyStore` remembers each key with a **fingerprint** of the request body and, once finished, the response. Write

`handle(&self, key: Option<&str>, body: &str, create: impl FnOnce() -> (u16, String)) -> (u16, String)`

where `create` does the real work (books the appointment) and returns the status and body to send:

- no key: `(400, "Idempotency-Key header is required")`, without calling `create`;
- a **new** key: record it as in progress, call `create` **without holding the lock** (other keys mustn't wait), then store the response. If the status is 500 or more, forget the key instead, so a retry can try again;
- a key that's **finished**, with the same body: return the stored response, without calling `create`;
- a key whose request is **still in progress**: `(409, "a request with this key is in progress")`;
- a known key with a **different** body: `(422, "Idempotency-Key reused with a different request")`.

Use the body text itself as the fingerprint (a real service would store a hash).

@@starter
use std::collections::HashMap;
use std::sync::Mutex;

enum Entry {
    InProgress { fingerprint: String },
    Done { fingerprint: String, response: (u16, String) },
}

#[derive(Default)]
struct IdempotencyStore {
    entries: Mutex<HashMap<String, Entry>>,
}

impl IdempotencyStore {
    fn handle(&self, key: Option<&str>, body: &str, create: impl FnOnce() -> (u16, String)) -> (u16, String) {
        todo!()
    }
}

@@solution
use std::collections::HashMap;
use std::sync::Mutex;

enum Entry {
    InProgress { fingerprint: String },
    Done { fingerprint: String, response: (u16, String) },
}

#[derive(Default)]
struct IdempotencyStore {
    entries: Mutex<HashMap<String, Entry>>,
}

impl IdempotencyStore {
    fn handle(&self, key: Option<&str>, body: &str, create: impl FnOnce() -> (u16, String)) -> (u16, String) {
        let Some(key) = key else {
            return (400, "Idempotency-Key header is required".to_string());
        };
        {
            let mut entries = self.entries.lock().unwrap();
            match entries.get(key) {
                Some(Entry::InProgress { fingerprint } | Entry::Done { fingerprint, .. }) if fingerprint != body => {
                    return (422, "Idempotency-Key reused with a different request".to_string());
                }
                Some(Entry::InProgress { .. }) => return (409, "a request with this key is in progress".to_string()),
                Some(Entry::Done { response, .. }) => return response.clone(),
                None => {
                    entries.insert(key.to_string(), Entry::InProgress { fingerprint: body.to_string() });
                }
            }
        } // the lock is released here, before the slow work

        let response = create();

        let mut entries = self.entries.lock().unwrap();
        if response.0 >= 500 {
            entries.remove(key);
        } else {
            entries.insert(key.to_string(), Entry::Done { fingerprint: body.to_string(), response: response.clone() });
        }
        response
    }
}

@@tests
use std::sync::atomic::{AtomicUsize, Ordering};
use std::thread;
use std::time::Duration;

const BODY: &str = r#"{"clinic_id":4,"slot":"2027-03-01T09:30"}"#;

/// A retry with the same key gets the same response, and books only once
#[test]
fn replays() {
    let store = IdempotencyStore::default();
    let calls = AtomicUsize::new(0);
    let book = || {
        let n = calls.fetch_add(1, Ordering::SeqCst) + 1;
        (201, format!("booking {n}"))
    };
    assert_eq!(store.handle(Some("k1"), BODY, book), (201, "booking 1".to_string()));
    assert_eq!(store.handle(Some("k1"), BODY, book), (201, "booking 1".to_string()));
    assert_eq!(calls.load(Ordering::SeqCst), 1);
    assert_eq!(store.handle(Some("k2"), BODY, book), (201, "booking 2".to_string()), "a new key is a new booking");
}

/// A missing key is refused; a reused key with another body is refused
#[test]
fn refusals() {
    let store = IdempotencyStore::default();
    assert_eq!(store.handle(None, BODY, || panic!("create must not run")).0, 400);
    store.handle(Some("k1"), BODY, || (201, "ok".into()));
    let other = r#"{"clinic_id":4,"slot":"2027-03-01T10:00"}"#;
    assert_eq!(store.handle(Some("k1"), other, || panic!("create must not run")), (422, "Idempotency-Key reused with a different request".to_string()));
}

/// A 5xx isn't remembered, so the retry runs again
#[test]
fn server_errors_can_be_retried() {
    let store = IdempotencyStore::default();
    assert_eq!(store.handle(Some("k1"), BODY, || (503, "database busy".into())).0, 503);
    assert_eq!(store.handle(Some("k1"), BODY, || (201, "booked".into())), (201, "booked".to_string()));
    assert_eq!(store.handle(Some("k1"), BODY, || panic!("already booked")), (201, "booked".to_string()));
}

/// Eight simultaneous retries of one request book exactly once
#[test]
fn concurrent_retries() {
    let store = IdempotencyStore::default();
    let calls = AtomicUsize::new(0);
    let responses: Vec<(u16, String)> = thread::scope(|s| {
        let handles: Vec<_> = (0..8)
            .map(|_| {
                s.spawn(|| {
                    store.handle(Some("k1"), BODY, || {
                        calls.fetch_add(1, Ordering::SeqCst);
                        thread::sleep(Duration::from_millis(50));
                        (201, "booked".into())
                    })
                })
            })
            .collect();
        handles.into_iter().map(|h| h.join().unwrap()).collect()
    });
    assert_eq!(calls.load(Ordering::SeqCst), 1, "only one request may do the work");
    for (status, _) in &responses {
        assert!(*status == 201 || *status == 409, "unexpected status {status}");
    }
    assert!(responses.iter().any(|(s, _)| *s == 201));
}

/// Other keys aren't blocked while one request is working
#[test]
fn lock_not_held_during_work() {
    let store = IdempotencyStore::default();
    thread::scope(|s| {
        s.spawn(|| store.handle(Some("slow"), BODY, || {
            thread::sleep(Duration::from_millis(300));
            (201, "slow".into())
        }));
        thread::sleep(Duration::from_millis(50));
        let start = std::time::Instant::now();
        store.handle(Some("fast"), BODY, || (201, "fast".into()));
        assert!(start.elapsed() < Duration::from_millis(200), "the lock was held while another request worked");
    });
}

@@hint
Do the bookkeeping in a block that holds the lock: `match entries.get(key)` with arms for a different fingerprint (422), `InProgress` (409), `Done` (replay) and `None` (insert `InProgress`). Let the block end so the guard drops, then call `create()`.

@@hint
`Some(Entry::InProgress { fingerprint } | Entry::Done { fingerprint, .. }) if fingerprint != body` matches either variant with a different body in one arm. After `create()`, lock again and either `remove` the key (status ≥ 500) or insert `Entry::Done`.
:::

:::quiz prust-web-check Quick check
? Two receptionists book the same dentist and slot within a millisecond. Which design guarantees only one booking succeeds?
- [ ] Check in Rust whether the slot is free, then insert
- [x] A UNIQUE constraint on (dentist_id, slot), with its violation mapped to 409
- [ ] A Mutex around the handler
> Check-then-insert races, and a Mutex only works in one process. The database enforces the constraint for every replica at once.

? Your handler is `async fn create(Json(body): Json<NewAppointment>, State(s): State<AppState>)` and it won't compile. Why?
- [ ] State must be the first argument
- [x] The body extractor must be the last argument
- [ ] Json can't be destructured
> The body can be read only once, so only the last extractor may consume it. `#[axum::debug_handler]` explains errors like this.

? Where should a `sqlx::Error` caused by a dropped database connection be logged?
- [ ] In the storage function, the service and the handler
- [x] Once, where it's turned into the 500 response, with its full chain
- [ ] Nowhere: the client gets the message
> Log once at the boundary; return a generic message and a request id.

? Why does the CI job set `SQLX_OFFLINE=true` and run `cargo sqlx prepare --check`?
- [ ] To skip the tests
- [x] So `query!` can compile without a database, using the committed `.sqlx` data, and fail if a query changed without it being updated
- [ ] To use SQLite in CI
> The macros normally ask a live database; offline data lets CI build reproducibly.

? A phone app retries a booking after a timeout. The first request had actually succeeded. What should the second request get?
- [ ] A second booking
- [ ] 409, because the slot is now taken
- [x] The same 201 response as the first, replayed from the idempotency store
> The client can't tell a lost response from a failed request; an idempotency key makes the retry safe.
:::

## What's next

You have a service that is correct under concurrency, testable and observable. [Unsafe Rust and FFI](/learn/professional-rust/unsafe-and-ffi) goes below safe Rust, to C libraries and hardware; then [Performance and profiling](/learn/professional-rust/performance-and-profiling) shows how to find out where a service like this spends its time. In Phase 12, [Serving models in production](/learn/rust-for-ml/serving-models-in-production) puts an ML model behind the same kind of API.
