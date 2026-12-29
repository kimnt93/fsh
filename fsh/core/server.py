"""Which PostgreSQL server holds the database, from the settings that dth, hph and fsh share (DB-3), and how a text loses its password (DB-7).

Standard library only, and nothing is opened here. `fsh/core/pg.py` opens it."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Mapping
from urllib.parse import parse_qsl, quote, unquote, urlsplit

SCHEMA = "fsh"  # the three tools share one database, each in its own schema
NAME = "lazyquant"  # user and database when nothing names them
HOST, PORT = "localhost", "5432"
_SECRET = re.compile(r"password|passwd|passfile|sslkey", re.I)


@dataclass(frozen=True)
class Server:
    """Its text is what a user, a log and the helper process may see. The other fields never show."""

    label: str
    given: Mapping[str, str] = field(repr=False, compare=False)  # for the driver: `conninfo`, or single settings
    secrets: tuple[str, ...] = field(default=(), repr=False, compare=False)

    def __str__(self) -> str:
        return self.label

    def exists(self) -> bool:
        """Whether a store is there is known only when it is opened."""
        return True

    is_file = exists

    def without_password(self, text: str) -> str:
        """A message of the driver, the server or Python without the password, in every way that one can be written."""
        for secret in self.secrets:
            text = text.replace(secret, "***")
        return no_password(text)


def no_password(text: str) -> str:
    """A text without whatever looks like the password of an address. For PostgreSQL also when it was typed with signs that belong in `%` form: a space or an
    `@` in the password, up to the last `@` of the line, or an `@` in the user."""
    for rest in (r"[^:@]*):.*@", r"[^\s:/]*):(?!\d+/)\S*@"):
        text = re.sub(r"(postgres(?:ql)?(?:\+[^\s:/@]*)?://" + rest, r"\1:***@", text, flags=re.I)
    text = re.sub(r"(\w://[^\s:/@]*):[^\s@]*@", r"\1:***@", text)
    return re.sub(r"(\w*(?:password|passwd)\w*\s*=\s*)('(?:[^'\\]|\\.)*'|[^\s&]+)", r"\1***", text, flags=re.I)


def _wrong(message: str) -> Exception:
    from fsh.core.output import CliError
    return CliError("USAGE", message)


def _forms(passwords: list[str]) -> tuple[str, ...]:
    """Every way a password can stand in a message, the longest first."""
    plain = {p for given in passwords if given for p in (given, unquote(given))}
    forms = {f for p in plain for f in (p, quote(p, safe=""), quote(p), p.replace("\\", "\\\\").replace("'", "\\'"), repr(p)[1:-1])}
    return tuple(sorted(forms, key=lambda f: (-len(f), f)))


def _port(text: str) -> str:
    if not (text.isascii() and text.isdigit() and 0 < int(text) < 65536):
        raise _wrong("POSTGRES_PORT has to be a number from 1 to 65535")
    return str(int(text))


def _label(user: str, host: str, name: str) -> str:
    return f"postgresql://{quote(user, safe='')}@{host}/{quote(name, safe='')}"


def settings(env: Mapping[str, str]) -> Server:
    """DB-3: `DATABASE_DSN` when it names a server, else the variables `POSTGRES_…`."""
    from fsh.core import config
    dsn, kind = config._dsn(env)
    if kind == config.POSTGRES:
        return _address(dsn)
    config.refuse_address(env, *config.PARTS)
    said = {k: (env.get(f"POSTGRES_{k}") or "").strip() for k in ("HOST", "PORT", "USER", "DB", "SSLMODE")}
    host, port, password = said["HOST"] or HOST, _port(said["PORT"] or PORT), env.get("POSTGRES_PASSWORD") or ""
    user, name = said["USER"] or NAME, said["DB"] or NAME
    given = {"host": host, "port": port, "user": user, "dbname": name, **({"sslmode": said["SSLMODE"]} if said["SSLMODE"] else {}), **({"password": password} if password else {})}
    return Server(_label(user, f"[{host}]:{port}" if ":" in host else f"{quote(host, safe='')}:{port}", name), given, _forms([password]))


def _address(dsn: str) -> Server:
    """The address goes to the driver as it stands, so that every option of libpq works. What it leaves out is `lazyquant`."""
    bad = _wrong("DATABASE_DSN is no address of the form postgresql://user@host:port/database, with :password after the user; signs such as # / ? @ in a password are written as %23 %2F %3F %40")
    try:
        url = urlsplit(dsn)
        options = dict(parse_qsl(url.query, keep_blank_values=True, strict_parsing=bool(url.query)))
        place = url.netloc.rpartition("@")[2]
        _ = url.port if "," not in place else None  # libpq takes several hosts
    except ValueError:
        raise bad from None
    if "://" not in dsn or url.fragment or "#" in dsn or url.netloc.count("@") > 1 or "/" in url.path.lstrip("/"):
        raise bad
    user = unquote(url.username or "") or options.get("user", "")
    name = unquote(url.path.lstrip("/")) or options.get("dbname", "")
    more = {**({} if user else {"user": NAME}), **({} if name else {"dbname": NAME}), **({} if place or "host" in options else {"host": HOST})}
    secrets = _forms([url.password or "", *(v for k, v in options.items() if _SECRET.search(k))])
    host = place or (quote(options.get("host", HOST), safe="") + (f":{options['port']}" if options.get("port") else ""))
    return Server(_label(user or NAME, host, name or NAME), {"conninfo": dsn, **more}, secrets)
