"""Explicit identity provisioning, scoped authorization grants and revocation."""

from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert

from backend.errors import Problem
from backend.persistence.db import now, stamp, write
from backend.persistence.v1 import disasters, memberships, users
from backend.persistence.v3 import credentials, grants, sessions
from backend.requests import NewAccount
from backend.security import authorize, create_identity, hasher, password_slot, reading
from backend.service import trace


def add_account(s, scope, actor, username, encoded, correlation, *, bootstrap=False):
    if s.scalar(select(credentials.c.user_id).filter_by(username=username)):
        raise Problem(409, "conflict")
    user = str(uuid4())
    create_identity(s, user, username, encoded)
    s.execute(
        memberships.insert().values(
            disaster_id=scope, user_id=user, role="reporter", status="active"
        )
    )
    role = "administrator" if bootstrap else "citizen"
    s.execute(grants.insert().values(disaster_id=scope, user_id=user, role=role, inventory_write=0))
    trace(s, scope, f"account.created.{role}", user, correlation, actor or user)
    return {"schema_version": 1, "entity_id": user, "version": 1}


def bootstrap(engine, scope, username, password):
    account = NewAccount(schema_version=1, username=username, password=password)
    encoded = hasher.hash(account.password.get_secret_value())
    with write(engine) as s:
        s.execute(
            insert(disasters)
            .values(
                disaster_id=scope, name="Relief operation", status="active", updated_at=stamp(now())
            )
            .on_conflict_do_nothing()
        )
        if (
            s.scalar(select(grants.c.user_id).filter_by(disaster_id=scope, role="administrator"))
            or s.scalar(select(disasters.c.status).filter_by(disaster_id=scope)) != "active"
        ):
            raise Problem(409, "conflict")
        return add_account(s, scope, None, username, encoded, uuid4(), bootstrap=True)


def provision(engine, scope, identity, item, correlation):
    with reading(engine) as s:
        authorize(s, scope, identity, "administrator")
    with password_slot():
        encoded = hasher.hash(item.password.get_secret_value())
    with write(engine) as s:
        admin = authorize(s, scope, identity, "administrator")
        return add_account(s, scope, admin.user, item.username, encoded, correlation)


def change_role(s, scope, actor, user, item):
    if user == actor.user:
        raise Problem(403, "forbidden")
    current = s.scalar(
        select(memberships.c.version)
        .join(users)
        .where(
            memberships.c.disaster_id == scope,
            memberships.c.user_id == user,
            users.c.status == "active",
        )
    )
    if not current:
        raise Problem(404, "not_found")
    if current != item.expected_version:
        raise Problem(409, "stale_version")
    s.execute(
        update(memberships)
        .filter_by(disaster_id=scope, user_id=user)
        .values(
            version=current + 1,
            status="active" if item.active else "inactive",
            role="operator" if item.role == "coordinator" else "reporter",
        )
    )
    fields = dict(role=item.role, inventory_write=int(item.inventory_write))
    s.execute(
        insert(grants)
        .values(disaster_id=scope, user_id=user, **fields)
        .on_conflict_do_update(index_elements=["disaster_id", "user_id"], set_=fields)
    )
    # Invalidate old bearers on any permission change, including a privilege increase.
    s.execute(
        update(sessions)
        .where(sessions.c.user_id == user, sessions.c.revoked_at.is_(None))
        .values(revoked_at=stamp(now()))
    )
    return current + 1
