#!/usr/bin/env python3
"""The handoff check of a design: is every state there, is every color a token, does it pass the accessibility lint.

    design_check.py <design-dir>            the whole check, after `npm run lint:report` and the screenshots
    design_check.py <design-dir> --static   all but the screenshots (before Playwright has run)
    design_check.py --self-test

<design-dir> is the design app (the ui-design template): design.json, src/, index.html, the lint report that
`npm run lint:report` writes to .design/lint.json and .design/lint-config.json, and the screenshots that
e2e/shots.spec.ts writes to shots/<width>/<screen>/<state>.png with a record in .design/shots/<width>/.

It fails the handoff on:
  states     design.json lacks a required state (ready, loading, empty, error, slow, large, realtime), a width, or
             gives a "none:" state no reason
  shots      a state has no screenshot at a width, a wrong-sized one, or one older than the code
  overflow   a state scrolls sideways at a width
  axe        the browser found an accessibility violation in a state
  console    a state logged an error or threw
  tokens     a color written outside src/tokens/ (hex, rgb() and the like, a named color)
  a11y-lint  an accessibility lint error, an accessibility rule that is not an error, or a comment turning one off
  portable   a screen (src/screens/) uses an HTML element, className, style, a DOM event or a browser API, or imports
             mock data: screens use only the primitives and get data through the contract
  mock-only  the design calls a network API or a remote URL, or reads the environment
  versions   the screenshot image and @playwright/test are not the same version

Exit 0 = the handoff may go, 1 = findings (one per line: <file>:<line>: <rule>: <what>), 2 = usage. Standard
library only.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import struct
import sys
import tempfile
from pathlib import Path

REQUIRED_STATES = ("ready", "loading", "empty", "error", "slow", "large", "realtime")
WIDTHS = {"desktop": (1024, 3840), "tablet": (600, 1023), "mobile": (320, 480)}
NAME_RE = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
A11Y_RULES = (
    "alt-text", "anchor-has-content", "anchor-is-valid", "aria-activedescendant-has-tabindex", "aria-props",
    "aria-proptypes", "aria-role", "aria-unsupported-elements", "autocomplete-valid", "click-events-have-key-events",
    "control-has-associated-label", "heading-has-content", "html-has-lang", "iframe-has-title", "img-redundant-alt",
    "interactive-supports-focus", "label-has-associated-control", "media-has-caption",
    "mouse-events-have-key-events", "no-access-key", "no-autofocus", "no-distracting-elements",
    "no-interactive-element-to-noninteractive-role", "no-noninteractive-element-interactions",
    "no-noninteractive-element-to-interactive-role", "no-noninteractive-tabindex", "no-redundant-roles",
    "no-static-element-interactions", "role-has-required-aria-props", "role-supports-aria-props", "scope",
    "tabindex-no-positive",
)
NAMED_COLORS = set("""
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue
chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen
darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue
darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick
floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink
indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray
lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid
mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen
paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown
royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow
springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen
""".split())
COLOR_PROP_RE = re.compile(
    r"^(?:--[\w-]+|color|background(?:-color)?|outline(?:-color)?|box-shadow|text-shadow|caret-color|accent-color"
    r"|border(?:-(?:top|right|bottom|left|block|inline|block-start|block-end|inline-start|inline-end))?(?:-color)?"
    r"|text-decoration(?:-color)?|text-emphasis(?:-color)?|column-rule(?:-color)?|fill|stroke|stop-color"
    r"|flood-color|lighting-color|scrollbar-color|-webkit-tap-highlight-color)$", re.I)
HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})(?![\w-])")
COLOR_FN_RE = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(", re.I)
DECLARATION_RE = re.compile(r"(?P<prop>-{0,2}[A-Za-z][\w-]*)\s*:\s*(?P<value>[^;{}]*)")
STRING_RE = re.compile(r"""(['"`])((?:\\.|(?!\1)[^\\\n])*)\1""")
STYLE_COLOR_RE = re.compile(
    r"""\b(?:[A-Za-z]*[cC]olor|background|fill|stroke)\s*[:=]\s*\{?\s*(['"`])([A-Za-z]+)\1""")
JSX_TAG_RE = re.compile(r"(?<![\w$.)\]])<([a-z][a-z0-9]*)(?=[\s/>])")
DOM_PROP_RE = re.compile(
    r"\b(className|style|on(?:Click|DoubleClick|ContextMenu|Mouse\w+|Key\w+|Input|Submit|Pointer\w+))\s*=")
BROWSER_API_RE = re.compile(r"\b(document|window|localStorage|sessionStorage|navigator)\s*\.")
MOCK_IMPORT_RE = re.compile(r"""\bfrom\s+(['"])[^'"]*/mocks(?:/[^'"]*)?\1""")
NETWORK_RES = (
    (re.compile(r"\bfetch\s*\("), "calls fetch()"),
    (re.compile(r"\bnew\s+(?:WebSocket|EventSource)\b"), "opens a live connection"),
    (re.compile(r"\bXMLHttpRequest\b"), "uses XMLHttpRequest"),
    (re.compile(r"\bsendBeacon\s*\("), "sends a beacon"),
    (re.compile(r"\bimport\.meta\.env\b|\bprocess\.env\b"), "reads the environment"),
    (re.compile(r"""\bfrom\s+(['"])axios\1"""), "imports an HTTP client"),
)
URL_RE = re.compile(r"\bhttps?://(?!www\.w3\.org/)[^\s'\"`)<>]+")
DISABLE_RE = re.compile(r"eslint-disable(?:-next-line|-line)?(?P<rules>[^\n*]*)")
IMAGE_RE = re.compile(r"mcr\.microsoft\.com/playwright:v(\d+\.\d+\.\d+)")
SOURCE_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".css")
SKIP_DIRS = {"node_modules", "dist", "shots", ".design", "playwright-report", "test-results", "tools", ".git"}


class Findings:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.items: list[tuple[str, int, str, str]] = []

    def add(self, path: Path | str, line: int, rule: str, message: str) -> None:
        name = str(path.relative_to(self.root)) if isinstance(path, Path) else path
        self.items.append((name, line, rule, message))

    def lines(self) -> list[str]:
        return [f"{path}:{line}: {rule}: {message}" for path, line, rule, message in sorted(set(self.items))]


# ---------------------------------------------------------------------------------------------------- reading

def strip_js_comments(text: str) -> str:
    """The code with its comments blanked (lines kept). Strings stay. An apostrophe between letters (JSX text such as
    "Don't") opens no string, and a quote left open ends at the line's end."""
    out: list[str] = []
    state, prev, braces, templates = "code", "", 0, []
    i, n = 0, len(text)
    while i < n:
        c, nxt = text[i], text[i + 1] if i + 1 < n else ""
        if state == "code":
            if c == "/" and nxt in "/*":
                state = "line" if nxt == "/" else "block"
                out.append("  ")
                i += 2
                continue
            apostrophe = c == "'" and i > 0 and text[i - 1].isalpha() and nxt.isalpha()
            if c in "'\"`" and not apostrophe:
                state = {"'": "single", '"': "double", "`": "template"}[c]
            elif c == "{":
                braces += 1
            elif c == "}":
                if templates and templates[-1] == braces:
                    templates.pop()
                    state = "template"
                else:
                    braces -= 1
            elif c == "/" and (prev == "" or prev in "(,=:[!&|?{};+-*%~^"):
                state = "regex"
            out.append(c)
            prev = c if not c.isspace() else prev
        elif state in ("line", "block"):
            if state == "block" and c == "*" and nxt == "/":
                state = "code"
                out.append("  ")
                i += 2
                continue
            if c == "\n" and state == "line":
                state = "code"
            out.append("\n" if c == "\n" else " ")
        elif c == "\\":
            out.append(text[i:i + 2])
            i += 2
            continue
        elif state == "template":
            if c == "`":
                state, prev = "code", c
            elif c == "$" and nxt == "{":
                templates.append(braces)
                state, prev = "code", "{"
                out.append("${")
                i += 2
                continue
            out.append(c)
        else:
            closing = {"single": "'", "double": '"', "regex": "/"}[state]
            if c == closing or c == "\n":
                state, prev = "code", c
            out.append(c)
        i += 1
    return "".join(out)


def strip_css_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def sources(root: Path, folder: str = "src") -> list[Path]:
    base = root / folder
    if not base.is_dir():
        return []
    found = []
    for path in sorted(base.rglob("*")):
        if path.is_file() and path.suffix in SOURCE_SUFFIXES and not SKIP_DIRS & set(path.relative_to(root).parts):
            found.append(path)
    return found


def is_test(path: Path) -> bool:
    return bool(re.search(r"\.(test|spec)\.[jt]sx?$", path.name)) or path.name.startswith("setupTests.")


def newest(paths: list[Path]) -> Path | None:
    existing = [p for p in paths if p.exists()]
    return max(existing, key=lambda p: p.stat().st_mtime_ns) if existing else None


def png_size(path: Path) -> tuple[int, int] | None:
    try:
        head = path.read_bytes()[:24]
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", head[16:24])
    return width, height


def load_json(path: Path, findings: Findings, rule: str, missing: str) -> object | None:
    if not path.is_file():
        findings.add(str(path.relative_to(findings.root)), 1, rule, missing)
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        findings.add(path, 1, rule, f"not readable JSON: {error}")
        return None


# ---------------------------------------------------------------------------------------------------- the checks

def check_design(root: Path, findings: Findings) -> dict | None:
    path = root / "design.json"
    design = load_json(path, findings, "states", "no design.json: it lists every screen, state and width")
    if not isinstance(design, dict):
        return None
    if not isinstance(design.get("now"), str) or not re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", design["now"]):
        findings.add(path, 1, "states", '"now" must be a fixed UTC time such as 2026-03-02T09:00:00Z')
    widths = design.get("widths") if isinstance(design.get("widths"), dict) else {}
    for name, (low, high) in WIDTHS.items():
        size = widths.get(name)
        if not isinstance(size, dict) or not isinstance(size.get("width"), int) or not isinstance(size.get("height"), int):
            findings.add(path, 1, "states", f'widths needs "{name}" with a width and a height in px')
        elif not low <= size["width"] <= high:
            findings.add(path, 1, "states", f"the {name} width {size['width']} px is outside {low}-{high} px")
    screens = design.get("screens") if isinstance(design.get("screens"), dict) else {}
    if not screens:
        findings.add(path, 1, "states", "no screens")
    for screen, spec in screens.items():
        if not NAME_RE.match(screen):
            findings.add(path, 1, "states", f'screen "{screen}": use lower-case words and hyphens')
        states = spec.get("states") if isinstance(spec, dict) and isinstance(spec.get("states"), dict) else {}
        if not isinstance(spec, dict) or not str(spec.get("title", "")).strip():
            findings.add(path, 1, "states", f'screen "{screen}" has no title')
        for state in REQUIRED_STATES:
            if state not in states:
                findings.add(path, 1, "states", f'screen "{screen}" has no "{state}" state')
        for state, description in states.items():
            text = str(description).strip()
            if not NAME_RE.match(state):
                findings.add(path, 1, "states", f'{screen} "{state}": use lower-case words and hyphens')
            if not text:
                findings.add(path, 1, "states", f"{screen} {state}: say what the state shows")
            elif text.startswith("none:"):
                if state == "ready":
                    findings.add(path, 1, "states", f"{screen} ready: every screen has a ready state")
                elif len(text[5:].split()) < 4:
                    findings.add(path, 1, "states", f"{screen} {state}: a state that does not apply says why")
    return {"widths": widths, "screens": screens}


def drawn_states(design: dict) -> list[tuple[str, str]]:
    return [(screen, state) for screen, spec in design["screens"].items() if isinstance(spec, dict)
            for state, text in (spec.get("states") or {}).items() if not str(text).strip().startswith("none:")]


def check_shots(root: Path, design: dict, findings: Findings) -> None:
    code = newest(sources(root) + [root / "design.json", root / "index.html"])
    for width, size in design["widths"].items():
        if not isinstance(size, dict) or not isinstance(size.get("width"), int):
            continue
        for screen, state in drawn_states(design):
            label = f"{screen} {state} at {width}"
            record_path = root / ".design" / "shots" / width / f"{screen}--{state}.json"
            image = root / "shots" / width / screen / f"{state}.png"
            if not record_path.is_file() or not image.is_file():
                findings.add(f"shots/{width}/{screen}/{state}.png", 1, "shots", f"no screenshot of {label}")
                continue
            measured = png_size(image)
            if measured is None:
                findings.add(image, 1, "shots", f"{label}: not a PNG")
            elif measured[0] != size["width"] or measured[1] < size.get("height", 0):
                findings.add(image, 1, "shots", f"{label}: {measured[0]}x{measured[1]} px, the viewport is "
                                                f"{size['width']}x{size.get('height')} px")
            if code and min(image.stat().st_mtime_ns, record_path.stat().st_mtime_ns) < code.stat().st_mtime_ns:
                findings.add(image, 1, "shots", f"{label}: older than {code.relative_to(root)}; take the screenshots again")
            try:
                record = json.loads(record_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                findings.add(record_path, 1, "shots", f"{label}: the record is not readable JSON")
                continue
            if record.get("overflow", 0) > 0:
                findings.add(image, 1, "overflow", f"{label} scrolls sideways by {record['overflow']} px")
            for message in record.get("errors", []):
                findings.add(image, 1, "console", f"{label}: {str(message).splitlines()[0][:200]}")
            for violation in record.get("axe", []):
                where = ", ".join(violation.get("targets", [])[:3])
                findings.add(image, 1, "axe", f"{label}: {violation.get('id')} ({violation.get('impact')}): "
                                              f"{violation.get('help')}; at {where}")


def css_colors(path: Path, text: str, findings: Findings) -> None:
    clean = strip_css_comments(text)
    for match in DECLARATION_RE.finditer(clean):
        prop, value = match.group("prop"), match.group("value")
        line = line_of(clean, match.start("value"))
        raw = HEX_RE.search(value) or COLOR_FN_RE.search(value)
        if raw:
            findings.add(path, line, "tokens", f"{prop}: {raw.group().rstrip('(')} is not a token; use var(--color-...)")
            continue
        if COLOR_PROP_RE.match(prop):
            plain = value
            while re.search(r"var\([^()]*\)", plain):
                plain = re.sub(r"var\([^()]*\)", " ", plain)
            plain = re.sub(r"""(['"]).*?\1""", " ", plain)
            for word in re.findall(r"(?<![\w-])[A-Za-z]+(?![\w-])", plain):
                if word.lower() in NAMED_COLORS:
                    findings.add(path, line, "tokens", f"{prop}: the color {word} is not a token; use var(--color-...)")


def script_colors(path: Path, code: str, findings: Findings) -> None:
    for match in STRING_RE.finditer(code):
        text = match.group(2)
        line = line_of(code, match.start())
        if HEX_RE.fullmatch(text.strip()) or re.search(r"(?:[:(,]\s*|\b(?:solid|dashed|dotted)\s+)#[0-9a-fA-F]{3}", text):
            findings.add(path, line, "tokens", f'"{text[:40]}" holds a color; take it from the tokens')
        elif re.search(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(\s*[\d.]", text, re.I):
            findings.add(path, line, "tokens", f'"{text[:40]}" holds a color; take it from the tokens')
    for match in STYLE_COLOR_RE.finditer(code):
        if match.group(2).lower() in NAMED_COLORS:
            findings.add(path, line_of(code, match.start()), "tokens",
                         f'the color "{match.group(2)}" is not a token; take it from the tokens')


def check_sources(root: Path, findings: Findings) -> None:
    for path in sources(root):
        relative = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        is_css = path.suffix == ".css"
        code = strip_css_comments(text) if is_css else strip_js_comments(text)
        for match in DISABLE_RE.finditer(text):
            rules = match.group("rules").strip()
            if not rules or "jsx-a11y" in rules:
                findings.add(path, line_of(text, match.start()), "a11y-lint",
                             "a comment turns accessibility lint off; fix the markup instead")
        if is_test(path):
            continue
        if not relative.startswith("src/tokens/"):
            if is_css:
                css_colors(path, text, findings)
            else:
                script_colors(path, code, findings)
        for pattern, what in NETWORK_RES if not is_css else ():
            for match in pattern.finditer(code):
                findings.add(path, line_of(code, match.start()), "mock-only",
                             f"{what}: a design runs on mock data only")
        for match in URL_RE.finditer(code):
            findings.add(path, line_of(code, match.start()), "mock-only",
                         f"{match.group()[:60]}: a design loads nothing from another host")
        if relative.startswith("src/screens/") and not is_css:
            check_portable(path, code, findings)


def check_portable(path: Path, code: str, findings: Findings) -> None:
    for match in JSX_TAG_RE.finditer(code):
        findings.add(path, line_of(code, match.start()), "portable",
                     f"<{match.group(1)}> in a screen; use a primitive (src/primitives) so the screen ports")
    for match in DOM_PROP_RE.finditer(code):
        findings.add(path, line_of(code, match.start()), "portable",
                     f"{match.group(1)} in a screen; a primitive owns styling and events (onPress)")
    for match in BROWSER_API_RE.finditer(code):
        findings.add(path, line_of(code, match.start()), "portable",
                     f"{match.group(1)} in a screen; a browser API belongs in a primitive or the app shell")
    if path.suffix in (".ts", ".tsx") and MOCK_IMPORT_RE.search(code):
        match = MOCK_IMPORT_RE.search(code)
        findings.add(path, line_of(code, match.start()) if match else 1, "portable",
                     "a screen imports mock data; it gets data through the contract's api")


def check_html(root: Path, findings: Findings) -> None:
    path = root / "index.html"
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    for match in re.finditer(r"<style[^>]*>(.*?)</style>", text, re.S | re.I):
        css_colors(path, "\n" * (line_of(text, match.start(1)) - 1) + match.group(1), findings)
    for match in re.finditer(r"""\bstyle\s*=\s*(['"])(.*?)\1""", text, re.S | re.I):
        css_colors(path, "\n" * (line_of(text, match.start(2)) - 1) + "x{" + match.group(2) + "}", findings)
    for match in re.finditer(r"""\b(?:src|href)\s*=\s*(['"])(https?://[^'"]+)\1""", text, re.I):
        findings.add(path, line_of(text, match.start()), "mock-only",
                     f"{match.group(2)[:60]}: a design loads nothing from another host")


def severity(value: object) -> object:
    return value[0] if isinstance(value, list) and value else value


def check_lint(root: Path, findings: Findings) -> None:
    report_path = root / ".design" / "lint.json"
    report = load_json(report_path, findings, "a11y-lint", "no lint report; run npm run lint:report")
    if isinstance(report, list):
        for entry in report:
            file = Path(entry.get("filePath", ""))
            name = file.relative_to(root).as_posix() if file.is_absolute() and root in file.parents else str(file)
            for message in entry.get("messages", []):
                rule = message.get("ruleId") or ""
                if message.get("fatal"):
                    findings.add(name, message.get("line", 1), "a11y-lint", f"the linter cannot read it: "
                                                                          f"{message.get('message', '')[:120]}")
                elif rule.startswith("jsx-a11y"):
                    findings.add(name, message.get("line", 1), "a11y-lint", f"{rule}: {message.get('message', '')}")
        code = newest(sources(root) + [root / "eslint.config.js"])
        if code and report_path.stat().st_mtime_ns < code.stat().st_mtime_ns:
            findings.add(report_path, 1, "a11y-lint",
                         f"older than {code.relative_to(root)}; run npm run lint:report again")
    config = load_json(root / ".design" / "lint-config.json", findings, "a11y-lint",
                       "no lint config; run npm run lint:report")
    if isinstance(config, dict):
        rules = config.get("rules") if isinstance(config.get("rules"), dict) else {}
        for rule in A11Y_RULES:
            value = rules.get(f"jsx-a11y-x/{rule}", rules.get(f"jsx-a11y/{rule}"))
            if severity(value) not in (2, "error"):
                findings.add(".design/lint-config.json", 1, "a11y-lint",
                             f"the accessibility rule {rule} is not an error in eslint.config.js")


def check_versions(root: Path, findings: Findings) -> None:
    makefile, package = root / "Makefile", root / "package.json"
    if not makefile.is_file() or not package.is_file():
        return
    image = IMAGE_RE.search(makefile.read_text(encoding="utf-8", errors="replace"))
    try:
        wanted = json.loads(package.read_text(encoding="utf-8")).get("devDependencies", {}).get("@playwright/test")
    except ValueError:
        return
    if image and wanted and image.group(1) != wanted:
        findings.add(makefile, 1, "versions", f"the screenshot image is Playwright {image.group(1)}, "
                                              f"package.json has @playwright/test {wanted}; make them equal")


def run(root: Path, static: bool = False) -> list[str]:
    findings = Findings(root)
    design = check_design(root, findings)
    check_sources(root, findings)
    check_html(root, findings)
    check_lint(root, findings)
    check_versions(root, findings)
    if design is not None and not static:
        check_shots(root, design, findings)
    return findings.lines()


# ---------------------------------------------------------------------------------------------------- self-test

def _png(width: int, height: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)


GOOD_FILES = {
    "design.json": json.dumps({
        "now": "2026-03-02T09:00:00Z",
        "widths": {"desktop": {"width": 1440, "height": 900}, "tablet": {"width": 768, "height": 1024},
                   "mobile": {"width": 360, "height": 800}},
        "screens": {"list": {"title": "Items", "states": {
            "ready": "rows", "loading": "placeholders", "empty": "none: the list always has rows by contract",
            "error": "a retry", "slow": "still loading", "large": "many rows", "realtime": "a new row"}}},
    }),
    "index.html": '<!doctype html><html lang="en"><head><style>body { margin: 0; }</style></head>'
                  '<body><svg xmlns="http://www.w3.org/2000/svg"></svg><div id="root"></div></body></html>',
    "Makefile": "IMAGE ?= mcr.microsoft.com/playwright:v1.64.1-noble\n",
    "package.json": json.dumps({"devDependencies": {"@playwright/test": "1.64.1"}}),
    "eslint.config.js": "export default [];\n",
    "src/tokens/tokens.ts": 'export const colors = { text: "#14181f", line: "rgb(0 0 0 / 10%)" };\n',
    "src/primitives/box.module.css": "/* color: #fff in a comment */\n.box {\n  border: var(--border) solid transparent;\n"
                                     "  color: var(--color-text-default);\n}\n.box:hover { color: currentColor; }\n",
    "src/primitives/Box.tsx": 'import css from "./box.module.css";\n// a primitive owns the DOM\n'
                              'export function Box() {\n  return <div className={css.box} style={{ gap: "var(--space-2)" }} />;\n}\n',
    "src/screens/List.tsx": 'import type { Api } from "../contract/api";\nimport { Box } from "../primitives/Box";\n'
                            "// fetch(\"/api\") would be wrong here, but this is a comment\n"
                            "export function List({ api }: { api: Api }) {\n  const label = `Order #${api.id}`;\n"
                            "  return <Box />; // Don't use a <div> here\n}\n",
    "src/screens/List.test.tsx": 'import { data } from "../mocks/data";\nit("x", () => expect(data).toBeDefined());\n',
    "src/mocks/data.ts": 'export const data = [{ id: "1", name: "Ann" }];\n',
    "src/contract/api.ts": "export interface Api { id: string }\n",
}


def _write_good(root: Path) -> None:
    for name, text in GOOD_FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    design = json.loads(GOOD_FILES["design.json"])
    states = [state for state, text in design["screens"]["list"]["states"].items() if not text.startswith("none:")]
    for width, size in design["widths"].items():
        for state in states:
            image = root / "shots" / width / "list" / f"{state}.png"
            image.parent.mkdir(parents=True, exist_ok=True)
            image.write_bytes(_png(size["width"], size["height"] + 200))
            record = root / ".design" / "shots" / width / f"list--{state}.json"
            record.parent.mkdir(parents=True, exist_ok=True)
            record.write_text(json.dumps({"overflow": 0, "errors": [], "axe": []}), encoding="utf-8")
    (root / ".design" / "lint.json").write_text(json.dumps([{"filePath": str(root / "src/screens/List.tsx"),
                                                             "messages": []}]), encoding="utf-8")
    rules = {f"jsx-a11y-x/{rule}": [2] for rule in A11Y_RULES}
    (root / ".design" / "lint-config.json").write_text(json.dumps({"rules": rules}), encoding="utf-8")
    _age(root)


def _age(root: Path) -> None:
    """Sources an hour old, the lint report and the screenshots new, as after a run."""
    old = 1_700_000_000
    for path in root.rglob("*"):
        if path.is_file():
            new = ".design" in path.parts or "shots" in path.parts
            os.utime(path, (old + 3600, old + 3600) if new else (old, old))


def self_test() -> int:
    def check(name: str, change, rule: str, needle: str, static: bool = False) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_good(root)
            change(root)
            found = run(root, static)
            assert any(f": {rule}: " in line and needle in line for line in found), (name, found)

    def edit(name: str, old: str, new: str, age: bool = True):
        def change(root: Path) -> None:
            path = root / name
            text = path.read_text(encoding="utf-8")
            assert old in text, (name, old)
            path.write_text(text.replace(old, new), encoding="utf-8")
            if age:
                _age(root)
        return change

    def put(name: str, text: str, age: bool = True):
        def change(root: Path) -> None:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            if age:
                _age(root)
        return change

    def record(width: str, state: str, **values):
        return put(f".design/shots/{width}/list--{state}.json", json.dumps({"overflow": 0, "errors": [], "axe": [],
                                                                             **values}))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_good(root)
        assert run(root) == [], run(root)
        assert run(root, static=True) == []
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            assert main([str(root)]) == 0
        (root / "src/primitives/Box.tsx").touch()
        assert any("a11y-lint" in line and "older than" in line for line in run(root)), run(root)
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()), \
            contextlib.redirect_stderr(io.StringIO()):
        assert main([tmp]) == 1, "an empty directory has no design.json"
        assert main([]) == 2

    check("missing state", edit("design.json", '"slow": "still loading", ', ""), "states", 'no "slow" state')
    check("none without reason", edit("design.json", "none: the list always has rows by contract", "none: no"),
          "states", "says why")
    check("ready never none", edit("design.json", '"ready": "rows"', '"ready": "none: there is nothing to see here"'),
          "states", "every screen has a ready state")
    check("missing width", edit("design.json", '"tablet": {"width": 768, "height": 1024}, ', ""), "states", "tablet")
    check("mobile too wide", edit("design.json", '"width": 360', '"width": 600'), "states", "mobile width 600")
    check("hex in css", edit("src/primitives/box.module.css", "var(--color-text-default)", "#333"), "tokens", "#333")
    check("named in css", edit("src/primitives/box.module.css", "solid transparent", "solid red"), "tokens", "red")
    check("fallback in css", edit("src/primitives/box.module.css", "var(--color-text-default)",
                                  "var(--color-text-default, #fff)"), "tokens", "#fff")
    check("rgb in tsx", edit("src/primitives/Box.tsx", '"var(--space-2)"', '"var(--space-2)", color: "rgb(0 0 0)"'),
          "tokens", "rgb(0 0 0)")
    check("named in style", edit("src/primitives/Box.tsx", '"var(--space-2)"', '"var(--space-2)", color: "white"'),
          "tokens", "white")
    check("html style", edit("index.html", "margin: 0;", "margin: 0; background: #fafafa;"), "tokens", "#fafafa")
    check("div in a screen", edit("src/screens/List.tsx", "return <Box />;", "return <div>x</div>;"),
          "portable", "<div>")
    check("className in a screen", edit("src/screens/List.tsx", "<Box />", '<Box className="x" />'),
          "portable", "className")
    check("browser api in a screen", edit("src/screens/List.tsx", "const label", "window.scrollTo(0, 0);\n  const label"),
          "portable", "window")
    check("mocks in a screen", edit("src/screens/List.tsx", 'import type { Api }', 'import { data } from "../mocks/data";\n'
                                                                                 'import type { Api }'),
          "portable", "imports mock data")
    check("fetch", put("src/app/load.ts", 'export const load = () => fetch("/api/items");\n'), "mock-only", "fetch()")
    check("remote image", put("src/mocks/avatar.ts", 'export const avatar = "https://cdn.example.com/a.png";\n'),
          "mock-only", "cdn.example.com")
    check("environment", put("src/app/env.ts", "export const base = import.meta.env.VITE_API;\n"),
          "mock-only", "reads the environment")
    check("remote script", edit("index.html", "</head>", '<script src="https://cdn.example.com/x.js"></script></head>'),
          "mock-only", "cdn.example.com")
    check("a11y lint error", put(".design/lint.json", json.dumps([{"filePath": "src/screens/List.tsx", "messages": [
        {"ruleId": "jsx-a11y-x/alt-text", "severity": 2, "message": "img needs alt", "line": 3}]}])),
          "a11y-lint", "jsx-a11y-x/alt-text")
    check("a11y rule off", put(".design/lint-config.json", json.dumps({"rules": {
        **{f"jsx-a11y-x/{rule}": "error" for rule in A11Y_RULES}, "jsx-a11y-x/alt-text": "off"}})),
          "a11y-lint", "alt-text is not an error")
    check("disable comment", edit("src/primitives/Box.tsx", "// a primitive owns the DOM",
                                  "// eslint-disable-next-line jsx-a11y-x/no-autofocus"), "a11y-lint", "turns")
    check("lint report missing", lambda root: (root / ".design/lint.json").unlink(), "a11y-lint", "no lint report")
    check("screenshot missing", lambda root: (root / "shots/mobile/list/slow.png").unlink(), "shots",
          "no screenshot of list slow at mobile")
    check("screenshot width", lambda root: (root / "shots/tablet/list/ready.png").write_bytes(_png(800, 1100)),
          "shots", "800x1100")
    check("screenshot stale", lambda root: (root / "src/screens/List.tsx").touch(), "shots", "older than")
    check("overflow", record("mobile", "large", overflow=24), "overflow", "scrolls sideways by 24 px")
    check("axe", record("desktop", "error", axe=[{"id": "color-contrast", "impact": "serious", "help": "contrast",
                                                  "targets": ["#root .x"]}]), "axe", "color-contrast")
    check("console", record("tablet", "realtime", errors=["TypeError: x is undefined"]), "console", "TypeError")
    check("versions", edit("package.json", "1.64.1", "1.65.0"), "versions", "1.65.0")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_good(root)
        shutil.rmtree(root / "shots")
        assert run(root, static=True) == [], run(root, static=True)
        assert any(": shots: " in line for line in run(root))
    code = strip_js_comments('const a = "x // y"; // gone\nconst b = /re\\/g/; /* also\ngone */ const c = `t ${d} //`;\n'
                             "<p>Don't</p> // gone\n")
    assert '"x // y"' in code and "gone" not in code and "`t ${d} //`" in code and code.count("\n") == 4, code
    print("self-test passed")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("design", nargs="?", help="the design app's directory")
    parser.add_argument("--static", action="store_true", help="skip the screenshots and their records")
    parser.add_argument("--self-test", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2
    if args.self_test:
        return self_test()
    if not args.design or not Path(args.design).is_dir():
        print("usage: design_check.py <design-dir> [--static]", file=sys.stderr)
        return 2
    found = run(Path(args.design).resolve(), args.static)
    for line in found:
        print(line)
    print(f"design check: {len(found)} finding(s)" if found else "design check: passed", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
