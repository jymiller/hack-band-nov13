"""In-memory service state.

All state lives in one `State` object. Every mutation, and every read that must be
consistent, runs under `State.lock` (an asyncio lock in a single-process, single-worker
server) with no await inside the critical section, so concurrent requests behave as if
they ran one at a time (§11).

`generation` is bumped by every reset (and later import). A build captures the
generation it started under and must not write once it has changed.
"""
from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .clock import Clock

FIELD_NAMES = ("legal_name", "hq_city", "ceo", "founded_year", "headcount_range",
               "funding_total")


@dataclass
class User:
    id: str
    email: str
    password_hash: str
    display_name: str | None


@dataclass
class Citation:
    url: str
    excerpt: str
    provider: str

    def view(self) -> dict:
        return {"url": self.url, "excerpt": self.excerpt, "provider": self.provider}


@dataclass
class FieldValue:
    """A known field: its value and the citations that support it."""
    value: Any
    citations: list[Citation]


@dataclass
class Dossier:
    id: str
    domain: str
    # Outcome of the last build that ended: None before any build ended, else
    # "ready" or "failed". `state` is "building" while `build_id` is set.
    outcome: str | None = None
    build_id: str | None = None
    # The fields of the last build that completed ready (absent = unknown).
    fields: dict[str, FieldValue] = field(default_factory=dict)
    researched_at: datetime | None = None
    spent_units: int = 0
    # spent_units when the running build started (what an export taken now shows).
    spent_before_build: int = 0

    @property
    def state(self) -> str:
        if self.build_id is not None:
            return "building"
        return self.outcome or "failed"

    def field_view(self, name: str) -> dict:
        fv = self.fields.get(name)
        if fv is None or fv.value is None:
            return {"value": None, "status": "unknown", "citations": []}
        return {"value": fv.value, "status": "known",
                "citations": [c.view() for c in fv.citations]}

    def full_view(self) -> dict:
        return {
            "dossier_id": self.id,
            "domain": self.domain,
            "state": self.state,
            "researched_at": self.researched_at.isoformat() if self.researched_at else None,
            "spent_units": self.spent_units,
            "fields": {name: self.field_view(name) for name in FIELD_NAMES},
        }

    def summary_view(self) -> dict:
        legal = self.fields.get("legal_name")
        return {
            "dossier_id": self.id,
            "domain": self.domain,
            "state": self.state,
            "legal_name": legal.value if legal else None,
            "researched_at": self.researched_at.isoformat() if self.researched_at else None,
            "spent_units": self.spent_units,
        }

    def short_view(self) -> dict:
        return {"dossier_id": self.id, "domain": self.domain, "state": self.state}


@dataclass
class IdemRecord:
    """A completed idempotent request: what identifies it and what it answered."""
    fingerprint: str
    status: int
    body: dict


# (user id, method, raw path, key)
IdemKey = tuple[str, str, str, str]


@dataclass
class Data:
    """Everything a reset replaces."""
    users: dict[str, User] = field(default_factory=dict)          # id -> user
    users_by_email: dict[str, str] = field(default_factory=dict)  # lowercased email -> id
    tokens: dict[str, str] = field(default_factory=dict)          # token -> user id
    dossiers: dict[str, Dossier] = field(default_factory=dict)    # id -> dossier
    dossiers_by_domain: dict[str, str] = field(default_factory=dict)
    idempotency: dict[IdemKey, IdemRecord] = field(default_factory=dict)


def new_id(prefix: str, taken: dict) -> str:
    """A random id that is not a key of `taken` (so it never collides with imported ids)."""
    while True:
        candidate = f"{prefix}_{secrets.token_hex(8)}"
        if candidate not in taken:
            return candidate


class State:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.clock = Clock()
        self.data = Data()
        self.generation = 0
        self.build_tasks: set[asyncio.Task] = set()

    def replace(self, data: Data) -> None:
        """Swap in new data, invalidate work started under the old generation and stop it."""
        self.data = data
        self.generation += 1
        for task in list(self.build_tasks):
            task.cancel()
