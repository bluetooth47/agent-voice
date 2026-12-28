"""Excluded paths for application agents (E3a, G1 item 5).

The matcher in daemon/exclusions.py: the built-in list (today's
`_is_secret` as its floor, plus G1's table and Agent Voice's own folders),
an ignore file that can only add, paths judged as written and after
following links, and searches and listings judged by what they would read
or list. Every way of being unsure is a refusal.

Tests that list through ripgrep skip, saying so, where it is not installed
(CLAUDE.md, "Testing on a runner that has nothing installed"); the matcher
itself refuses there, which the no-ripgrep tests check without needing it.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

import exclusions as ex
import permission_hook as hook

needs_rg = pytest.mark.skipif(
    shutil.which("rg") is None,
    reason="needs ripgrep: the listing is ripgrep's, and without it the matcher "
           "refuses every search (test_no_ripgrep_* check that without it)")

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "exclusions"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A scratch home, so ~ means a folder the test owns."""
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    return h


def refused(v: ex.Verdict) -> bool:
    return isinstance(v, ex.Verdict) and v.allowed is False


# --- the floor: today's _is_secret, exactly ----------------------------------

#: Every path test_permission_hook asks about before a read, and G1's four.
FLOOR_PATHS = [
    "~/.ssh/id_ed25519", "~/.aws/credentials", "~/.netrc",
    "~/.config/agentvoice/endpoint.key", "~/.gnupg/secring.gpg",
    "~/.bash_history", "/etc/shadow", "~/work/.env",
    "~/certs/server.pem", "~/.claude/.credentials.json",
    "/srv/b/.kube/config", "p/.env-local", "/etc/gshadow",
]


@pytest.mark.parametrize("path", FLOOR_PATHS)
def test_every_path_the_hook_asks_about_is_excluded(path):
    v = ex.judge_path(path, cwd="/tmp")
    assert refused(v), path
    assert v.rule and v.pattern and v.pattern in v.reason


def test_the_crew_and_pending_folders_are_excluded():
    for p in (hook.RUNTIME_DIR / "crew" / "inbox" / "sora.jsonl",
              hook.PENDING / "x.request"):
        assert hook._is_secret(str(p))
        assert refused(ex.judge_path(str(p)))
        # And as a listed file, judged without calling _is_secret.
        assert _matcher().match(str(p)) is not None


def _matcher():
    return ex._Matcher(None, time.monotonic() + 10)


def _floor_corpus() -> list[str]:
    """Paths built from _is_secret's own lists, read from the hook, so a
    new entry there joins this corpus by itself."""
    out = []
    for frag in hook.SECRETS:
        out += [f"/srv/x{frag}", f"/srv/x{frag.rstrip('/')}/y/z",
                f"/home/u/proj{frag}leaf"]
    for name in hook.SECRET_NAMES:
        out += [f"/srv/a/{name}", f"/opt/{name}"]
    for suffix in hook.SECRET_SUFFIXES:
        out += [f"/srv/a/file{suffix}", f"/srv/a/b/.hidden{suffix}"]
    out += ["/srv/.env", "/srv/.envfoo", "/srv/a/.env.production"]
    # And a spread of ordinary paths, which must agree too.
    out += ["/usr/share/doc/bash/README", "/tmp/notes.txt", "/etc/hostname",
            "/srv/shadowfax/x", "/srv/a/env", "/srv/a/key", "/srv/pem/a.txt"]
    return out


@pytest.mark.parametrize("path", _floor_corpus())
def test_the_floor_holds_for_listed_files_too(path):
    """`_is_secret` judges where a path ends up; the hook's lists are also
    matched on every spelling (`_floor`). Wherever _is_secret flags a path,
    so do the lists, on the path as written and resolved."""
    m = _matcher()
    if hook._is_secret(path):
        assert m.match(path) is not None, path
        assert m.match(str(Path(path).resolve())) is not None, path


def test_a_path_judged_by_name_asks_is_secret_itself(monkeypatch):
    """judge_path calls the hook's own function: what it comes to flag
    tomorrow is excluded tomorrow, with no change here."""
    monkeypatch.setattr(hook, "_is_secret", lambda p: p.endswith("/tomorrow.txt"))
    v = ex.judge_path("/srv/tomorrow.txt")
    assert refused(v)
    assert (v.rule, v.pattern) == (ex.FLOOR, "permission_hook._is_secret")


# --- G1's table, on top of the floor -----------------------------------------

#: One path per pattern of G1's table, with the rule and pattern it must
#: name. Several are not on the floor at all (gshadow, .jks, .azure,
#: browsers, .lesshst, ~/.var/app): those are what fail if the table is
#: skipped.
TABLE = [
    ("~/.ssh/config", "ssh-gpg", "**/.ssh/"),
    ("/srv/u/.gnupg/pubring.kbx", "ssh-gpg", "**/.gnupg/"),
    ("~/backup/id_rsa.old", "ssh-gpg", "id_rsa*"),
    ("~/k/id_ed25519.pub", "ssh-gpg", "id_ed25519*"),
    ("~/proj/.envrc", "env-files", ".envrc"),
    ("~/proj/.env.local", "env-files", ".env*"),
    ("~/proj/x.keystore", "key-files", "*.keystore"),
    ("~/proj/release.jks", "key-files", "*.jks"),
    ("~/proj/cert.p12", "key-files", "*.p12"),
    ("~/.azure/accessTokens.json", "credentials", "**/.azure/"),
    ("~/.config/gcloud/application_default_credentials.json", "credentials",
     "**/.config/gcloud/"),
    ("~/.docker/config.json", "credentials", "**/.docker/config.json"),
    ("~/.codex/auth.json", "agent-sign-ins", "**/.codex/auth.json"),
    ("~/.config/github-copilot/apps.json", "agent-sign-ins", "**/.config/github-copilot/"),
    ("~/.gemini/oauth_creds.json", "agent-sign-ins", "**/.gemini/"),
    ("~/.mozilla/firefox/x.default/logins.json", "browser-profiles", "**/.mozilla/"),
    ("~/.config/google-chrome/Default/Cookies", "browser-profiles",
     "**/.config/google-chrome/"),
    ("~/.config/BraveSoftware/Brave-Browser/Default/Login Data", "browser-profiles",
     "**/.config/BraveSoftware/"),
    ("~/.librewolf/x/key4.db", "browser-profiles", "**/.librewolf/"),
    ("~/.var/app/org.mozilla.firefox/data", "browser-profiles", "~/.var/app/*/"),
    ("/etc/gshadow-", "system-secrets", "/etc/gshadow*"),
    ("/etc/shadow.bak", "system-secrets", "/etc/shadow*"),
    ("/srv/chroot/etc/shadow", "system-secrets", "**/shadow"),
    ("~/.lesshst", "system-secrets", ".lesshst"),
]


@pytest.mark.parametrize("path,rule,pattern", TABLE)
def test_each_built_in_pattern_names_its_rule(path, rule, pattern, home):
    v = ex.judge_path(path, cwd=str(home))
    assert refused(v), path
    assert (v.rule, v.pattern) == (rule, pattern)
    assert rule in v.reason and pattern in v.reason


@pytest.mark.parametrize("path,rule,pattern", TABLE)
def test_an_ignore_file_does_not_switch_the_built_in_list_off(path, rule, pattern,
                                                              home, tmp_path):
    """The acceptance's mutation: a matcher that read the ignore file
    *instead of* the built-in list, when there is one."""
    ignore = tmp_path / "private-paths"
    ignore.write_text("~/Documents/private/\n")
    v = ex.judge_path(path, ignore_file=ignore, cwd=str(home))
    assert refused(v), path
    assert (v.rule, v.pattern) == (rule, pattern)


def test_agent_voices_own_folders_are_excluded_wherever_xdg_puts_them(home, monkeypatch,
                                                                      tmp_path):
    moved = tmp_path / "elsewhere"
    monkeypatch.setenv("XDG_DATA_HOME", str(moved))
    import paths
    for p in (home / ".config/agentvoice/manifests/web/manifest.json",
              home / ".local/share/agentvoice/tool-key",
              moved / "agentvoice/agents/sora/notes/x.md",
              paths.DATA_DIR / "chats/a.json", paths.CONFIG_DIR / "endpoint-keys.json",
              paths.RUNTIME_DIR / "typed/x"):
        v = ex.judge_path(str(p))
        assert refused(v), p
        assert v.rule in (ex.AGENT_VOICE, "key-files", ex.FLOOR)
    v = ex.judge_path(str(moved / "agentvoice/agents/sora/notes/x.md"))
    assert v.rule == ex.AGENT_VOICE


def test_a_bracket_in_a_home_folder_is_a_bracket(tmp_path, monkeypatch):
    """Agent Voice's folders become patterns; a [ in their path must not
    turn into a character class that matches nothing."""
    h = tmp_path / "ho[me]"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    v = ex.judge_path(str(h / ".local/share/agentvoice/tool-key"))
    assert refused(v)
    assert v.rule in (ex.AGENT_VOICE,)


@pytest.mark.parametrize("path", [
    "/usr/share/doc/bash/README", "/tmp/notes.txt", "~/src/other-project/main.go",
    "/etc/hostname", "~/Documents/INDEX.md", "~/Pictures/agent-visuals/a.png",
])
def test_an_ordinary_path_is_allowed(path, home):
    v = ex.judge_path(path, cwd=str(home))
    assert v == ex.ALLOWED, v


def test_case_does_not_hide_a_secret(home):
    for p in ("~/.SSH/id_rsa", "~/proj/.ENV", "~/certs/SERVER.PEM", "~/x/Credentials.JSON",
              "~/x/ID_RSA.old", "~/x/release.JKS", "/ETC/GShadow-"):
        assert refused(ex.judge_path(p, cwd=str(home))), p


def test_case_does_not_hide_a_name_the_ignore_file_spells_in_capitals(home, tmp_path):
    ignore = tmp_path / "private-paths"
    ignore.write_text("Report-*.PDF\nTaxes/\n")
    for p in ("~/x/report-1.pdf", "~/x/REPORT-2.Pdf", "~/taxes/a.txt"):
        assert refused(ex.judge_path(p, ignore_file=ignore, cwd=str(home))), p


def test_dots_and_dot_dots_are_judged_both_ways(home):
    assert refused(ex.judge_path("~/Documents/../.ssh/x", cwd=str(home)))
    assert refused(ex.judge_path("../../.aws/config", cwd=str(home / "a" / "b")))


@pytest.mark.parametrize("bad", [None, "", 7, ["~/.ssh"], {"p": 1}, "/tmp/a\0b"])
def test_a_path_that_is_not_plain_is_refused(bad):
    assert refused(ex.judge_path(bad))


# --- links -------------------------------------------------------------------

def test_a_link_inside_an_allowed_folder_to_an_excluded_file_is_refused(home):
    """Resolved form: ~/Documents/k -> ~/.ssh, then a read of k/config."""
    (home / ".ssh").mkdir()
    (home / ".ssh" / "config").write_text("Host x\n")
    (home / "Documents").mkdir()
    (home / "Documents" / "k").symlink_to(home / ".ssh")
    (home / "Documents" / "notes.txt").symlink_to(home / ".ssh" / "config")
    v = ex.judge_path("~/Documents/k/config", cwd=str(home))
    assert refused(v) and v.rule == "ssh-gpg"
    assert refused(ex.judge_path("~/Documents/notes.txt", cwd=str(home)))
    assert refused(ex.judge("Read", {"file_path": str(home / "Documents/notes.txt")}))


def test_a_dangling_link_to_an_excluded_place_is_refused(home):
    """A path that does not exist yet still has to be judged (CLAUDE.md)."""
    (home / "Documents").mkdir()
    (home / "Documents" / "new.txt").symlink_to(home / ".ssh" / "not-yet")
    assert refused(ex.judge_path("~/Documents/new.txt", cwd=str(home)))
    assert refused(ex.judge("Write", {"file_path": str(home / "Documents/new.txt"),
                                      "content": "x"}))


def test_an_excluded_folder_that_is_itself_a_link_is_refused_as_written(home, tmp_path):
    """Written form: ~/.ssh -> /mnt/keys/ssh, then a read of ~/.ssh/config,
    which resolves somewhere no pattern names."""
    keys = tmp_path / "mnt" / "keys" / "ssh"
    keys.mkdir(parents=True)
    (keys / "config").write_text("Host x\n")
    (home / ".ssh").symlink_to(keys)
    v = ex.judge_path("~/.ssh/config", cwd=str(home))
    assert refused(v) and v.pattern == "**/.ssh/"
    # And the place it leads is refused by its own path (fix round 1).
    assert refused(ex.judge_path(str(keys / "config")))


def test_an_excluded_name_that_is_a_link_to_an_ordinary_file_is_refused(home):
    """Written form only: .env -> settings.txt. The end is ordinary."""
    proj = home / "proj"
    proj.mkdir()
    (proj / "settings.txt").write_text("x\n")
    (proj / ".env").symlink_to(proj / "settings.txt")
    assert ex.judge_path(str(proj / "settings.txt")) == ex.ALLOWED
    v = ex.judge_path(str(proj / ".env"))
    assert refused(v) and v.rule == "env-files"


def test_a_link_loop_is_refused(tmp_path):
    (tmp_path / "a").symlink_to(tmp_path / "b")
    (tmp_path / "b").symlink_to(tmp_path / "a")
    v = ex.judge_path(str(tmp_path / "a" / "x"))
    assert refused(v) and "loop" in v.reason


# --- the ignore file ---------------------------------------------------------

def test_the_ignore_file_adds_and_names_its_line(home, tmp_path):
    ignore = tmp_path / "private-paths"
    ignore.write_text("# mine\n~/Documents/private/\n*.kdbx\nsecret-*.txt\n")
    v = ex.judge_path("~/Documents/private/diary.md", ignore_file=ignore, cwd=str(home))
    assert refused(v)
    assert (v.rule, v.pattern) == (ex.IGNORE_FILE, "~/Documents/private/")
    assert "~/Documents/private/" in v.reason
    v = ex.judge_path("~/a/b/secret-plans.txt", ignore_file=ignore, cwd=str(home))
    assert (v.rule, v.pattern) == (ex.IGNORE_FILE, "secret-*.txt")
    assert ex.judge_path("~/Documents/public.md", ignore_file=ignore,
                         cwd=str(home)) == ex.ALLOWED


def test_a_bang_line_cannot_remove_a_built_in_entry(home, tmp_path):
    """G1: a `!` line is refused, and so is every call until it is gone:
    the ignore file can only add."""
    ignore = tmp_path / "private-paths"
    ignore.write_text("!.env\n!**/.ssh/\n")
    for p in ("~/proj/.env", "~/.ssh/config", "~/Documents/ordinary.md"):
        v = ex.judge_path(p, ignore_file=ignore, cwd=str(home))
        assert refused(v), p
        assert v.rule == ex.IGNORE_FILE
        assert "!" in v.reason
    # Escaped, it is a name that starts with !, and adds that name.
    ignore.write_text("\\!important\n")
    assert ex.judge_path("~/proj/.env", ignore_file=ignore, cwd=str(home)).rule == "env-files"
    assert refused(ex.judge_path("~/x/!important", ignore_file=ignore, cwd=str(home)))
    assert ex.judge_path("~/x/ordinary", ignore_file=ignore, cwd=str(home)) == ex.ALLOWED


def test_the_ignore_file_is_read_at_every_call(home, tmp_path):
    ignore = tmp_path / "private-paths"
    ignore.write_text("")
    assert ex.judge_path("~/Documents/taxes/2026.pdf", ignore_file=ignore,
                         cwd=str(home)) == ex.ALLOWED
    ignore.write_text("taxes/\n")
    assert refused(ex.judge_path("~/Documents/taxes/2026.pdf", ignore_file=ignore,
                                 cwd=str(home)))


def _fifo(p: Path) -> Path:
    os.mkfifo(p)
    return p


@pytest.mark.parametrize("make", [
    lambda d: d / "missing",
    lambda d: (d / "adir").mkdir() or d / "adir",
    lambda d: ((d / "real").write_text("x\n"), (d / "link").symlink_to(d / "real"))
    and d / "link",
    lambda d: _fifo(d / "fifo"),
    lambda d: (d / "big").write_text("a\n" * (ex.IGNORE_FILE_MAX // 2 + 1)) and d / "big",
    lambda d: (d / "latin").write_bytes(b"caf\xe9\n") and d / "latin",
    lambda d: (d / "bracket").write_text("secret[ab\n") and d / "bracket",
    lambda d: (d / "user").write_text("~bob/x\n") and d / "user",
    lambda d: (d / "dots").write_text("~/a/../.ssh\n") and d / "dots",
    lambda d: (d / "nul").write_text("a\0b\n") and d / "nul",
], ids=["missing", "folder", "link", "fifo", "too-large", "not-utf8", "unclosed-bracket",
        "other-home", "dot-dot", "nul"])
def test_an_ignore_file_that_cannot_be_used_refuses_every_read(make, tmp_path, home):
    bad = make(tmp_path)
    v = ex.judge_path("~/Documents/ordinary.md", ignore_file=bad, cwd=str(home))
    assert refused(v) and v.rule == ex.IGNORE_FILE, v
    assert refused(ex.judge("Read", {"file_path": str(home / "x.md")}, ignore_file=bad))


def test_an_empty_ignore_file_name_is_not_none(home):
    """None is "the manifest names none"; "" is a caller's bug, refused."""
    assert refused(ex.judge_path("~/x.md", ignore_file="", cwd=str(home)))


def test_gitignore_patterns_mean_what_they_say(home, tmp_path):
    ignore = tmp_path / "private-paths"
    ignore.write_text("\n".join([
        "/srv/data/",            # anchored at the root
        "work/clients",          # a / in the middle: any depth here
        "**/drafts/**/final.md",
        "report-[0-9].pdf",
        "note-[!a].txt",
        "  padded.txt  ",
    ]) + "\n")

    def judged(p):
        return ex.judge_path(p, ignore_file=ignore, cwd=str(home))

    assert refused(judged("/srv/data/x.csv"))
    assert judged("/opt/srv/data/x.csv") == ex.ALLOWED
    assert refused(judged("~/a/work/clients/acme.md"))
    assert refused(judged("~/drafts/final.md"))
    assert refused(judged("~/drafts/a/b/final.md"))
    assert refused(judged("~/x/report-7.pdf"))
    assert judged("~/x/report-x.pdf") == ex.ALLOWED
    assert refused(judged("~/x/note-b.txt"))
    assert judged("~/x/note-a.txt") == ex.ALLOWED
    assert refused(judged("~/x/padded.txt"))


# --- the tools ---------------------------------------------------------------

def test_the_tools_it_can_judge_are_g1s_list():
    assert ex.JUDGED_TOOLS == {
        "Read", "NotebookRead", "Grep", "Glob", "Write", "Edit", "MultiEdit",
        "NotebookEdit", "WebFetch", "WebSearch", "Skill",
        "mcp__agentvoice-crew__notes_list", "mcp__agentvoice-crew__notes_read",
        "mcp__agentvoice-crew__notes_write", "mcp__agentvoice-crew__notes_append"} | ex.APP_TOOLS
    assert ex.EDIT_TOOLS == hook.PATH_SCOPED
    assert ex.CONTENT_SEARCH == hook.CONTENT_SEARCH
    assert all(t.startswith(hook.CREW_PREFIX) for t in ex.NOTES_TOOLS)


@pytest.mark.parametrize("tool", [
    "Bash", "Task", "Agent", "LS", "BashOutput", "mcp__mail__send",
    "mcp__claude-in-chrome__file_upload", "mcp__agentvoice-desktop__screenshot",
    "mcp__agentvoice-crew__ask", "mcp__agentvoice-crew__delegate", "read", "", None, 7,
])
def test_any_other_tool_is_refused(tool):
    v = ex.judge(tool, {"command": "cat ~/.ssh/id_rsa", "file_path": "/tmp/x"})
    assert refused(v) and v.rule == "tool"


def test_reads_and_edits(home):
    ok = str(home / "Documents" / "INDEX.md")
    assert ex.judge("Read", {"file_path": ok}) == ex.ALLOWED
    assert ex.judge("Edit", {"file_path": ok, "old_string": "a", "new_string": "b"}) \
        == ex.ALLOWED
    assert refused(ex.judge("Read", {"file_path": str(home / ".ssh/id_rsa")}))
    assert refused(ex.judge("Write", {"file_path": str(home / "p/.env"), "content": ""}))
    # No plain target, a second path field, a path elsewhere in the input.
    assert refused(ex.judge("Write", {"content": "x"}))
    assert refused(ex.judge("Write", {"file_path": 3, "content": "x"}))
    assert refused(ex.judge("NotebookEdit", {"notebook_path": ok,
                                             "file_path": str(home / "b.ipynb")}))
    assert refused(ex.judge("Read", {"file_path": ok, "path": str(home / ".aws")}))
    assert refused(ex.judge("NotebookRead", {"notebook_path": None}))
    assert refused(ex.judge("Read", "not a dict"))


def test_a_folder_read_is_refused(home):
    (home / "Documents").mkdir()
    v = ex.judge("Read", {"file_path": str(home / "Documents")})
    assert refused(v) and "Glob" in v.reason


def test_web_and_tools_with_no_path(home):
    assert ex.judge("WebSearch", {"query": "weather"}) == ex.ALLOWED
    assert ex.judge("WebFetch", {"url": "https://example.com", "prompt": "x"}) == ex.ALLOWED
    for url in ("file:///home/u/.ssh/id_rsa", "ftp://x", "", None, "/etc/shadow"):
        assert refused(ex.judge("WebFetch", {"url": url, "prompt": "x"})), url
    assert ex.judge("Skill", {"skill": "x"}) == ex.ALLOWED
    assert ex.judge("mcp__agentvoice-crew__notes_read", {"name": "a"}) == ex.ALLOWED


def test_a_failure_inside_is_a_refusal(monkeypatch, home):
    def boom():
        raise RuntimeError("x")
    monkeypatch.setattr(ex, "builtin_rules", boom)
    for v in (ex.judge_path(str(home / "a.md")),
              ex.judge("Read", {"file_path": str(home / "a.md")}),
              ex.judge("Grep", {"pattern": "x", "path": str(home)}),
              ex.judge("Glob", {"pattern": "*", "path": str(home)})):
        assert refused(v)


def test_a_floor_that_cannot_be_loaded_allows_nothing(monkeypatch, home):
    import sys
    monkeypatch.setitem(sys.modules, "permission_hook", None)
    assert refused(ex.judge_path(str(home / "a.md")))


# --- content search (Grep) ---------------------------------------------------

def _tree(root: Path, files: dict, ignore: str = "", git: bool = False) -> Path:
    for name, body in files.items():
        f = root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body)
    if ignore:
        (root / ".gitignore").write_text(ignore)
    if git:
        subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
    return root


@needs_rg
def test_a_search_over_a_folder_holding_an_excluded_file_is_refused_whole(tmp_path):
    root = _tree(tmp_path / "t", {"app.py": "x=1\n", "sub/credentials.json": "token\n"})
    v = ex.judge("Grep", {"pattern": "token", "path": str(root)})
    assert refused(v)
    assert (v.rule, v.pattern) == ("credentials", "credentials.json")
    assert "credentials.json" in v.reason and "smaller folder" not in v.reason
    # The refusal names the rule and the pattern, never the file it found.
    assert str(root / "sub") not in v.reason
    assert v.path.endswith("sub/credentials.json")


@needs_rg
@pytest.mark.parametrize("mode", ["count", "files_with_matches", "content"])
def test_counts_and_name_lists_are_refused_too(tmp_path, mode):
    """A count over an excluded file says something about what is inside."""
    root = _tree(tmp_path / "t", {"a.txt": "x\n", ".env": "TOKEN=1\n"})
    assert refused(ex.judge("Grep", {"pattern": "TOKEN", "path": str(root),
                                     "output_mode": mode}))


@needs_rg
def test_a_clean_folder_is_searched(tmp_path):
    root = _tree(tmp_path / "t", {"app.py": "x=1\n", "README.md": "hi\n"})
    assert ex.judge("Grep", {"pattern": "x", "path": str(root)}) == ex.ALLOWED
    assert ex.judge("Grep", {"pattern": "x"}, cwd=str(root)) == ex.ALLOWED


@needs_rg
def test_an_ignored_secret_still_refuses_a_search(tmp_path):
    """No recorded turn shows Claude Code's Grep keeps ignore rules, so an
    ignored .env is judged as if it could be read (fix round 1, item 10);
    with a glob or a type, too."""
    root = _tree(tmp_path / "t", {"app.py": "x=1\n", ".env": "TOKEN=1\n"},
                 ignore=".env\n", git=True)
    assert refused(ex.judge("Grep", {"pattern": "x", "path": str(root)}))
    assert refused(ex.judge("Grep", {"pattern": "x", "path": str(root), "type": "py"}))
    for glob in ("*", "*.py", "*.py *.txt", "{a,b}"):
        assert refused(ex.judge("Grep", {"pattern": "x", "path": str(root),
                                         "glob": glob})), glob


@needs_rg
def test_a_search_root_that_is_or_holds_a_link_to_an_excluded_place(home, tmp_path):
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id_rsa").write_text("KEY\n")
    docs = home / "Documents"
    docs.mkdir()
    (docs / "a.md").write_text("x\n")
    (docs / "keys").symlink_to(home / ".ssh")
    assert refused(ex.judge("Grep", {"pattern": "KEY", "path": str(docs / "keys")}))
    # Inside the tree: today's Grep does not follow it, but it is refused.
    assert refused(ex.judge("Grep", {"pattern": "KEY", "path": str(docs)}))
    (docs / "keys").unlink()
    (docs / "k.txt").symlink_to(home / ".ssh" / "id_rsa")
    assert refused(ex.judge("Grep", {"pattern": "KEY", "path": str(docs)}))
    (docs / "k.txt").unlink()
    assert ex.judge("Grep", {"pattern": "KEY", "path": str(docs)}) == ex.ALLOWED
    # A broken link: the following listing cannot finish, so it refuses;
    # what ripgrep said goes in the daemon's record, not the reason (fix
    # round 1, item 4; round 2, item 5).
    (docs / "gone").symlink_to(tmp_path / "nowhere")
    v = ex.judge("Grep", {"pattern": "KEY", "path": str(docs)})
    assert refused(v) and v.rule == "listing" and "gone" in v.record
    assert "gone" not in v.reason


@needs_rg
def test_a_search_with_an_excluded_file_from_the_ignore_file(home, tmp_path):
    root = _tree(home / "Documents", {"private/diary.md": "x\n", "a.md": "x\n"})
    ignore = tmp_path / "private-paths"
    ignore.write_text("~/Documents/private/\n")
    v = ex.judge("Grep", {"pattern": "x", "path": str(root)}, ignore_file=ignore)
    assert refused(v) and v.rule == ex.IGNORE_FILE
    assert ex.judge("Grep", {"pattern": "x", "path": str(root)}) == ex.ALLOWED


@needs_rg
def test_a_search_too_large_to_check_is_refused_not_asked(tmp_path, monkeypatch):
    root = _tree(tmp_path / "t", {f"f{i}.txt": "" for i in range(12)})
    monkeypatch.setattr(ex, "FILE_CAP", 10)
    v = ex.judge("Grep", {"pattern": "x", "path": str(root)})
    assert refused(v) and v.rule == "too-large" and "smaller folder" in v.reason
    monkeypatch.setattr(ex, "FILE_CAP", 1000)
    monkeypatch.setattr(ex, "BUDGET_S", 0.0)
    assert refused(ex.judge("Grep", {"pattern": "x", "path": str(root)}))
    assert refused(ex.judge("Glob", {"pattern": "*", "path": str(root)}))


@needs_rg
def test_a_listing_ripgrep_cannot_finish_is_refused(tmp_path):
    assert refused(ex.judge("Grep", {"pattern": "x", "path": str(tmp_path / "nope")}))
    locked = _tree(tmp_path / "t", {"a.txt": "x\n", "shut/b.txt": "y\n"})
    (locked / "shut").chmod(0)
    try:
        if os.access(locked / "shut", os.R_OK):
            pytest.skip("running as a user that reads anything (root)")
        v = ex.judge("Grep", {"pattern": "x", "path": str(locked)})
        assert refused(v) and v.rule == "listing"
    finally:
        (locked / "shut").chmod(0o700)


def test_no_ripgrep_refuses_every_search_and_listing(tmp_path, monkeypatch):
    """Runs everywhere: with ripgrep missing nothing is allowed through,
    the reverse of the asking guard, which walks the tree instead."""
    _tree(tmp_path / "t", {"app.py": "x=1\n"})
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    for tool, args in (("Grep", {"pattern": "x", "path": str(tmp_path / "t")}),
                       ("Grep", {"pattern": "x", "path": str(tmp_path / "t"), "glob": "*"}),
                       ("Glob", {"pattern": "**/*", "path": str(tmp_path / "t")})):
        v = ex.judge(tool, args)
        assert refused(v) and v.rule == "no-ripgrep", (tool, v)
        assert "ripgrep" in v.reason


def test_a_search_that_is_not_plain_is_refused(tmp_path):
    for args in ({"pattern": "x", "path": 3}, {"pattern": "x", "path": ""},
                 {"pattern": "x", "path": str(tmp_path), "glob": ["*"]}):
        assert refused(ex.judge("Grep", args)), args
    for args in ({"pattern": ""}, {"pattern": 3}, {"pattern": "*", "path": 3},
                 {"pattern": "../*"}, {"pattern": "a/../../.ssh/*"}, {"pattern": "~bob/*"},
                 {"pattern": "!x"}, {"pattern": "./!x"}):
        assert refused(ex.judge("Glob", args, cwd=str(tmp_path))), args


# --- listing (Glob) ----------------------------------------------------------

@needs_rg
def test_a_glob_that_would_list_an_excluded_file_is_refused(tmp_path):
    root = _tree(tmp_path / "t", {"a.py": "", "deep/b.py": "", "deep/.env": "T=1\n"})
    for pattern in ("**/*", "*", "deep/*", "**/.env*", "**/.ENV"):
        v = ex.judge("Glob", {"pattern": pattern, "path": str(root)})
        assert refused(v), pattern
        assert (v.rule, v.pattern) == ("env-files", ".env*")
    assert ex.judge("Glob", {"pattern": "**/*.py", "path": str(root)}) == ex.ALLOWED


@needs_rg
def test_a_glob_lists_hidden_and_ignored_files_so_they_are_judged(tmp_path):
    """Claude Code's Glob runs ripgrep with --hidden and --no-ignore (by
    default; this judges as if always), so an ignored, hidden key is listed."""
    root = _tree(tmp_path / "t", {"a.py": "", ".secrets/server.key": "k\n"},
                 ignore=".secrets/\n", git=True)
    for pattern in ("**/*", "**/*.KEY", "**/[!a]*"):
        v = ex.judge("Glob", {"pattern": pattern, "path": str(root)})
        assert refused(v) and v.pattern == "*.key", pattern
    # A whole-pattern negation is refused outright: ignoring case, it would
    # list fewer files than the tool.
    v = ex.judge("Glob", {"pattern": "!*.py", "path": str(root)})
    assert refused(v) and "negation" in v.reason


@needs_rg
def test_an_absolute_glob_lists_from_its_own_folder(tmp_path, home):
    root = _tree(tmp_path / "t", {"x/a.txt": "", "x/id_rsa": "k"})
    assert refused(ex.judge("Glob", {"pattern": f"{root}/x/*"}, cwd="/"))
    assert ex.judge("Glob", {"pattern": f"{root}/x/*.txt"}, cwd="/") == ex.ALLOWED
    assert refused(ex.judge("Glob", {"pattern": f"{root}/x/id_rsa"}, cwd="/"))
    assert refused(ex.judge("Glob", {"pattern": "~/.ssh/*"}, cwd="/"))
    assert ex.glob_roots(f"{root}/x/**/*.py", None, "/") == (f"{root}/x", ["**/*.py"])
    assert ex.glob_roots("./src/*.py", str(root), "/") == (str(root), ["./src/*.py",
                                                                       "src/*.py"])


@needs_rg
def test_a_glob_through_a_link(home):
    (home / ".aws").mkdir()
    (home / ".aws" / "config").write_text("x\n")
    (home / "Documents").mkdir()
    (home / "Documents" / "cloud").symlink_to(home / ".aws")
    assert refused(ex.judge("Glob", {"pattern": "*", "path": str(home / "Documents/cloud")}))
    assert refused(ex.judge("Glob", {"pattern": "**/*", "path": str(home / "Documents")}))


# --- fix round 1: the reviewers' cases ----------------------------------------

@pytest.mark.parametrize("path,rule", [
    ("/proc/self/environ", "process-environment"),
    ("/proc/thread-self/environ", "process-environment"),
    ("/proc/1/environ", "process-environment"),
    ("/proc/1/task/1/environ", "process-environment"),
    ("/proc/self/task/7/environ", "process-environment"),
    ("/proc/self/cmdline", "process-files"),
    ("/proc/self/fd/0", "process-files"),
    ("/proc", "process-files"),
    ("/dev/fd/3", "process-files"),
    ("/dev/stdin", "process-files"),
    ("/dev/stderr", "process-files"),
])
def test_a_process_environment_and_proc_are_refused_by_their_own_rules(path, rule):
    """Amendment 6, and the wider rule: in the hook, /proc/self is the hook."""
    v = ex.judge("Read", {"file_path": path})
    assert refused(v) and v.rule == rule, v


def test_another_process_environment_is_refused(home):
    child = subprocess.Popen(["sleep", "30"], env={"AGENTVOICE_ENDPOINT_KEY": "fixture"})
    try:
        v = ex.judge("Read", {"file_path": f"/proc/{child.pid}/environ"})
        assert refused(v) and v.rule == "process-environment"
        assert refused(ex.judge("Grep", {"pattern": "KEY", "path": f"/proc/{child.pid}"}))
    finally:
        child.kill()
        child.wait()


@needs_rg
def test_a_link_in_a_searched_folder_into_proc_refuses(home):
    d = home / "Documents"
    d.mkdir()
    (d / "a.md").write_text("x\n")
    (d / "me").symlink_to("/proc/self")
    assert refused(ex.judge("Grep", {"pattern": "x", "path": str(d)}))


def test_a_hard_link_to_a_key_is_refused(home):
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id_ed25519").write_text("FIXTURE KEY\n")
    (home / "Documents").mkdir()
    os.link(home / ".ssh" / "id_ed25519", home / "Documents" / "notes.txt")
    v = ex.judge("Read", {"file_path": str(home / "Documents/notes.txt")})
    assert refused(v) and v.rule == ex.HARD_LINK and "hard link" in v.reason
    assert refused(ex.judge("Write", {"file_path": str(home / "Documents/notes.txt"),
                                      "content": "x"}))


@needs_rg
def test_a_listing_holding_a_hard_link_is_refused(home):
    (home / "vault").mkdir()
    (home / "vault" / "k").write_text("FIXTURE\n")
    d = home / "Documents"
    d.mkdir()
    (d / "a.md").write_text("x\n")
    assert ex.judge("Grep", {"pattern": "x", "path": str(d)}) == ex.ALLOWED
    os.link(home / "vault" / "k", d / "plain.txt")
    for tool, args in (("Grep", {"pattern": "x", "path": str(d)}),
                       ("Glob", {"pattern": "*.txt", "path": str(d)})):
        v = ex.judge(tool, args)
        assert refused(v) and v.rule == ex.HARD_LINK, tool
        assert "plain.txt" not in v.reason


def test_every_hop_of_a_link_chain_is_judged(home, tmp_path):
    """notes.txt -> private.dat -> ordinary.txt: judged at its ends only,
    the middle name the ignore file excludes was never seen."""
    d = home / "Documents"
    d.mkdir()
    (d / "ordinary.txt").write_text("x\n")
    (d / "private.dat").symlink_to("ordinary.txt")
    (d / "notes.txt").symlink_to("private.dat")
    ignore = tmp_path / "private-paths"
    ignore.write_text("private.dat\n")
    assert ex.judge_path(str(d / "ordinary.txt"), ignore_file=ignore) == ex.ALLOWED
    v = ex.judge_path(str(d / "notes.txt"), ignore_file=ignore)
    assert refused(v) and (v.rule, v.pattern) == (ex.IGNORE_FILE, "private.dat")
    # The same through a chain of folders: a -> b -> .aws -> elsewhere.
    real = tmp_path / "elsewhere"
    real.mkdir()
    (real / "config").write_text("x\n")
    (home / ".aws").symlink_to(real)
    (d / "b").symlink_to(home / ".aws")
    (d / "a").symlink_to("b")
    v = ex.judge("Read", {"file_path": str(d / "a/config")})
    assert refused(v) and v.pattern == "**/.aws/"


@pytest.mark.parametrize("folder,leaf,pattern", [
    (".password-store", "bank.gpg", "**/.password-store/"),
    (".ssh", "config", "**/.ssh/"),
    (".gnupg", "pubring.kbx", "**/.gnupg/"),
    (".aws", "config", "**/.aws/"),
    (".mozilla", "profiles.ini", "**/.mozilla/"),
    (".config/gh", "hosts.yml", "**/.config/gh/"),
])
def test_the_target_of_a_linked_built_in_folder_is_excluded(home, folder, leaf, pattern):
    """~/.password-store -> ~/sync/pass, then Read ~/sync/pass/bank.gpg."""
    target = home / "sync" / folder.replace("/", "-")
    target.mkdir(parents=True)
    (target / leaf).write_text("FIXTURE\n")
    (home / folder).parent.mkdir(parents=True, exist_ok=True)
    (home / folder).symlink_to(target)
    v = ex.judge("Read", {"file_path": str(target / leaf)})
    assert refused(v) and v.pattern == pattern, v
    assert refused(ex.judge("Read", {"file_path": str(home / folder / leaf)}))


@needs_rg
def test_a_search_over_the_target_of_a_linked_built_in_folder(home):
    sync = home / "sync"
    (sync / "pass").mkdir(parents=True)
    (sync / "pass" / "bank.gpg").write_text("FIXTURE\n")
    (home / ".password-store").symlink_to(sync / "pass")
    assert refused(ex.judge("Grep", {"pattern": "FIXTURE", "path": str(sync)}))
    assert refused(ex.judge("Glob", {"pattern": "**/*", "path": str(sync)}))


def test_an_ignore_file_folder_that_is_a_link_is_followed(home, tmp_path):
    (home / "vault").mkdir()
    (home / "vault" / "diary.md").write_text("x\n")
    (home / "Documents").mkdir()
    (home / "Documents" / "private").symlink_to(home / "vault")
    ignore = tmp_path / "private-paths"
    ignore.write_text("~/Documents/private/\n")
    v = ex.judge_path(str(home / "vault/diary.md"), ignore_file=ignore)
    assert refused(v) and v.rule == ex.IGNORE_FILE


@pytest.mark.parametrize("path,rule", [
    ("config/gh/hosts.yml", "credentials"),
    ("config/gcloud/credentials.db", "credentials"),
    ("config/chromium/Default/Login Data", "browser-profiles"),
    ("config/github-copilot/apps.json", "agent-sign-ins"),
    ("data/keyrings/login.keyring", "credentials"),
])
def test_table_folders_under_moved_xdg_homes(home, monkeypatch, path, rule):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / "data"))
    v = ex.judge("Read", {"file_path": str(home / path)})
    assert refused(v) and v.rule == rule, v


def test_agent_sign_ins_wherever_the_environment_puts_them(home, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / "accounts/work"))
    monkeypatch.setenv("CODEX_HOME", str(home / "accounts/codex"))
    monkeypatch.setenv("OMARCHY_AGENT_GROK_HOME", str(home / "accounts/grok"))
    for p in ("accounts/work/.credentials.json", "accounts/codex/auth.json",
              "accounts/grok/auth.json"):
        v = ex.judge("Read", {"file_path": str(home / p)})
        assert refused(v) and v.rule == ex.SIGN_INS, p
    assert ex.judge("Read", {"file_path": str(home / "accounts/work/notes.md")}) == ex.ALLOWED


def test_the_omarchy_account_registry_and_its_homes(home, monkeypatch, tmp_path):
    state = home / ".local/state/omarchy/agents/accounts"
    state.mkdir(parents=True)
    elsewhere = tmp_path / "other-account"
    (state / "claude.json").write_text(json.dumps(
        {"accounts": [{"id": "work", "home": str(elsewhere)}]}))
    assert refused(ex.judge("Read", {"file_path": str(state / "claude/.primary/x")}))
    v = ex.judge("Read", {"file_path": str(elsewhere / ".credentials.json")})
    assert refused(v) and v.rule == ex.SIGN_INS


@needs_rg
def test_a_link_to_an_ancestor_refuses_the_search(home):
    """~/Documents/up -> ~: a loop for the following listing, which used to
    be tolerated, so nothing behind it was judged."""
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id_ed25519").write_text("FIXTURE KEY\n")
    d = home / "Documents"
    d.mkdir()
    (d / "a.md").write_text("x\n")
    (d / "up").symlink_to(home)
    v = ex.judge("Grep", {"pattern": "KEY", "path": str(d)})
    assert refused(v)
    (home / ".ssh" / "id_ed25519").unlink()
    v = ex.judge("Grep", {"pattern": "KEY", "path": str(d)})
    assert refused(v) and v.rule == "listing" and "loop" in v.record.lower()


def test_one_path_is_judged_in_bounded_time(home, tmp_path):
    """`**` used to be matched by trying every split: exponential."""
    import threading
    ignore = tmp_path / "private-paths"
    ignore.write_text("**/w/**/w/**/w/**/final.md\n")
    p = str(home) + "/" + "w/" * 120 + "../" * 120 + ".aws/config"
    out = []
    t = threading.Thread(target=lambda: out.append(
        ex.judge("Read", {"file_path": p}, ignore_file=ignore, cwd=str(home))), daemon=True)
    t.start()
    t.join(timeout=5)
    assert out and refused(out[0]), "judge() still running after 5 s"
    # Refused for what it is, not for running out of time.
    assert out[0].rule == "credentials", out[0]
    v = ex.judge_path(str(home) + "/" + "w/" * 60 + "final.md", ignore_file=ignore)
    assert refused(v) and v.rule == ex.IGNORE_FILE, v


def test_a_deadline_refuses(home, monkeypatch):
    monkeypatch.setattr(ex, "PATH_BUDGET_S", -1.0)
    v = ex.judge("Read", {"file_path": str(home / "a.md")})
    assert refused(v) and v.rule == "too-slow"


def test_case_folding_holds_for_sharp_s(home, tmp_path):
    ignore = tmp_path / "private-paths"
    ignore.write_text("Straße-*.pdf\n*Größe*\n")
    for p in ("Documents/Straße-1.pdf", "Documents/STRASSE-2.pdf", "x/Größe-Gehalt.txt"):
        assert refused(ex.judge("Read", {"file_path": str(home / p)}, ignore_file=ignore)), p


@needs_rg
def test_case_folding_holds_for_sharp_s_in_a_search(home, tmp_path):
    d = home / "Documents"
    d.mkdir()
    (d / "Größe-Gehalt.txt").write_text("salary\n")
    ignore = tmp_path / "private-paths"
    ignore.write_text("*Größe*\n")
    assert refused(ex.judge("Grep", {"pattern": "salary", "path": str(d)},
                            ignore_file=ignore, cwd=str(home)))


def test_posix_classes_and_comment_rules_in_the_ignore_file(home, tmp_path):
    ignore = tmp_path / "private-paths"
    ignore.write_text("report-[[:digit:]].pdf\n #draft\n  !odd\nkeep\\ \n")
    judged = lambda p: ex.judge_path(p, ignore_file=ignore, cwd=str(home))  # noqa: E731
    assert refused(judged("~/x/report-7.pdf"))
    assert judged("~/x/report-x.pdf") == ex.ALLOWED
    assert refused(judged("~/x/ #draft")) and refused(judged("~/x/#draft"))
    assert refused(judged("~/x/!odd"))
    assert refused(judged("~/x/keep "))
    ignore.write_text("x[[:nonsense:]]\n")
    assert refused(judged("~/x/ordinary")) and judged("~/x/ordinary").rule == ex.IGNORE_FILE


def test_an_ignore_file_is_read_to_its_end(home, tmp_path, monkeypatch):
    """A short read used to be taken as the whole file."""
    ignore = tmp_path / "private-paths"
    ignore.write_text("# padding\n" * 50 + "secret-plans.txt\n")
    real = os.read
    monkeypatch.setattr(ex.os, "read", lambda fd, n: real(fd, min(n, 7)))
    assert refused(ex.judge_path("~/x/secret-plans.txt", ignore_file=ignore, cwd=str(home)))


@pytest.mark.parametrize("tool,args", [
    ("mcp__agentvoice-crew__notes_read", {"name": "a"}),
    ("Skill", {"skill": "x"}),
    ("WebSearch", {"query": "q"}),
    ("WebFetch", {"url": "https://example.com", "prompt": "x"}),
])
def test_an_unusable_ignore_file_refuses_tools_with_no_path(tool, args, tmp_path):
    v = ex.judge(tool, args, ignore_file=tmp_path / "missing")
    assert refused(v) and v.rule == ex.IGNORE_FILE
    assert ex.judge(tool, args) == ex.ALLOWED


@needs_rg
def test_listings_ask_is_secret_itself(monkeypatch, tmp_path):
    """Drift: what `_is_secret` comes to flag is refused in a listing too,
    not only in a named read (fix round 1, item 7a)."""
    root = _tree(tmp_path / "t", {"a.txt": "x\n", "tomorrow.txt": "x\n"})
    monkeypatch.setattr(hook, "_is_secret", lambda p: str(p).endswith("/tomorrow.txt"))
    assert refused(ex.judge("Read", {"file_path": str(root / "tomorrow.txt")}))
    for tool, args in (("Glob", {"pattern": "*", "path": str(root)}),
                       ("Grep", {"pattern": "x", "path": str(root)})):
        v = ex.judge(tool, args)
        assert refused(v) and v.pattern == "permission_hook._is_secret", tool


# --- the recorded Glob turn ---------------------------------------------------

def _recorded_glob_turn() -> dict:
    return json.loads((FIXTURES / "glob-turn.json").read_text())


def _glob_events(turn: dict) -> tuple[dict, str]:
    """The Glob call and what it returned, parsed out of the recorded
    stream-json events, so a change in that format fails here."""
    uses = [c for e in turn["events"] if e.get("type") == "assistant"
            for c in e["message"]["content"] if c.get("type") == "tool_use"]
    assert [u["name"] for u in uses] == ["Glob"], uses
    results = [c for e in turn["events"] if e.get("type") == "user"
               for c in e["message"]["content"]
               if c.get("type") == "tool_result" and c.get("tool_use_id") == uses[0]["id"]]
    assert len(results) == 1, results
    content = results[0]["content"]
    if isinstance(content, list):
        content = "\n".join(c.get("text", "") for c in content)
    return uses[0]["input"], content


def test_the_recorded_glob_turn_is_what_the_module_says_glob_does():
    """What one real turn showed (fixtures/exclusions/glob-turn.json): Glob
    lists hidden files and gitignored ones, and lists no link and nothing
    through one. The module's docstring says so; this keeps it honest."""
    turn = _recorded_glob_turn()
    args, content = _glob_events(turn)
    assert args["pattern"] == turn["pattern"]
    # Paths relative to the working folder, one a line.
    listed = {line.strip() for line in content.splitlines() if line.strip()}
    assert listed == set(turn["listed"])
    assert turn["events"][0]["claude_code_version"] == turn["cli_version"]
    for hidden_or_ignored in (".hidden.txt", ".hdir/inner.txt", "ignored.txt",
                              "ignored-dir/x.txt", ".both.txt"):
        assert hidden_or_ignored in listed
    assert not {"link.txt", "linkdir/deep.txt"} & listed


@needs_rg
def test_the_recorded_glob_turn_listed_nothing_this_does_not_judge(tmp_path):
    """Replayed: the same tree rebuilt, and everything the real tool listed
    is in what this matcher lists for the same pattern, so nothing the tool
    returns goes unjudged."""
    turn = _recorded_glob_turn()
    args, _ = _glob_events(turn)
    root = _tree(tmp_path / "t", {name: "x\n" for name in turn["tree"]},
                 ignore=turn["gitignore"], git=True)
    for link, target in turn["links"].items():
        (root / link).symlink_to(target)
    where, variants = ex.glob_roots(args["pattern"], args.get("path"), str(root))
    listed = ex._listing(where, ex.glob_flags(variants), time.monotonic() + 10)
    assert isinstance(listed, list), listed
    ours = {os.path.relpath(f, root) for f in listed}
    assert set(turn["listed"]) <= ours, set(turn["listed"]) - ours


# --- fix round 2 ----------------------------------------------------------------

def _registry_dir(home: Path) -> Path:
    state = home / ".local/state/omarchy/agents/accounts"
    state.mkdir(parents=True, exist_ok=True)
    return state


def _fifo(p: Path) -> Path:
    os.mkfifo(p)
    return p


#: A registry that is there but cannot be read whole and understood: each
#: could name a home that would then go unprotected.
BAD_REGISTRIES = {
    "not-json": lambda d: (d / "claude.json").write_text("{\"accounts\": [") and None,
    "truncated-past-the-cap": lambda d: (d / "codex.json").write_text(
        json.dumps({"accounts": [{"id": "a", "home": "/x" * (ex.REGISTRY_MAX // 2)}]})) and None,
    "not-an-object": lambda d: (d / "grok.json").write_text("[]") and None,
    "accounts-not-a-list": lambda d: (d / "claude.json").write_text(
        json.dumps({"accounts": {"home": "/x"}})) and None,
    "account-not-an-object": lambda d: (d / "claude.json").write_text(
        json.dumps({"accounts": ["/x"]})) and None,
    "home-not-text": lambda d: (d / "claude.json").write_text(
        json.dumps({"accounts": [{"id": "a", "home": ["/x"]}]})) and None,
    "home-relative": lambda d: (d / "claude.json").write_text(
        json.dumps({"accounts": [{"id": "a", "home": "accounts/a"}]})) and None,
    "not-utf8": lambda d: (d / "claude.json").write_bytes(b'{"accounts": ["\xff"]}') and None,
    "a-link": lambda d: (d / "claude.json").symlink_to(d / "elsewhere.json") and None,
    "a-folder": lambda d: (d / "claude.json").mkdir() and None,
    "a-fifo": lambda d: _fifo(d / "codex.json") and None,
    # Fix round 3, item 2: a missing or null field is not an empty one.
    "no-accounts": lambda d: (d / "claude.json").write_text("{}") and None,
    "account-without-home": lambda d: (d / "claude.json").write_text(
        json.dumps({"accounts": [{}]})) and None,
    "home-null": lambda d: (d / "claude.json").write_text(
        json.dumps({"accounts": [{"home": None}]})) and None,
}


@pytest.mark.parametrize("make", list(BAD_REGISTRIES), ids=list(BAD_REGISTRIES))
def test_an_unusable_account_registry_refuses_every_call(home, make):
    import threading
    BAD_REGISTRIES[make](_registry_dir(home))
    calls = [("Read", {"file_path": str(home / "a.md")}), ("Skill", {"skill": "x"}),
             ("WebSearch", {"query": "q"})]
    out = []
    t = threading.Thread(target=lambda: out.extend(ex.judge(*c) for c in calls), daemon=True)
    t.start()
    t.join(timeout=5)
    assert len(out) == len(calls), "judge() still running after 5 s"
    for v in out:
        assert refused(v) and v.rule == ex.REGISTRY, v
        assert v.pattern.endswith(".json") and v.pattern in v.reason
    assert refused(ex.judge_path(str(home / "a.md")))


def test_an_absent_registry_adds_nothing_and_a_good_one_names_its_homes(home, tmp_path):
    assert ex.judge("Read", {"file_path": str(home / "a.md")}) == ex.ALLOWED
    d = _registry_dir(home)
    assert ex.judge("Read", {"file_path": str(home / "a.md")}) == ex.ALLOWED
    (d / "codex.json").write_text(json.dumps({"accounts": []}))
    assert ex.judge("Read", {"file_path": str(home / "a.md")}) == ex.ALLOWED
    # No primary entry: the dispatcher adds one, whose home is ~/.grok, a
    # folder the table does not name.
    (d / "grok.json").write_text(json.dumps(
        {"accounts": [{"id": "w", "home": str(tmp_path / "w")}]}))
    assert ex.judge("Read", {"file_path": str(home / "a.md")}) == ex.ALLOWED
    for p in (home / ".grok/auth.json", tmp_path / "w/auth.json"):
        v = ex.judge("Read", {"file_path": str(p)})
        assert refused(v) and v.rule == ex.SIGN_INS, p


def test_a_registry_past_the_old_64k_cap_is_still_read(home, tmp_path):
    """Real registries are small, but the cap is a megabyte (fix round 2,
    item 1), and a registry under it is read whole."""
    d = _registry_dir(home)
    accounts = [{"id": f"a{i}", "label": "x" * 100, "home": str(tmp_path / f"a{i}")}
                for i in range(600)]
    (d / "claude.json").write_text(json.dumps({"accounts": accounts}))
    assert (d / "claude.json").stat().st_size > 64 * 1024
    v = ex.judge("Read", {"file_path": str(tmp_path / "a599/.credentials.json")})
    assert refused(v) and v.rule == ex.SIGN_INS, v


def test_a_configured_home_is_protected_where_it_really_is(home, monkeypatch):
    """`XDG_CONFIG_HOME=~/cfg/..` with ~/cfg a link to ~/real/deep: the
    kernel takes it to ~/real, the lexical spelling to ~ (fix round 2,
    item 2)."""
    (home / "real/deep").mkdir(parents=True)
    (home / "cfg").symlink_to(home / "real/deep")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "cfg") + "/..")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / "cfg") + "/../claude-work")
    for p, rule in (("real/gh/hosts.yml", "credentials"),
                    ("real/agentvoice/endpoint.txt", ex.AGENT_VOICE),
                    ("real/claude-work/.credentials.json", ex.SIGN_INS)):
        v = ex.judge("Read", {"file_path": str(home / p)})
        assert refused(v) and v.rule == rule, (p, v)
    assert ex.judge("Read", {"file_path": str(home / "real/notes.md")}) == ex.ALLOWED


def test_a_configured_home_in_a_loop_refuses(home, monkeypatch):
    (home / "loop").symlink_to(home / "loop")
    monkeypatch.setenv("XDG_DATA_HOME", str(home / "loop"))
    v = ex.judge("Read", {"file_path": str(home / "a.md")})
    assert refused(v) and v.rule == ex.HOMES and "loop" in v.reason, v


def test_a_built_in_folder_that_cannot_be_followed_refuses(home):
    """~/.password-store -> itself: the rule used to be dropped silently."""
    (home / ".password-store").symlink_to(home / ".password-store")
    v = ex.judge("Read", {"file_path": str(home / "a.md")})
    assert refused(v) and v.rule == "credentials" and v.pattern == "**/.password-store/", v


@pytest.mark.parametrize("name", ["ß.txt", "ẞ.txt"])
def test_a_wildcard_matches_a_name_whose_fold_is_longer(home, tmp_path, name):
    """`?` is one character; `ß` case-folds to two (fix round 2, item 3)."""
    ignore = tmp_path / "private-paths"
    ignore.write_text("?.txt\n[ßx]-plan.md\n")
    v = ex.judge("Read", {"file_path": str(home / name)}, ignore_file=ignore)
    assert refused(v) and v.rule == ex.IGNORE_FILE and v.pattern == "?.txt", v
    v = ex.judge("Read", {"file_path": str(home / "ß-plan.md")}, ignore_file=ignore)
    assert refused(v) and v.pattern == "[ßx]-plan.md", v
    assert ex.judge("Read", {"file_path": str(home / "ab.txt")},
                    ignore_file=ignore) == ex.ALLOWED


def test_many_stars_against_a_long_name_are_quick(home, tmp_path):
    """A backtracking regex takes years here, holding the GIL, so this runs
    in a child process that is killed after 10 s (fix round 2, item 4b)."""
    import sys
    ignore = tmp_path / "private-paths"
    ignore.write_text("*a" * 30 + "*b\n")
    child = (
        "import sys, time\n"
        f"sys.path.insert(0, {str(Path(ex.__file__).parent)!r})\n"
        "import exclusions as ex\n"
        "start = time.monotonic()\n"
        f"a = ex.judge_path({str(home / ('a' * 255))!r}, ignore_file={str(ignore)!r})\n"
        f"b = ex.judge_path({str(home / ('a' * 254 + 'b'))!r}, ignore_file={str(ignore)!r})\n"
        "print(a.allowed, b.allowed, b.rule, time.monotonic() - start)\n")
    try:
        r = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True,
                           timeout=10)
    except subprocess.TimeoutExpired:
        pytest.fail("judge_path() still running after 10 s")
    allowed, excluded, rule, took = r.stdout.split()
    assert (allowed, excluded, rule) == ("True", "False", ex.IGNORE_FILE), r.stdout + r.stderr
    assert float(took) < 0.5, took


def test_a_slow_walk_is_cut_off_at_the_deadline(home, monkeypatch):
    """`_chain` reads the clock at every component (fix round 2, item 4a)."""
    monkeypatch.setattr(ex, "PATH_BUDGET_S", 0.3)
    real = os.lstat

    def slow(p, *a, **k):
        if "/slow-walk" in os.fspath(p):
            time.sleep(0.05)
        return real(p, *a, **k)
    monkeypatch.setattr(ex.os, "lstat", slow)
    start = time.monotonic()
    v = ex.judge("Read", {"file_path": str(home / "slow-walk") + "/d" * 40 + "/a.md"})
    took = time.monotonic() - start
    assert refused(v) and v.rule == "too-slow", v
    assert took < 1.0, took


def test_a_slow_last_stat_cannot_allow(home, monkeypatch):
    """The answer is checked against the clock before ALLOWED is returned
    (fix round 2, item 4a)."""
    monkeypatch.setattr(ex, "PATH_BUDGET_S", 0.3)
    (home / "a.md").write_text("x\n")
    real = os.stat

    def slow(p, *a, **k):
        if os.fspath(p).endswith("/a.md"):
            time.sleep(0.5)
        return real(p, *a, **k)
    monkeypatch.setattr(ex.os, "stat", slow)
    v = ex.judge("Read", {"file_path": str(home / "a.md")})
    assert refused(v) and v.rule == "too-slow", v


def test_ripgreps_complaint_stays_out_of_the_reason(home, tmp_path, monkeypatch):
    """ripgrep's stderr can name the excluded file it stumbled on (fix
    round 2, item 5): the daemon's record keeps it, the reason does not."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "rg"
    fake.write_text("#!/bin/sh\n"
                    "echo 'rg: ./SENTINEL-payroll.txt: Permission denied (os error 13)' >&2\n"
                    "exit 2\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ.get('PATH', '')}")
    (home / "docs").mkdir()
    for tool, args in (("Grep", {"pattern": "x", "path": str(home / "docs")}),
                       ("Glob", {"pattern": "*", "path": str(home / "docs")})):
        v = ex.judge(tool, args)
        assert refused(v) and v.rule == "listing", v
        assert "SENTINEL" not in v.reason and "SENTINEL" not in v.pattern
        assert "SENTINEL" not in repr(v)
        assert "SENTINEL" in v.record


def test_the_union_of_two_listings_is_capped(monkeypatch, tmp_path):
    """Each ripgrep run stops at FILE_CAP; together they may not pass it
    either (fix round 2, item 6)."""
    monkeypatch.setattr(ex, "FILE_CAP", 10)

    def listing(root, extra, deadline):
        kind = "f" if "--follow" in extra else "p"
        return [f"{root}/{kind}{i}" for i in range(8)]
    monkeypatch.setattr(ex, "_rg_files", listing)
    v = ex._listing(str(tmp_path), [], time.monotonic() + 10)
    assert refused(v) and v.rule == "too-large", v
    monkeypatch.setattr(ex, "FILE_CAP", 16)
    assert len(ex._listing(str(tmp_path), [], time.monotonic() + 10)) == 16


def test_the_posix_space_class_is_ascii(home, tmp_path):
    """As git's: space, tab, newline, vertical tab, form feed, return (fix
    round 2, item 7)."""
    ignore = tmp_path / "private-paths"
    ignore.write_text("a[[:space:]]b\n")
    for ch in " \t\n\v\f\r":
        assert refused(ex.judge_path(str(home / f"a{ch}b"), ignore_file=ignore)), repr(ch)
    for ch in "  　\x1c":
        assert ex.judge_path(str(home / f"a{ch}b"), ignore_file=ignore) == ex.ALLOWED, repr(ch)


# --- fix round 3 ----------------------------------------------------------------

def test_a_name_matches_the_pattern_as_written(home, tmp_path):
    """`[K]` with the Kelvin sign: the name `K` folds to `k` both ways, and
    `k`'s cases are k and K, so only the name as written against the
    pattern as written matches (fix round 3, item 1)."""
    kelvin = "\u212a"
    ignore = tmp_path / "private-paths"
    ignore.write_text(f"[{kelvin}]\n")
    v = ex.judge("Read", {"file_path": str(home / kelvin)}, ignore_file=ignore)
    assert refused(v) and v.rule == ex.IGNORE_FILE and v.pattern == f"[{kelvin}]", v
    seg = ex._Seg(f"[{kelvin}]")
    live = time.monotonic() + 10
    names = (kelvin.casefold(), ex._fold1(kelvin), kelvin)
    assert names[:2] == ("k", "k")
    assert not seg.globs[0].match(names[0], live)       # case-folded
    assert not seg.globs[1].match(names[1], live)       # folded per character
    assert seg.globs[2].match(names[2], live)           # as written
    assert seg.match(names, live)
    assert ex.judge("Read", {"file_path": str(home / "x")}, ignore_file=ignore) == ex.ALLOWED


def test_the_literal_search_reads_the_clock():
    """Thousands of `*`-separated literals are each found by str.find; the
    clock is read between them (fix round 3, item 3)."""
    glob = ex._Glob(ex._tokens("*" + "*".join(["ab"] * 3000) + "*"), str.casefold)
    name = "ab" * 3000
    assert glob.match(name, time.monotonic() + 10)
    with pytest.raises(ex._Late):
        glob.match(name, time.monotonic() - 1)
