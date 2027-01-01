"""Open the picture or page an application agent just saved."""
from __future__ import annotations

import html
import json
import os
import re
import stat
from contextlib import contextmanager
from shutil import which
from subprocess import DEVNULL, Popen

import appservices
import appsettings
import runtime
from desktop_mcp import _dispatch, _run

MAX_BYTES = 10 * 1024 * 1024
MAGIC = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff"}
MARKUP = (".svg", ".html")
UNSAFE = "Saved, not opened: it could run or load something"
SVG_NS = "http://www.w3.org/2000/svg"
FILTERS = frozenset("""
    filter fedropshadow fegaussianblur feoffset femerge femergenode feflood fecomposite
    fecolormatrix feblend
""".split())
FILTER_ATTRS = frozenset("""
    in in2 stddeviation result operator k1 k2 k3 k4 values type mode filterunits primitiveunits
""".split())
SVG = frozenset("""
    svg g defs title desc path rect circle ellipse line polyline polygon text tspan textpath
    lineargradient radialgradient stop clippath mask pattern marker symbol use style
""".split()) | FILTERS
HTML = frozenset("""
    html head body meta title style main header footer section article nav aside div span p
    h1 h2 h3 h4 h5 h6 ul ol li dl dt dd table thead tbody tfoot tr th td caption colgroup
    col figure figcaption br hr em strong b i u s small sub sup code pre blockquote
""".split())
VOID = {"meta", "col", "br", "hr"}
PLAIN = {"id", "class", "role", "lang", "dir", "title", "xml:lang", "xml:space"}
ATTRS = frozenset("""
    style colspan rowspan scope span x y x1 x2 y1 y2 cx cy r rx ry width height d points
    viewbox preserveaspectratio transform pathlength dx dy rotate textlength lengthadjust
    startoffset method spacing gradientunits gradienttransform spreadmethod fx fy fr offset
    clippathunits maskunits maskcontentunits patternunits patterncontentunits patterntransform
    markerunits markerwidth markerheight refx refy orient fill fill-opacity fill-rule stroke
    stroke-width stroke-opacity stroke-linecap stroke-linejoin stroke-miterlimit stroke-dasharray
    stroke-dashoffset opacity color stop-color stop-opacity clip-path clip-rule mask marker-start
    marker-mid marker-end display visibility overflow vector-effect paint-order shape-rendering
    text-rendering font-family font-size font-style font-weight font-stretch font-variant
    text-anchor dominant-baseline alignment-baseline baseline-shift letter-spacing word-spacing
    text-decoration writing-mode direction unicode-bidi filter color-interpolation
    color-interpolation-filters color-rendering clip cursor flood-color flood-opacity
    lighting-color pointer-events
""".split())
SPACES = " \t\r\n"
_SPACE = re.compile(r"[ \t\r\n]*")
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9-]*")
_ATTR = re.compile(r"""[ \t\r\n]+([A-Za-z][A-Za-z0-9:_-]*)[ \t\r\n]*=[ \t\r\n]*("[^"<]*"|'[^'<]*')""")
_END = re.compile(r"</([A-Za-z][A-Za-z0-9-]*)[ \t\r\n]*>")
_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_DOCTYPE = re.compile(r"<!DOCTYPE html>", re.ASCII | re.IGNORECASE)
_XML = re.compile(r'<\?xml version="1\.0"(?: encoding="UTF-8")?(?: standalone="(?:yes|no)")?\?>')
_CSS_BAD = re.compile(
    r"\\|image-set|(?:image|cross-fade|element|src)\s*\(|expression|(?<![\w-])behavior(?![\w-])|"
    r"-moz-binding|src\s*:|"
    r"@(?!media(?![\w-])|keyframes(?![\w-])|supports(?![\w-]))|"
    r"url\s*\((?!\s*#[A-Za-z0-9_.:-]+\s*\))", re.IGNORECASE)


def _attrs(text, at, svg_root=False):
    """Each attribute must start with whitespace. Stop only at a tag end."""
    attrs = {}
    while True:
        m = _ATTR.match(text, at)
        if m is None:
            at = _SPACE.match(text, at).end()
            if text.startswith("/>", at):
                return attrs, at + 2, True
            if text.startswith(">", at):
                return attrs, at + 1, False
            raise ValueError("unfinished tag")
        spelling, value = m.groups()
        name = spelling.lower()
        value = value[1:-1]
        if svg_root and name == "xmlns" and (spelling != "xmlns" or value != SVG_NS):
            raise ValueError("invalid SVG root namespace")
        if name in attrs:
            raise ValueError("duplicate attribute")
        attrs[name] = html.unescape(value)
        at = m.end()


def _allowed(name, attrs, svg):
    if name == "meta":
        return (set(attrs) == {"charset"} and attrs["charset"].lower() == "utf-8"
                or set(attrs) == {"name", "content"} and attrs["name"].lower() == "viewport"
                and not _CSS_BAD.search(attrs["content"]))
    for key, val in attrs.items():
        if key == "xmlns":
            if val != (SVG_NS if svg else "http://www.w3.org/1999/xhtml"):
                return False
        elif key == "xmlns:xlink":
            if val != "http://www.w3.org/1999/xlink":
                return False
        elif key in ("href", "xlink:href"):
            if not svg or not val.startswith("#") or _CSS_BAD.search(val):
                return False
        elif key in PLAIN or key.startswith(("aria-", "data-")):
            continue
        elif key == "type" and name == "style":
            if val != "text/css":
                return False
        elif _CSS_BAD.search(val) or not (key in ATTRS
                or name == "svg" and key == "version"
                or name in FILTERS and key in FILTER_ATTRS):
            return False
    return True


def _markup(data: bytes, svg_file: bool) -> bool:
    """Every literal '<' is consumed here. Even raw-text elements get only
    text and their own end tag. The viewer never sees unchecked markup."""
    try:
        text = data.decode("utf-8-sig")
        if _CONTROLS.search(text):
            return False
        if svg_file:
            decl = _XML.match(text)
            at = _SPACE.match(text, decl.end()).end() if decl else 0
            if (decl and at == decl.end()) or not text.startswith("<svg", at):
                return False
        else:
            decl = _DOCTYPE.match(text)
            if not decl:
                return False
            at = decl.end()
        seen, stack = False, []
        while at < len(text):
            end = text.find("<", at)
            end = len(text) if end < 0 else end
            body = text[at:end]
            raw = stack[-1][0].lower() if stack else ""
            if raw == "style" and ("&" in body or _CSS_BAD.search(body)):
                return False
            if not stack and body.strip(SPACES):
                return False
            at = end
            if at == len(text):
                break
            close = _END.match(text, at)
            if close:
                if not stack or (close[1] if svg_file else close[1].lower()) != stack[-1][0]:
                    return False
                stack.pop()
                at = close.end()
                continue
            if raw in ("style", "title", "desc"):
                return False
            if text.startswith("<!--", at):
                end = text.find("-->", at + 4)
                if end < 0:
                    return False
                body = text[at + 4:end]
                if body.startswith((">", "-")) or "--" in body or "<" in body:
                    return False
                at = end + 3
                continue
            tag = _NAME.match(text, at + 1)
            if not tag:
                return False
            name = tag[0].lower()
            svg_root = svg_file and not stack
            if svg_root and (seen or tag[0] != "svg"):
                return False
            svg = name == "svg" or bool(stack and stack[-1][1])
            if name not in (SVG if svg else HTML):
                return False
            attrs, at, short = _attrs(text, tag.end(), svg_root)
            if svg_root and "xmlns" not in attrs:
                return False
            if not _allowed(name, attrs, svg) or (short and not svg and name not in VOID):
                return False
            seen = True
            if not short and (svg or name not in VOID):
                stack.append((tag[0] if svg_file else name, svg))
        return seen and not stack
    except (UnicodeError, ValueError):
        return False


_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK


@contextmanager
def _file(path):
    """Walk the canonical folder and every name below it without links."""
    names = path.split("/")[1:]
    at = os.open("/", _DIR)
    try:
        for name in names[:-1]:
            deeper = os.open(name, _DIR, dir_fd=at)
            os.close(at)
            at = deeper
        fd = os.open(names[-1], _FILE, dir_fd=at)
        try:
            yield fd
        finally:
            os.close(fd)
    finally:
        os.close(at)


def _stamp(st):
    return st.st_dev, st.st_ino, st.st_mode, st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _newest(wrote, folder, real, began):
    newest = None
    for given in wrote:
        path = os.path.expanduser(given)
        ext = os.path.splitext(path)[1].lower()
        if not os.path.isabs(path) or path != os.path.normpath(path) \
                or not path.startswith(folder + "/") or ext not in (*MAGIC, *MARKUP):
            continue
        target = real + path[len(folder):]
        try:
            if os.path.realpath(path, strict=True) != target:
                continue
            with _file(target) as fd:
                st = os.fstat(fd)
                if stat.S_ISREG(st.st_mode) and st.st_nlink == 1 \
                        and st.st_mtime >= began - 1 \
                        and (newest is None or st.st_mtime_ns > newest[0]):
                    newest = st.st_mtime_ns, target, ext, _stamp(st)
        except (OSError, ValueError):
            continue
    return newest


def _shut(spec, path) -> str:
    """Why the person's rules keep `path` from being opened now ("" when they
    don't): "Never touch", "Look in" (the folder it saves in counts beside it)
    and its excluded paths. What can't be judged is not opened."""
    import apprules
    import exclusions

    class Saved(apprules.Ctx):
        boxed = True            # its save folder is a place of its own

    cfg = runtime.Config()
    sets, why = apprules.sets_for(cfg, spec, "=person")
    if why:
        return why
    why = apprules.judge(sets, "list", [path], Saved(spec, "/", "Read"))
    if why:
        return str(why)
    held, why = apprules.exclusion_specs(cfg, spec, "")
    if why or any(not exclusions.judge_path(path, apprules.ignore_of(one)).allowed
                  for one in held):
        return why or "it is one of its excluded paths"
    return ""


def _focus(screen):
    if not isinstance(screen, str) or screen == "main" or not appsettings._MONITOR.fullmatch(screen):
        return
    try:
        monitors = json.loads(_run(["hyprctl", "-j", "monitors"], timeout=2))
        if any(m.get("name") == screen for m in monitors):
            _dispatch(f'hl.dsp.focus({{ monitor = "{screen}" }})', "focusmonitor", screen)
    except Exception:  # noqa: BLE001 -- the viewer can still open
        pass


class Open:
    daemon = None

    def start(self, daemon):
        self.daemon = daemon

    def stop(self):
        self.daemon = None

    def turn_ended(self, agent_id, began, how, wrote):
        if how != "done" or not wrote:
            return None
        try:
            spec = runtime.Config().agent_by_id(agent_id)
            if not spec or spec.get("kind") != "app" or spec["settings"]["why"]:
                return None
            page, settings = spec["page"], spec["settings"]
            switch = appsettings.does_part(page, "files.open")
            if switch is None or settings["values"].get(switch["key"]) is not True:
                return None
        except Exception:  # noqa: BLE001 -- unknown choices never open a file
            return None

        try:
            return self._open(spec, page, settings, began, wrote)
        except Exception:  # noqa: BLE001 -- opening is optional
            return "Saved, not opened: could not open the file"

    def _open(self, spec, page, settings, began, wrote):
        if getattr(self.daemon, "locked", True) is not False:
            return "Saved, not opened: screen lock"
        chosen = settings["rules"]["paths.write"]
        if appsettings.folder_problem(chosen, page.manifest):
            return "Saved, not opened: the save folder could not be used"
        folder = os.path.expanduser(chosen)
        real = os.path.realpath(folder)
        got = _newest(wrote, folder, real, began)
        if got is None:
            return "Saved, not opened: no eligible picture or page"
        _, path, ext, stamp = got
        with _file(path) as fd:
            st = os.fstat(fd)
            if _stamp(st) != stamp:
                return "Saved, not opened: the file changed"
            if st.st_size > MAX_BYTES:
                return "Saved, not opened: the newest file is too large to open"
            if ext in MAGIC:
                good = os.read(fd, len(MAGIC[ext])) == MAGIC[ext]
            else:
                with os.fdopen(fd, "rb", closefd=False) as f:
                    data = f.read(MAX_BYTES + 1)
                good = len(data) <= MAX_BYTES and _markup(data, ext == ".svg")
        if not good:
            return UNSAFE
        screen = appsettings.does_part(page, "files.screen")
        if screen is not None:
            _focus(settings["values"].get(screen["key"]))
        with _file(path) as fd:
            if _stamp(os.fstat(fd)) != stamp or appsettings.folder_problem(chosen, page.manifest) \
                    or os.path.realpath(folder) != real:
                return "Saved, not opened: the file or folder changed"
            if getattr(self.daemon, "locked", True) is not False:
                return "Saved, not opened: screen lock"
            why = _shut(spec, path)
            if why:
                return f"Saved, not opened: {why}"
            prefix = ["uwsm-app", "--"] if which("uwsm-app") else []
            Popen([*prefix, "xdg-open", path], stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL,
                  start_new_session=True)
        return "Opened it"


service = Open()
appservices.register(service)
