"""In-memory service state.

All state lives in one `State` object. Every mutation and every read that must be
consistent runs under `State.lock`, an asyncio lock in a single-process, single-worker
server, so concurrent requests behave as if they ran one at a time (§11).

`generation` is bumped by every reset (and later import). Background work captures the
generation it started under and must not write once it has changed.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from .clock import Clock


@dataclass
class User:
    id: str
    email: str
    password_hash: str
    display_name: str


@dataclass
class Data:
    """Everything a reset replaces."""
    users: dict[str, User] = field(default_factory=dict)          # id -> user
    users_by_email: dict[str, str] = field(default_factory=dict)  # lowercased email -> id
    tokens: dict[str, str] = field(default_factory=dict)          # token -> user id


class State:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.clock = Clock()
        self.data = Data()
        self.generation = 0

    def replace(self, data: Data) -> None:
        """Swap in new data and invalidate any work started under the old generation."""
        self.data = data
        self.generation += 1
