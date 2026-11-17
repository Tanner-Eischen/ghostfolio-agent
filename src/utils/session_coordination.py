"""Coordinate sessions across model-specific agents in one backend process."""

import asyncio
from pathlib import Path
from weakref import WeakValueDictionary


class SessionCoordinator:
    def __init__(self) -> None:
        self.locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self.versions: dict[str, int] = {}


_coordinators: WeakValueDictionary[str, SessionCoordinator] = WeakValueDictionary()


def get_session_coordinator(storage_dir: Path) -> SessionCoordinator:
    """Keep a coordinator alive as long as any agent can access the same store."""
    key = str(storage_dir.resolve())
    coordinator = _coordinators.get(key)
    if coordinator is None:
        coordinator = SessionCoordinator()
        _coordinators[key] = coordinator
    return coordinator
