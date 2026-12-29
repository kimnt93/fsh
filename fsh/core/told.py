"""What a reader tells an agent outside a session about the answer of a source (LCK-R1): titles, names, addresses that stand their check, ids, days and numbers.
No other word: what is not named here is left out, so a new field of a reader stays silent until somebody has decided about it."""

from __future__ import annotations

import re
from typing import Any, Callable
from urllib.parse import quote

from fsh.core import outside
from fsh.core.output import CliError
from fsh.core.shown import neutral

# Titles and names, addresses, days, and the few fixed words of fsh: a text that `outside.passes` lets through.
LABELS = frozenset("ref url href title handle author_handle display_name name profile_url avatar_url location published_at joined_at kind type content_type platform status visited queue_status "
                   "engine host repo branch language model code next_cursor crawl_cursor".split())
IDS = frozenset("id content_id source_id duplicate_of known_person_id person_id".split())
NUMBERS = frozenset("count hidden_known known seen_count segments segments_added requires_session followers verified created existing failed size readable truncated moved_to_done duration_sec cached width height".split())
WITHIN = frozenset("items source profile content ingest enqueued cataloged author feeds files links metrics avatar avatar_error".split())  # what holds more of these


def told(value: Any, name: str = "") -> Any:
    """An answer as an agent gets it. `name` is the field in which it stands."""
    if value is None or isinstance(value, bool) or name in NUMBERS and isinstance(value, (int, float)):
        return value
    if name == "metrics":
        return {k: v for k, v in value.items() if isinstance(v, (int, float)) and re.fullmatch(outside.WORD, k, re.A) and outside.passes(k.replace("_", " "))} if isinstance(value, dict) else {}
    if isinstance(value, dict):
        return {k: told(v, k) for k, v in value.items() if k in LABELS | IDS | NUMBERS | WITHIN}
    if isinstance(value, (list, tuple)):
        if name in NUMBERS:
            return len(value)
        return [x for v in value if (x := told(v, name)) is not None]
    if name in IDS:
        return neutral(value) if isinstance(value, str) else value
    return value if name not in NUMBERS and isinstance(value, str) and outside.passes(value) else None


def file_name(name: str) -> str | None:
    """The name of a file on this computer: an ending such as `.pdf` makes no address of it."""
    before, dot, end = name.rpartition(".")
    return name if outside.passes(before if dot and re.fullmatch(r"[A-Za-z0-9]{1,5}", end) else name) else None


def file_address(repo: str, branch: str, path: str) -> str:
    return f"https://github.com/{repo}/blob/{quote(branch)}/{quote(path)}"


def plainly(work: Callable[[], Any], said: str) -> Any:
    """Runs what sees every word for an agent that sees none: an error keeps its code, and of its text what fsh says itself and what stands in `said`, the
    call of the agent. An error that nobody expected could repeat anything, so only its kind is told."""
    try:
        return work()
    except CliError as e:
        if e.code == "INTERNAL" or e.details:  # what is wrong with a record is said in its own words
            raise CliError(e.code, "the answer of the source does not have the form that fsh stores", "a person who gives the same command sees what is wrong with it", e.retry_after_sec) from None
        raise CliError(e.code, known(e.message, said), e.hint and known(e.hint, said), e.retry_after_sec) from None
    except Exception as e:  # noqa: BLE001
        raise CliError("INTERNAL", f"{type(e).__name__} in fsh", "a person who gives the same command sees the whole error") from None


def known(text: str, said: str) -> str:
    """An address that a site has given, such as one it led to, stands its check or is left out."""
    return re.sub(r"https?://\S+", lambda m: m[0] if m[0].rstrip(".,:;)'\"") in said or outside.address(m[0].rstrip(".,:;)'\"")) else "that address", text)
