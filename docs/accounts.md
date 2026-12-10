# Visitor accounts and NFC visit links (prototype, stored by the API)

Status 10 December 2026: written and tested with automated tests, the web page served by a local
API, and an Android build with its unit tests. **The app has not been run against the API on a
phone or emulator**, and nothing has been tested over Tailscale. Prototype for the project's
test network only.

## Decisions and scope changes

- **9 December 2026:** visitors must create an account (name, email, password) and log in
  before they see recommendations, on the web and in the Android app. This changes the
  proposal's account-free visitor flow (`Docs/IoTChallenge.pdf`, README, `AGENTS.md`).
- **10 December 2026:** accounts move from the browser/phone to the API, in SQLite. The app also
  **links each NFC check-in session to the account**, so the API can count how many *different
  people* used the check-in. Before, a session was an anonymous 8-byte random code. This is a
  second privacy scope change: a server now knows which account made which check-in visit, and
  `AGENTS.md` says to avoid persistent visitor tracking. Public output is totals only (see
  below). **The rest of the team should approve both changes**, and the proposal text and
  `AGENTS.md` should be updated if they stay.

Unchanged: the station's reader still receives only the activity and the random session code,
never the account; check-ins are never added to the people (occupancy) estimate; an anonymous
exit crossing is never used to end anyone's session.

## API endpoints

All JSON. Errors use the same English messages as the web and the app.

| Method | Path | Auth | Result |
|---|---|---|---|
| POST | `/auth/register` `{name, email, password}` | – | 201 `{token, account{name, email}}`; 422 `{detail, errors{field: message}}`; 409 email taken |
| POST | `/auth/login` `{email, password}` | – | 200 as above; 401 `Email or password is incorrect.` (same for unknown email) |
| POST | `/auth/logout` | Bearer | 204, token revoked |
| GET | `/auth/me` | Bearer | `{name, email}`; 401 when the token is unknown or expired |
| DELETE | `/auth/me` | Bearer | 204: deletes the account, its tokens and its visit links |
| POST | `/me/visits` `{session}` | Bearer | links a 16-hex check-in session to the account: 201 new, 200 already yours, 409 another account's, 422 invalid |
| GET | `/me/visits?station_id=NM-01` | Bearer | your own check-in events |
| GET | `/stations/{id}/checkins/summary?hours=24` | – | totals only: `checked_in_now`, `visits`, `people` (distinct accounts in the window), `unlinked_visits`, `people_total`, `by_activity`, and the tap–crossing match: `with_activity_inside`, `with_activity_by_activity`, `taps_matched`, `taps_unmatched`, `match_window_s` ([check-in](checkin.md)) |

`checked_in_now` counts sessions whose last event is an entry less than 4 hours old (the session
expiry). The summary carries a note that it is not an occupancy estimate.

## What is stored

API, SQLite file `NM_ACCOUNTS_DB` (Docker: `/data/accounts.sqlite3` on the `accounts-data`
volume; without the variable, memory only, lost on restart):

| Table | Content |
|---|---|
| `users` | id, normalised email, name, random salt, PBKDF2-HMAC-SHA256 hash (600 000 iterations, `NM_PASSWORD_ITERATIONS`), creation time |
| `tokens` | SHA-256 of each bearer token (never the token), user, expiry (30 days) |
| `visit_links` | check-in session → user, link time. Deleted with the account |

The check-in events themselves stay in InfluxDB (`nm_checkin`) as before, without the account.
After an account is deleted, its visits remain as anonymous visits and no longer count as a
person.

Clients keep only the session: web `localStorage` key `nm.session.v2` `{token, name, email}`,
app `SharedPreferences` `nm.session.v2`. The password is never stored on the client. Old local
accounts (`nm.accounts.v1`, `nm.session.v1`, with password hashes) are deleted on first start.
The app queues sessions to link (`pending_links` in the check-in preferences) and retries when a
screen opens; queued links are dropped on log out so they are never linked to another account.

To delete an account: "Delete my account" in the page footer (web) or at the bottom of the
recommendations screen (app).

## Running it

- API with a persistent account file:
  `NM_ACCOUNTS_DB=data/accounts.sqlite3 uvicorn naturematch.service.api.app:app --port 8000`,
  or `docker compose -f deploy/docker/compose.yml up --build`. Open `/index.html` (the web is
  served by the API, so it uses the same origin and needs no API address).
- Android: the API address is fixed at build time. Put the HTTPS address in
  `android/local.properties` (git-ignored), for example
  `naturematch.apiUrl=https://<machine>.<tailnet>.ts.net`. Without it the app is built with the
  placeholder `https://naturematch-api.example.ts.net` and cannot connect. Android blocks plain
  HTTP for this app, so serve the API over HTTPS, e.g. with Tailscale Serve on the API host:
  `tailscale serve --bg 8000` (needs HTTPS certificates enabled for the tailnet). Not yet tried.

## Security limits

Plain HTTP is acceptable only on the isolated test network: tokens and passwords travel in the
clear. Beyond that, use HTTPS (Tailscale Serve gives HTTPS inside the tailnet). Missing before
real use: rate limiting of login attempts, password reset, email verification, a privacy notice
for the stored email and visit links, a retention period for visit links, and the team's
approval of the scope changes above.

## Files

- API: `src/naturematch/service/accounts.py` (store, hashing, tokens, links),
  `service/checkin_summary.py` (totals), `service/api/accounts_routes.py` (endpoints).
- Web: `src/naturematch/web/static/auth.js` (calls the API, page guard, log out, delete),
  `login.html`, `login.js`. `index.html` and `feedback.html` load `auth.js` with
  `data-require-login`.
- Android: `Api.kt` (HTTP client), `Accounts.kt` (`AccountRules`, `AccountStore`),
  `VisitLinks.kt`, `LoginActivity`, `HomeActivity` (log out, delete), `CheckinStore`
  (pending links).

## Checks run (10 December 2026)

- `pytest`: 174 passed, 4 skipped. `tests/integration/test_accounts_api.py` covers register,
  login, me, logout, identical errors for unknown email and wrong password, no plain passwords or
  tokens in the database, distinct-people counting without identities in the summary, deletion
  making visits anonymous, link validation, session expiry and the window, and persistence
  across a restart.
- Web against a local API (memory storage, simulated readings): logged in with a server token,
  "Hi, name" shown, NFC totals shown on the card.
- Android: `assembleDebug`, 17 unit tests (validation messages, API error bodies, live parsing)
  and lint passed. Not run on a device or emulator.
