"""Visitor accounts, NFC visit links and public check-in counts (docs/accounts.md)."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from naturematch.common.models import CheckinEvent
from naturematch.service.accounts import (
    AccountStore,
    EmailTaken,
    FieldErrors,
    SessionTaken,
    User,
    WrongLogin,
)
from naturematch.service.checkin_summary import CheckinSummary, summarize

from .routes import STORAGE_UNAVAILABLE, StationID, Storage

router = APIRouter()
bearer = HTTPBearer(auto_error=False, description="Token from POST /auth/login or /auth/register")


class Registration(BaseModel):
    name: str = ""
    email: str = ""
    password: str = ""


class Credentials(BaseModel):
    email: str = ""
    password: str = ""


class Account(BaseModel):
    name: str
    email: str


class AuthResult(BaseModel):
    token: str
    account: Account


class VisitLink(BaseModel):
    session: str = ""


def accounts(request: Request) -> AccountStore:
    return request.app.state.accounts


Accounts = Annotated[AccountStore, Depends(accounts)]


def current_user(
    store: Accounts,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    user = store.user_for_token(credentials.credentials) if credentials else None
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Log in again.",
                            headers={"WWW-Authenticate": "Bearer"})
    return user


CurrentUser = Annotated[User, Depends(current_user)]

FIELD_ERRORS = {"description": "Invalid fields, with one message per field in `errors`."}


def field_errors(exc: FieldErrors) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc), "errors": exc.errors})


def result(user: User, token: str) -> AuthResult:
    return AuthResult(token=token, account=Account(name=user.name, email=user.email))


@router.post("/auth/register", tags=["Accounts"], summary="Create a visitor account",
             status_code=201, response_model=AuthResult,
             responses={409: {"description": "Email already registered."}, 422: FIELD_ERRORS})
def register(body: Registration, store: Accounts):
    """Creates the account and logs it in. Send the request over HTTPS outside the isolated
    test network: the password is in the body."""
    try:
        return result(*store.register(body.name, body.email, body.password))
    except FieldErrors as exc:
        return field_errors(exc)
    except EmailTaken as exc:
        return JSONResponse(status_code=409, content={"detail": str(exc),
                                                      "errors": {"email": str(exc)}})


@router.post("/auth/login", tags=["Accounts"], summary="Log in", response_model=AuthResult,
             responses={401: {"description": "Email or password is incorrect."}})
def login(body: Credentials, store: Accounts):
    try:
        return result(*store.login(body.email, body.password))
    except WrongLogin as exc:
        return JSONResponse(status_code=401, content={"detail": str(exc)})


@router.post("/auth/logout", tags=["Accounts"], summary="Log out this token", status_code=204)
def logout(
    store: Accounts,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> None:
    if credentials:
        store.logout(credentials.credentials)


@router.get("/auth/me", tags=["Accounts"], summary="Who is logged in")
def me(user: CurrentUser) -> Account:
    return Account(name=user.name, email=user.email)


@router.delete("/auth/me", tags=["Accounts"], summary="Delete my account", status_code=204)
def delete_me(user: CurrentUser, store: Accounts) -> None:
    """Deletes the account and its links to NFC visits. The visits stay, anonymous."""
    store.delete(user.id)


@router.post("/me/visits", tags=["Accounts"], summary="Link an NFC visit to my account",
             responses={409: {"description": "Linked to another account."}, 422: FIELD_ERRORS})
def link_visit(body: VisitLink, user: CurrentUser, store: Accounts):
    """The app calls this when it prepares an entry, with the random session it will send to
    the reader. Lets the API count distinct people; the link is never made public."""
    try:
        created = store.link_visit(user.id, body.session.strip().lower())
    except FieldErrors as exc:
        return field_errors(exc)
    except SessionTaken as exc:
        return JSONResponse(status_code=409, content={"detail": str(exc)})
    return JSONResponse(status_code=201 if created else 200, content={"linked": True})


@router.get("/me/visits", tags=["Accounts"], summary="My NFC check-ins",
            responses={503: STORAGE_UNAVAILABLE})
def my_visits(
    user: CurrentUser, store: Accounts, storage: Storage,
    station_id: Annotated[str, Query(examples=["NM-01"])] = "NM-01",
) -> list[CheckinEvent]:
    """Check-in events of the logged-in visitor at one station, in time order."""
    mine = store.sessions_of(user.id)
    return [c for c in storage.get_checkins(station_id) if c.session in mine]


@router.get("/stations/{station_id}/checkins/summary", tags=["Stations"],
            summary="Count people who used NFC check-in", responses={503: STORAGE_UNAVAILABLE})
def checkin_summary(
    station_id: StationID, storage: Storage, store: Accounts,
    hours: Annotated[float, Query(gt=0, le=24 * 31, description="Window for `visits`.")] = 24,
) -> CheckinSummary:
    """Totals only: who checked in is never returned. Not an occupancy estimate.

    `with_activity_inside` counts people checked in now whose entry tap was followed by an
    entrance crossing within `match_window_s` seconds: part of the occupancy estimate, never
    added to it."""
    checkins = storage.get_checkins(station_id)
    owners = store.owners({c.session for c in checkins})
    crossings = storage.get_crossings(station_id)
    return summarize(station_id, checkins, owners, datetime.now(UTC), timedelta(hours=hours),
                     crossings)
