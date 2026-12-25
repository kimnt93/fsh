"""`fsh.core.embed` loads NumPy and YAML, and `cards.py` and `search.py` import it for every command. Here it becomes a module that runs
its code when something of it is used for the first time."""

from __future__ import annotations

import sys
from _thread import RLock  # as `functools` does: `threading` is slow to load
from importlib.machinery import ModuleSpec, PathFinder
from types import ModuleType
from typing import Any

import fsh.core

NAME = "fsh.core.embed"
_AS_IT_IS = frozenset({"__class__", "__dict__", "__spec__", "__loader__", "__name__", "__package__", "__file__", "__path__"})  # what the import system asks for
_lock = RLock()


class _Waiting(ModuleType):
    """The module before its code has run. Loading fills this same object, so whoever imported it early has the real one afterwards."""

    def __getattribute__(self, name: str) -> Any:
        if name in _AS_IT_IS:
            return super().__getattribute__(name)
        if name == "has_vectors":
            return self._has_vectors
        if name == "_has_vectors":
            return super().__getattribute__(name)
        return getattr(_load(self), name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name not in _AS_IT_IS:
            _load(self)
        ModuleType.__setattr__(self, name, value)

    def _has_vectors(self, conn: Any, kind: str = "card") -> bool:
        """Every word search asks this first. Without any vector of the kind the answer needs neither the settings nor NumPy."""
        if conn.execute("SELECT 1 FROM embeddings WHERE kind = ? LIMIT 1", (kind,)).fetchone() is None:
            return False
        return _load(self).has_vectors(conn, kind)


def _load(module: ModuleType) -> ModuleType:
    with _lock:  # a second thread waits here until the first has run the whole code
        if type(module) is _Waiting:
            spec = module.__spec__
            assert isinstance(spec, ModuleSpec) and spec.loader
            spec.loader.exec_module(module)
            module.__class__ = ModuleType
    return module


def install() -> None:
    if NAME in sys.modules:
        return
    spec = PathFinder.find_spec(NAME, fsh.core.__path__)
    assert spec
    module = _Waiting(NAME)
    module.__spec__, module.__loader__, module.__file__, module.__package__ = spec, spec.loader, spec.origin, "fsh.core"
    sys.modules[NAME] = module
    fsh.core.embed = module  # type: ignore[attr-defined]
