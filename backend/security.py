"""Only signed, live sessions identify accounts. Permissions always come from the database."""

import hashlib
import secrets
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from threading import BoundedSemaphore
from typing import Annotated
from uuid import UUID

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.config import DEMO_USER, Settings
from backend.errors import Problem
from backend.persistence.db import now, stamp, write
from backend.persistence.v1 import disasters, memberships, users
from backend.persistence.v3 import credentials, grants, sessions

ISSUER = "resilinet-api"
AUDIENCE = "resilinet-operations"
bearer = HTTPBearer(auto_error=False)
hasher = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1, type=Type.ID)
password_capacity = BoundedSemaphore(4)
dummy_hash = hasher.hash(secrets.token_urlsafe(32))


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@contextmanager
def password_slot():
    if not password_capacity.acquire(blocking=False):
        raise Problem(429, "rate_limited")
    try:
        yield
    finally:
        password_capacity.release()


def verify_password(encoded, password):
    try:
        return hasher.verify(encoded, password)
    except (InvalidHashError, VerificationError):
        return False


def create_identity(s, user, username, password_hash):
    # 0001.token_hash is retained solely for old database compatibility. No auth reads it.
    s.execute(
        users.insert().values(user_id=user, token_hash=secrets.token_hex(32), status="active")
    )
    s.execute(
        credentials.insert().values(user_id=user, username=username, password_hash=password_hash)
    )


@dataclass(frozen=True)
class Identity:
    user: str
    session_hash: str


@dataclass(frozen=True)
class Access:
    user: str
    role: str
    inventory_write: bool

    def require(self, *roles):
        if self.role not in roles:
            raise Problem(403, "forbidden")


def key(settings):
    return bytes.fromhex(settings.jwt_key.get_secret_value())


def login(engine, settings: Settings, username, password):
    with Session(engine) as s:
        row = s.execute(select(credentials).filter_by(username=username)).first()
    with password_slot():
        valid = verify_password(row.password_hash if row else dummy_hash, password)
    if not valid or not row or (settings.environment == "production" and row.user_id == DEMO_USER):
        raise Problem(401, "unauthorized")
    with write(engine) as s:
        if not s.scalar(
            select(users.c.user_id)
            .join(credentials)
            .where(
                users.c.user_id == row.user_id,
                users.c.status == "active",
                credentials.c.password_hash == row.password_hash,
            )
        ):
            raise Problem(401, "unauthorized")
        at = now().replace(microsecond=0)
        until = at + timedelta(seconds=settings.access_seconds)
        nonce = secrets.token_hex(32)
        s.execute(
            sessions.insert().values(
                session_hash=digest(nonce), user_id=row.user_id, expires_at=stamp(until)
            )
        )
        token = jwt.encode(
            dict(sub=row.user_id, jti=nonce, iss=ISSUER, aud=AUDIENCE, iat=at, nbf=at, exp=until),
            key(settings),
            algorithm="HS256",
        )
    return dict(access_token=token, token_type="bearer", expires_at=until)


def decode(raw: str, settings: Settings) -> Identity:
    try:
        if len(raw) > 2048 or not raw.isascii():
            raise ValueError
        payload = jwt.decode(
            raw,
            key(settings),
            algorithms=["HS256"],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={
                "require": ["sub", "jti", "iss", "aud", "exp", "iat", "nbf"],
                "strict_aud": True,
            },
        )
        if any(type(payload[k]) is not int for k in ("exp", "iat", "nbf")):
            raise ValueError
        if not 0 < payload["exp"] - payload["iat"] <= settings.access_seconds:
            raise ValueError
        return Identity(str(UUID(payload["sub"])), digest(payload["jti"]))
    except (jwt.PyJWTError, ValueError, AttributeError, TypeError, OverflowError) as exc:
        raise Problem(401, "unauthorized") from exc


def optional_identity(
    request: Request, value: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
) -> Identity | None:
    headers = request.headers.getlist("authorization")
    if not headers:
        return None
    if not value or len(headers) != 1:
        raise Problem(401, "unauthorized")
    principal = decode(value.credentials, request.app.state.settings)
    if request.app.state.settings.environment == "production" and principal.user == DEMO_USER:
        raise Problem(401, "unauthorized")
    request.app.state.limiter.check(
        "account", principal.user, request.app.state.settings.account_limit
    )
    return principal


OptionalIdentity = Annotated[Identity | None, Depends(optional_identity)]


def signed(identity: OptionalIdentity) -> Identity:
    if identity is None:
        raise Problem(401, "unauthorized")
    return identity


Required = Annotated[Identity, Depends(signed)]


def active(s, identity: Identity):
    if not s.scalar(
        select(sessions.c.user_id)
        .join(users)
        .where(
            sessions.c.user_id == identity.user,
            sessions.c.session_hash == identity.session_hash,
            sessions.c.revoked_at.is_(None),
            sessions.c.expires_at > stamp(now()),
            users.c.status == "active",
        )
    ):
        raise Problem(401, "unauthorized")


def logout(engine, identity):
    with write(engine) as s:
        active(s, identity)
        s.execute(
            update(sessions)
            .where(sessions.c.session_hash == identity.session_hash)
            .values(revoked_at=stamp(now()))
        )


def change_password(engine, identity, item):
    with reading(engine) as s:
        active(s, identity)
        previous = s.scalar(select(credentials.c.password_hash).filter_by(user_id=identity.user))
    current = item.current_password.get_secret_value()
    replacement = item.new_password.get_secret_value()
    with password_slot():
        if not verify_password(previous, current):
            raise Problem(401, "unauthorized")
        if current == replacement:
            raise Problem(422, "invalid_request")
        encoded = hasher.hash(replacement)
    with write(engine) as s:
        active(s, identity)
        changed = s.execute(
            update(credentials)
            .where(credentials.c.user_id == identity.user, credentials.c.password_hash == previous)
            .values(password_hash=encoded)
        )
        if changed.rowcount != 1:
            raise Problem(401, "unauthorized")
        s.execute(
            update(sessions)
            .where(sessions.c.user_id == identity.user, sessions.c.revoked_at.is_(None))
            .values(revoked_at=stamp(now()))
        )


def member(s, scope, user):
    row = s.execute(
        select(memberships.c.role, grants.c.role.label("grant_role"), grants.c.inventory_write)
        .select_from(memberships)
        .join(disasters)
        .join(users)
        .outerjoin(
            grants,
            (memberships.c.user_id == grants.c.user_id)
            & (memberships.c.disaster_id == grants.c.disaster_id),
        )
        .where(
            memberships.c.disaster_id == scope,
            memberships.c.user_id == user,
            memberships.c.status == "active",
            disasters.c.status == "active",
            users.c.status == "active",
        )
    ).first()
    if not row:
        raise Problem(403, "forbidden")
    role = row.grant_role or {"operator": "coordinator", "reporter": "citizen"}[row.role]
    return Access(user, role, bool(row.inventory_write))


def authorize(s, scope, identity, *roles):
    active(s, identity)
    result = member(s, scope, identity.user)
    if roles:
        result.require(*roles)
    return result


@contextmanager
def reading(engine):
    with Session(engine) as s, s.begin():
        s.connection().exec_driver_sql("BEGIN")
        yield s
