# Visitor accounts (prototype, stored on the device)

Status 9 December 2026: written and tested in a browser and on an Android emulator (details
below). **Prototype only. It is not real security and has no server.**

## Decision and scope change

On 9 December 2026 the team decided that visitors must create an account (name, email and
password) and log in before they see recommendations, on both the web UI and the Android app.

This **changes the scope of the proposal**. `Docs/IoTChallenge.pdf`, the README and `AGENTS.md`
describe an account-free visitor flow. The rest of the team should confirm the change, and the
proposal text should be updated if it stays.

For now, accounts are a **local prototype**:

- No API endpoint and no server. An account exists only in the browser (`localStorage`) or on
  the phone (`SharedPreferences`) where it was created. An account made on the web does not work
  in the app, or in another browser.
- Nothing is sent over the network. The Android app still has no internet permission.
- Anyone who can open the browser profile or the phone can read or remove these records. Being
  logged in proves nothing to the station or the API.
- Accounts are not linked to the people count or to NFC check-ins. The check-in protocol and
  the reader code have not changed.

## What is stored

| Key | Where | Content |
|---|---|---|
| `nm.accounts.v1` | web `localStorage`, app `SharedPreferences` file | per normalised email: name, random 16-byte salt (hex), password hash (hex), iterations, creation time |
| `nm.session.v1` | same | the logged-in email (web: also the name and login time). Removed on log out |

The password is never stored. Emails are trimmed and lower-cased before use.

Password hash: PBKDF2-HMAC-SHA256, 100 000 iterations, 16-byte salt, 32-byte key, the same on
both platforms. The web uses Web Crypto when the page is a secure context (HTTPS or
`localhost`). On plain HTTP, such as the Pi on a test network, browsers disable Web Crypto, so
`auth.js` falls back to its own SHA-256/PBKDF2 code. The app computes PBKDF2 with
`Mac("HmacSHA256")`, because `PBKDF2WithHmacSHA256` needs API 26 and the app supports API 24.

Rules (identical messages on web and app): name required, 60 characters or fewer; email must
look like `a@b.c`; password at least 8 characters; repeat password must match. A wrong
password and an unknown email give the same message ("Email or password is incorrect.").

To delete an account: clear the site's data in the browser, or the app's storage in the
phone's settings.

## Files

- Web: `src/naturematch/web/static/auth.js` (accounts, hash, page guard), `login.html`,
  `login.js`. `index.html` and `feedback.html` load `auth.js` with `data-require-login`, which
  sends visitors without a session to `login.html?next=<page>`. `next` accepts only a local
  `*.html` page name.
- Android: `Accounts.kt` (`PasswordHash`, `AccountRules`, `AccountStore`), `LoginActivity`
  (launcher screen), session checks at the start of `HomeActivity` and `MainActivity`.

## Checks run (9 December 2026)

- `pytest`: 39 passed, including tests that the visitor pages require login, that the
  SHA-256 constants in `auth.js` are correct, and that no plain password is stored.
- Android `AccountsTest`: shared PBKDF2 test vectors, cross-check with the JDK's
  `PBKDF2WithHmacSHA256`, and the validation messages. All 14 app unit tests passed. Lint
  reported no new warnings.
- Web in Chrome on an Android emulator (API 37), over `localhost` (Web Crypto) and plain
  HTTP to `10.0.2.2` (fallback): the same test vectors gave the same results, and sign up, field
  errors, log out, wrong password and login with a differently written email all worked. With
  100 000 iterations the fallback took about 0.2 s in the emulator.
- App on the same emulator: sign up, field errors, "Hi, name" on Home, session kept after
  restart, log out, wrong password and login. The stored record contains only the salt and the
  hash.
- Not tested: a physical phone, other browsers, the pages served by the real API.

Shared test vectors (in `AccountsTest.kt`, computed with Python `hashlib.pbkdf2_hmac`):

| Password | Salt (hex) | Iterations | Result (hex) |
|---|---|---|---|
| `correct horse battery staple` | `00112233445566778899aabbccddeeff` | 1 | `6f2acc6b0076843cde402bb78342374249b2fec22c70d1be502bd0e56113d107` |
| same | same | 1000 | `dfb233c3b5065575ef404328c881a0cba71b7180f72298a2edc5ea5f3a4c02f9` |
| `contraseña-€` | `a1b2c3d4e5f60718293a4b5c6d7e8f90` | 100 000 | `5d7cdb409b3fb20af272d5276cc4be8cfecedd1a966b1fb40b4ef533337ceafd` |

## Before real accounts

Real accounts would need a server-side account API over HTTPS (never plain HTTP), password
hashing on the server, rate limiting, account deletion and password reset, a privacy notice for
the stored email, and a decision on whether accounts are worth the extra personal data. Keep
accounts unlinked from occupancy, and do not send raw NFC identifiers to the server.
