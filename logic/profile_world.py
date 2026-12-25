"""A computer on which agents and users want the browser profile, for SES-R3.

The real `start` and `user_window` run here, each as a process of its own that can be interrupted between any two calls to the outside and
killed at any moment. Only the outside is invented: the lock, the list of processes, Chrome and Playwright's driver. A killed process
does nothing more, also not its `finally`; the system closes its lock. Every event goes into `events`, for the TLA+ model."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from greenlet import greenlet

from fsh.browser import chrome, window
from fsh.core.output import CliError

AGENTS, USERS = ("a1", "a2"), ("u1", "u2")
WHO = AGENTS + USERS
LOCK = 11  # the number of the open lock file


class Killed(BaseException):
    pass


class Process:
    """One fsh command after the other; `step` runs it to its next call to the outside."""

    def __init__(self, world: World, name: str) -> None:
        self.world, self.name = world, name
        self.run: greenlet | None = None
        self.dead = False
        self.closing = False

    def step(self) -> None:
        if self.run is None or self.run.dead:
            self.dead, self.closing = False, False
            self.run = greenlet(self._session)
        self.world.now = self
        self.run.switch()

    def pause(self) -> None:
        """Every call to the outside begins here: others may act first, or this process is killed."""
        if not self.dead:
            self.world.scheduler.switch()
        if self.dead:
            raise Killed

    def _session(self) -> None:
        try:
            if self.name in USERS:
                window.user_window(Path("/profile"), [], False)
            else:
                context = chrome.start(Path("/profile"), ":1")
                while not self.closing:
                    self.pause()
                context.close()
        except (CliError, Killed):
            pass

    def kill(self) -> None:
        if self.run is None or self.run.dead:
            return
        self.dead = True
        self.world.shares.discard(self.name)
        self.world.has_driver.discard(self.name)
        self.world.log("kill", self.name)
        self.world.now = self
        self.run.switch()  # unwinds; `pause` refuses every call


class World:
    def __init__(self) -> None:
        self.scheduler = greenlet.getcurrent()
        self.processes = {name: Process(self, name) for name in WHO}
        self.now: Process | None = None
        self.shares: set[str] = set()  # who holds the lock: `u1` is the command, `u1 chrome` its Chrome
        self.driver: dict[str, str] = {}  # idle, asked, busy
        self.child: set[str] = set()  # made for the window, but not Chrome yet
        self.chrome: set[str] = set()
        self.has_driver: set[str] = set()  # the commands that still hold their driver
        self.events: list[dict] = []
        self.both: str | None = None

    def log(self, event: str, by: str, **more: object) -> None:
        self.events.append({"event": event, "by": by, **more})
        agent = sorted(self.chrome & set(AGENTS))
        user = sorted(self.chrome & set(USERS))
        if agent and user and not self.both:
            self.both = f"{agent[0]} and {user[0]} have it after event {len(self.events)}, {event} by {by}"

    # --- what happens without fsh ---------------------------------------------------------------------------

    def act(self, what: str, who: str) -> None:
        """One event of the script; one that is not possible now does nothing."""
        process = self.processes[who]
        if what == "step":
            process.step()
        elif what == "kill":
            process.kill()
        elif who in USERS and what == "outside":
            if who in self.child:  # the new process becomes Chrome
                self.child.discard(who)
                self.chrome.add(who)
                self.log("exec", who)
            elif who in self.chrome:  # the user closes the window
                self.chrome.discard(who)
                self.shares.discard(f"{who} chrome")
                self.log("closed", who)
        elif what == "outside":
            alone = who in self.driver and who not in self.has_driver
            if self.driver.get(who) == "asked":
                self.driver[who] = "busy"
                self.chrome.add(who)
                self.log("spawn", who)
            elif alone:  # the driver notices that fsh has gone, and takes Chrome along
                del self.driver[who]
                self.chrome.discard(who)
                self.log("driver_gone", who)
            else:
                process.closing = True

    def calm(self) -> World:
        """No more accidents: everybody goes on until all browsers are closed."""
        for _ in range(60):
            if not (self.chrome or self.child or self.driver or any(p.run and not p.run.dead for p in self.processes.values())):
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

        class Place:
            path = Path("/nonexistent/fsh-profile")

            def __init__(self, _: Path) -> None:
                self.me = world._me()
                self.tries = 0

            def lock(self) -> int | None:
                self.me.pause()
                free = not world.shares
                if free:
                    world.shares.add(self.me.name)
                world.log("lock", self.me.name, ok=free)
                return LOCK if free else None

            def unlock(self, _: int) -> None:
                self.me.pause()
                world.shares.discard(self.me.name)
                world.log("unlock", self.me.name)

            def browsers(self) -> list[chrome.Browser]:
                self.me.pause()
                found = [chrome.Browser(1, w in AGENTS) for w in WHO if w in world.chrome or w in world.driver]
                world.log("look", self.me.name, found=bool(found))
                return found

            def wait(self) -> bool:
                self.tries += 1
                return self.tries < 50

        class Driver:
            def __init__(self, me: Process) -> None:
                me.pause()
                self.me = me
                world.driver[me.name] = "idle"
                world.has_driver.add(me.name)
                world.log("driver", me.name)

            def stop(self) -> None:
                self.me.pause()
                world.driver.pop(self.me.name, None)
                world.has_driver.discard(self.me.name)
                world.log("stop", self.me.name)

        class Context:
            def __init__(self, me: Process) -> None:
                self.me = me

            def close(self) -> None:
                self.me.pause()
                world.chrome.discard(self.me.name)
                world.log("shut", self.me.name)

        def launch(driver: Driver, *_: object) -> Context:
            me = driver.me
            me.pause()
            world.driver[me.name] = "asked"
            world.log("ask", me.name)
            while me.name not in world.chrome:
                me.pause()
            return Context(me)

        class Window:
            pid = 1

            def __init__(self, _: list[str], *, pass_fds: tuple[int, ...] = (), **__: object) -> None:
                self.me = me = world._me()
                me.pause()
                world.child.add(me.name)
                if LOCK in pass_fds:  # what the real call hands on, not what it should
                    world.shares.add(f"{me.name} chrome")
                world.log("fork", me.name)

            def poll(self) -> int | None:
                self.me.pause()
                return None if self.me.name in world.child or self.me.name in world.chrome else 0

        with mock.patch.multiple(chrome, Profile=Place, private_folder=lambda p: p, installed=lambda: chrome.PROGRAMS[0], _check=lambda _: None,
                                 _driver=lambda *_: Driver(world._me()), _launch=launch), \
                mock.patch.multiple(window, subprocess=SimpleNamespace(Popen=Window), _open_by=lambda *_: True, time=SimpleNamespace(sleep=lambda _: None)), \
                mock.patch.dict("os.environ", {"DISPLAY": ":1"}):
            yield self

    def play(self, script: Sequence[tuple[str, str]]) -> World:
        with self.running():
            for what, who in script:
                self.act(what, who)
            self.calm()
            for p in self.processes.values():
                if p.run and not p.run.dead:
                    p.kill()
        return self
