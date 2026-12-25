"""Record dataclasses and JSON-Schema validation (specs/00-conventions.md §7)."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from fsh.core import config
from fsh.core.output import CliError

if TYPE_CHECKING:
    from jsonschema import Draft202012Validator
    from referencing import Registry

SCHEMA_NAMES = ["content_record", "card", "query_card", "decision", "person", "person_skill", "eval_case", "skill_review"]


@lru_cache(maxsize=None)
def load_schema(name: str) -> dict[str, Any]:
    return json.loads((config.schemas_dir() / f"{name}.schema.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def _registry() -> Registry:
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012
    reg: Registry = Registry()
    for n in SCHEMA_NAMES:
        reg = reg.with_resource(f"{n}.schema.json", Resource.from_contents(load_schema(n), default_specification=DRAFT202012))
    return reg


def validator(name: str) -> Draft202012Validator:
    from jsonschema import Draft202012Validator
    return Draft202012Validator(load_schema(name), registry=_registry())


def schema_errors(name: str, instance: Any) -> list[dict[str, str]]:
    """All schema problems at once: `[{"path": "/terms/2", "problem": "..."}]`."""
    out = []
    for e in sorted(validator(name).iter_errors(instance), key=lambda e: list(e.absolute_path)):
        path = "/" + "/".join(str(p) for p in e.absolute_path)
        out.append({"path": path, "problem": e.message})
    if name == "content_record" and isinstance(instance, dict) and isinstance(instance.get("platform"), str):
        from fsh.core import ids
        if instance["platform"] not in ids.known_platforms():
            out.append({"path": "/platform", "problem": f"unknown platform {instance['platform']!r}: built-in ones or a recipe in config/sites/"})
    return out


def validate_or_raise(name: str, instance: Any) -> None:
    errs = schema_errors(name, instance)
    if errs:
        raise CliError("VALIDATION_ERROR", f"{name} failed schema validation ({len(errs)} problem(s))", details=errs)


def __getattr__(name: str) -> Any:
    """`Segment` and `ContentRecord` are made when somebody asks for them: `dataclasses` is slow to load, and no command needs it."""
    if name not in ("Segment", "ContentRecord"):
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from dataclasses import asdict, dataclass, field

    @dataclass
    class Segment:
        seq: int
        kind: str
        text: str
        locator: dict[str, Any] = field(default_factory=dict)
        author: dict[str, Any] | None = None
        speaker_hint: str | None = None


    @dataclass
    class ContentRecord:
        id: str
        platform: str
        content_type: str
        segments: list[Segment] = field(default_factory=list)
        source: dict[str, Any] | None = None
        url: str | None = None
        title: str | None = None
        author: dict[str, Any] | None = None
        published_at: str | None = None
        language: str | None = None
        description: str | None = None
        duration_sec: int | None = None
        metrics: dict[str, Any] = field(default_factory=dict)
        links: list[str] = field(default_factory=list)
        mentions: list[str] = field(default_factory=list)
        media: list[dict[str, Any]] = field(default_factory=list)
        parent_content_id: str | None = None
        raw_path: str | None = None
        fetched_at: str | None = None
        fetch_method: str | None = None
        extra: dict[str, Any] = field(default_factory=dict)

        @classmethod
        def from_dict(cls, d: dict[str, Any]) -> "ContentRecord":
            validate_or_raise("content_record", d)
            data = dict(d)
            data["segments"] = [Segment(**s) for s in d["segments"]]
            return cls(**data)

        def to_dict(self) -> dict[str, Any]:
            return asdict(self)

    globals().update(Segment=Segment, ContentRecord=ContentRecord)
    return globals()[name]


def check_contiguous(segments: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Segments must start at 0 and be contiguous."""
    errs = []
    for i, s in enumerate(segments):
        if s.get("seq") != i:
            errs.append({"path": f"/segments/{i}/seq", "problem": f"expected seq {i}, got {s.get('seq')}"})
            break
    return errs
