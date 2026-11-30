"""Builds (§8): one background task per build, guarded by generation and build id.

A build is started inside a request's critical section (under State.lock). It runs as an
asyncio task that asks the researcher for a result, charging every provider call to the
dossier as it is made. When it ends it writes the outcome only if the state generation is
the one it started under and the dossier still names it as its running build, so a reset
or import during the build never sees its results.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Protocol

from .state import Dossier, FieldValue, State, new_id

log = logging.getLogger(__name__)


@dataclass
class BuildContext:
    domain: str
    build_time: datetime
    # Records the cost of a provider call on the dossier. Call it when the call is made
    # (or when its cost becomes due), never for a call the provider refused.
    charge: Callable[[int], None]
    # True while the build's results can still be written (no reset/import since start).
    is_current: Callable[[], bool]


@dataclass
class BuildResult:
    # False when none of the build's provider calls succeeded: the build ends failed.
    succeeded: bool
    # The fields the evidence supports; a field that is absent is unknown.
    fields: dict[str, FieldValue] = field(default_factory=dict)


class Researcher(Protocol):
    async def research(self, ctx: BuildContext) -> BuildResult: ...


class StubResearcher:
    """Makes no provider call and supports nothing: every field unknown."""

    async def research(self, ctx: BuildContext) -> BuildResult:
        await asyncio.sleep(0)
        return BuildResult(succeeded=True, fields={})


def _current(state: State, generation: int, dossier_id: str, build_id: str) -> Dossier | None:
    if state.generation != generation:
        return None
    dossier = state.data.dossiers.get(dossier_id)
    if dossier is None or dossier.build_id != build_id:
        return None
    return dossier


def start_build(state: State, researcher: Researcher, dossier: Dossier) -> None:
    """Start a build of `dossier`. Call under State.lock with no build running."""
    assert dossier.build_id is None
    build_id = new_id("b", {})
    dossier.build_id = build_id
    dossier.spent_before_build = dossier.spent_units
    generation = state.generation
    dossier_id = dossier.id

    def charge(units: int) -> None:
        current = _current(state, generation, dossier_id, build_id)
        if current is not None and units > 0:
            current.spent_units += units

    ctx = BuildContext(domain=dossier.domain, build_time=state.clock.now(), charge=charge,
                       is_current=lambda: _current(state, generation, dossier_id,
                                                   build_id) is not None)

    async def run() -> None:
        try:
            result = await researcher.research(ctx)
        except asyncio.CancelledError:
            raise
        except Exception:  # a researcher bug must not leave the dossier building
            log.exception("build of %s raised", ctx.domain)
            result = BuildResult(succeeded=False)
        async with state.lock:
            current = _current(state, generation, dossier_id, build_id)
            if current is None:
                return
            current.build_id = None
            if result.succeeded:
                current.outcome = "ready"
                current.fields = dict(result.fields)
                current.researched_at = ctx.build_time
            else:
                current.outcome = "failed"

    task = asyncio.get_running_loop().create_task(run())
    state.build_tasks.add(task)
    task.add_done_callback(state.build_tasks.discard)
