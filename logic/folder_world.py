"""A computer on which sessions and imports want the folder of one site, for SES-R3.

The real `held` and `take`, the real `tidy` and `swap` of the folder, and the real `_bring` of `fsh site import` run here, each command as a process of
its own that can be interrupted between any two calls to the outside and killed at any moment. Only the outside is invented: the lock, the list of
processes, the names of the folders, Firefox and Playwright's driver, and what the site says to a new login. A killed process does nothing more, also not
its `finally`; the system closes its lock. Every event goes into `events`, for the TLA+ model."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
from unittest import mock

from greenlet import greenlet

from fsh.browser import firefox, reader
from fsh.commands import site as command
from fsh.core import cookies
from fsh.core.output import CliError
from fsh.core.sites import Site

SESSIONS, IMPORTS = ("s1", "s2"), ("i1", "i2")
WHO = SESSIONS + IMPORTS
LOCK = 11  # the number of the open lock file
SITE = Site("site.example", ("site.example",), 60)


class Killed(BaseException):
    pass


class Process:
    """One fsh command after the other; `step` runs it to its next call to the outside."""

    def __init__(self, world: World, name: str) -> None:
        self.world, self.name = world, name
        self.run: greenlet | None = None
        self.dead = False
        self.closing = False
        self.liked = True  # does the site accept the login of this import?

    def step(self) -> None:
        if self.run is None or self.run.dead:
            self.dead, self.closing, self.liked = False, False, True
            self.run = greenlet(self._command)
        self.world.now = self
        self.run.switch()

    def pause(self) -> None:
        """Every call to the outside begins here: others may act first, or this process is killed."""
        if not self.dead:
            self.world.scheduler.switch()
        if self.dead:
            raise Killed

    def _command(self) -> None:
        try:
            if self.name in IMPORTS:
                command._bring(SITE, b"", "")
            else:
                with firefox.held(SITE) as place:
                    browser = firefox.start(place.path, SITE)
                    self.until_closed()
                    browser.close()
        except (CliError, Killed):
            pass
        except FileNotFoundError:  # somebody else has moved the folder away: this command ends here, and no run of the model has such an event
            self.world.log("crash", self.name)

    def until_closed(self) -> None:
        while not self.closing:
            self.pause()

    def kill(self) -> None:
        if self.run is None or self.run.dead:
            return
        self.dead = True
        self.world.holds.discard(self.name)
        self.world.has_driver.discard(self.name)
        self.world.log("kill", self.name)
        self.world.now = self
        self.run.switch()  # unwinds; `pause` refuses every call


class World:
    def __init__(self) -> None:
        self.scheduler = greenlet.getcurrent()
        self.processes = {name: Process(self, name) for name in WHO}
        self.now: Process | None = None
        self.holds: set[str] = set()
        self.driver: dict[str, str] = {}  # idle, asked, busy
        self.fox: set[str] = set()
        self.has_driver: set[str] = set()  # the commands that still hold their driver
        self.disk = {"path": True, "new": False, "old": False}  # is a login there?
        self.events: list[dict] = []
        self.both: str | None = None
        self.lost: str | None = None

    def log(self, event: str, by: str, **more: object) -> None:
        self.events.append({"event": event, "by": by, **more})
        here = f"after event {len(self.events)}, {event} by {by}"
        if len(self.fox) > 1 and not self.both:
            self.both = f"{' and '.join(sorted(self.fox))} have it {here}"
        if not self.lost and not (self.disk["path"] or self.disk["old"]) or event == "ask" and by in SESSIONS and not self.disk["path"]:
            self.lost = f"no login is there {here}"

    # --- what happens without fsh ---------------------------------------------------------------------------

    def act(self, what: str, who: str) -> None:
        """One event of the script; one that is not possible now does nothing."""
        process = self.processes[who]
        if what == "step":
            process.step()
        elif what == "kill":
            process.kill()
        elif what == "refuse":
            process.liked = False
        elif self.driver.get(who) == "asked":
            self.driver[who] = "busy"
            self.fox.add(who)
            self.log("spawn", who)
        elif who in self.driver and who not in self.has_driver:  # the driver notices that fsh has gone, and takes Firefox along
            del self.driver[who]
            self.fox.discard(who)
            self.log("driver_gone", who)
        else:
            process.closing = True

    def calm(self) -> World:
        """No more accidents: everybody goes on until all browsers are closed."""
        for _ in range(200):
            if not (self.driver or any(p.run and not p.run.dead for p in self.processes.values())):
                return self
            for who in WHO:
                self.act("outside", who)
                process = self.processes[who]
                if process.run and not process.run.dead:
                    process.step()
        return self

    # --- the outside of fsh -----------------------------------------------------------------------------------

    def _me(self) -> Process:
        assert self.now
        return self.now

    @contextmanager
    def running(self) -> Iterator[World]:
        world = self
        seconds = [0.0]

        def monotonic() -> float:  # a watch that goes on by itself: whoever waits sees the end of it
            seconds[0] += 1
            return seconds[0]

        class Name:
            """The name of a folder on the disk."""

            def __init__(self, what: str) -> None:
                self.what = what

            def exists(self) -> bool:
                return world.disk[self.what]

            def rename(self, to: Name) -> None:
                me = world._me()
                me.pause()
                if not world.disk[self.what]:
                    raise FileNotFoundError
                world.disk[self.what], world.disk[to.what] = False, True
                world.log({"path": "aside", "new": "into", "old": "put_back"}[self.what], me.name)

        def rmtree(name: Name, ignore_errors: bool = False) -> None:
            me = world._me()
            me.pause()
            world.disk[name.what] = False
            world.log(f"drop_{name.what}", me.name)

        class Place(firefox.Folder):
            def __init__(self, _: object) -> None:
                self.path, self.new, self.old = Name("path"), Name("new"), Name("old")  # type: ignore[assignment]
                self.me = world._me()

            def lock(self) -> int | None:
                self.me.pause()
                free = not world.holds
                if free:
                    world.holds.add(self.me.name)
                world.log("lock", self.me.name, ok=free)
                return LOCK if free else None

            def unlock(self, _: int) -> None:
                self.me.pause()
                world.holds.discard(self.me.name)
                world.log("unlock", self.me.name)

            def left(self) -> bool:
                self.me.pause()
                found = bool(world.driver or world.fox)
                world.log("look", self.me.name, found=found)
                return found

            def end(self) -> None:
                self.me.pause()
                world.driver.clear()
                world.fox.clear()
                world.log("end", self.me.name)

        class Browser:
            def __init__(self, me: Process) -> None:
                self.me = me

            def close(self) -> None:
                me = self.me
                me.pause()
                world.fox.discard(me.name)
                world.log("shut", me.name)
                me.pause()
                world.driver.pop(me.name, None)
                world.has_driver.discard(me.name)
                world.log("stop", me.name)

        def start(folder: Name, _: Site) -> Browser:
            me = world._me()
            me.pause()
            if folder.what == "new":
                world.disk["new"] = True
            world.driver[me.name] = "idle"
            world.has_driver.add(me.name)
            world.log("driver", me.name)
            me.pause()
            world.driver[me.name] = "asked"
            world.log("ask", me.name)
            while me.name not in world.fox:
                me.pause()
            return Browser(me)

        def signed_in(browser: Browser, _: Site) -> reader.Trouble | None:
            browser.me.until_closed()
            return None if browser.me.liked else reader.Trouble("LOGIN_REQUIRED", "no")

        nothing = lambda *_: None
        switches = SimpleNamespace(opened=lambda: nullcontext(True), clock=lambda: 0.0, state=lambda *_: ("on", ""), _row=nothing, login=nothing, free_page=nothing, turn_on=nothing, keep_login=nothing, step=nothing,
                                   put_back=nothing, turn_off=nothing, stop=nothing, day_of=nothing)
        with mock.patch.multiple(firefox, Folder=Place, start=start, undisturbed=nullcontext, shutil=SimpleNamespace(rmtree=rmtree), time=SimpleNamespace(monotonic=monotonic, sleep=nothing)), \
                mock.patch.object(firefox.sites, "private_folder", lambda p, *_: p), mock.patch.object(command, "sites", switches), \
                mock.patch.multiple(reader, put_in=lambda *_: 1, signed_in=signed_in, keep=lambda *_: 1.0), \
                mock.patch.multiple(cookies, read=nothing, choose=lambda *_: cookies.Choice((), 0, 0, 1.0)):
            yield self

    def play(self, script: Sequence[tuple[str, str]]) -> World:
        with self.running():
            for what, who in script:
                self.act(what, who)
            self.calm()
        return self
