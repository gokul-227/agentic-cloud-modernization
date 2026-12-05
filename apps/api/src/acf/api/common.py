"""Shared API building blocks: cursor pagination and idempotent creates."""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from typing import Any, Generic, TypeVar

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import Select, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from acf.domains.tenancy.models import IdempotencyRecord
from acf.errors import ProblemError

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None


def encode_cursor(created_at: datetime, id_: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(f"{created_at.isoformat()}|{id_}".encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        ts, id_ = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        return datetime.fromisoformat(ts), uuid.UUID(id_)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ProblemError(400, "invalid_cursor", "Invalid cursor") from exc


async def paginate(
    session: AsyncSession, stmt: Select[Any], model: Any, *, cursor: str | None, limit: int
) -> tuple[Sequence[Any], str | None]:
    """Keyset pagination, newest first, on (created_at, id)."""
    limit = max(1, min(limit, 200))
    if cursor:
        ts, id_ = decode_cursor(cursor)
        stmt = stmt.where(or_(model.created_at < ts, and_(model.created_at == ts, model.id < id_)))
    rows = (
        (await session.execute(stmt.order_by(model.created_at.desc(), model.id.desc()).limit(limit + 1)))
        .scalars()
        .all()
    )
    nxt = encode_cursor(rows[limit - 1].created_at, rows[limit - 1].id) if len(rows) > limit else None
    return rows[:limit], nxt


async def idempotent(
    request: Request,
    session: AsyncSession,
    *,
    principal: str,
    org_id: uuid.UUID | None,
    body: BaseModel | None,
    handler: Callable[[], Awaitable[tuple[int, Any]]],
) -> JSONResponse:
    """Run `handler` once per Idempotency-Key. A retry with the same key and body replays the
    stored response; the same key with a different body is rejected."""
    key = request.headers.get("idempotency-key")
    request_hash = hashlib.sha256(
        json.dumps(
            [request.method, request.url.path, body.model_dump(mode="json") if body else None], sort_keys=True
        ).encode()
    ).hexdigest()
    if key:
        if len(key) > 200:
            raise ProblemError(400, "invalid_idempotency_key", "Idempotency-Key is too long")
        existing = (
            await session.execute(
                select(IdempotencyRecord).where(IdempotencyRecord.principal == principal, IdempotencyRecord.key == key)
            )
        ).scalar_one_or_none()
        if existing is not None:
            if existing.request_hash != request_hash:
                raise ProblemError(422, "idempotency_key_reused", "Idempotency-Key was used with a different request")
            return JSONResponse(
                existing.response_body, status_code=existing.status_code, headers={"Idempotent-Replayed": "true"}
            )
    status, payload = await handler()
    content = jsonable_encoder(payload)
    if key:
        session.add(
            IdempotencyRecord(
                organization_id=org_id,
                principal=principal,
                key=key,
                request_hash=request_hash,
                status_code=status,
                response_body=content,
            )
        )
        await session.flush()
    return JSONResponse(content, status_code=status)
