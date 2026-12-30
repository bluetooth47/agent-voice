"""The shared "never touch" list as the Communal page adds to it: it saves
nothing the daemon would call unusable, since one bad entry stops every file
tool (runtime.Config.never_touch)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import apprules
import pytest
from qml_scan import ROOT
from test_notemoves_ui import function_source
from test_transfer_ui import calls_of

PAGE = ROOT / "pages" / "CommunalPage.qml"
NODE = shutil.which("node")
node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def problems(places):
    unseen = re.search(r"property var unseen: (/.*/)\n", PAGE.read_text()).group(1)
    body = (f"const page = {{unseen: {unseen}}};\n" + function_source(PAGE, "placeProblem")
            + "\nconst places = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
            + "\nconsole.log(JSON.stringify(places.map(placeProblem)))")
    out = subprocess.run([NODE, "-e", body], input=json.dumps(places), capture_output=True, text=True,
                         timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@node
def test_the_page_and_the_daemon_agree_on_what_a_place_is():
    """Mutation: a range out of `unseen`."""
    places = ["~", "~/a", "/a/b c", "~/.ssh", "~/...", "/", "a", "", "~a", "~/", "~/a/", "~//a", "~/./a", "~/a/..",
              "/..", "~/Documents/\u2764\ufe0f", "~/Documents/\u2764", "~/\u00e9", "/" + "x" * 511, "/" + "x" * 512]
    places += [f"~/a{chr(c)}b" for c in (*range(1, 0xD800), *range(0xE000, 0x11200), *range(0x13400, 0x13460),
                                         *range(0x1BC90, 0x1BCB0), *range(0x1D160, 0x1D190),
                                         *range(0xE0000, 0xE1010, 7)) if chr(c) != "/"]
    got = [why == "" for why in problems(places)]
    want = [apprules.plain_places([p]) for p in places]
    wrong = [ascii(p) for p, g, w in zip(places, got, want) if g != w]
    assert not wrong, wrong[:20]


def test_a_place_is_taken_off_only_from_its_confirm():
    assert calls_of(PAGE, "removeNever") == [("onConfirmed", "DangerButton")]


@node
def test_an_unreadable_report_says_why_without_offering_to_clear_the_list():
    from test_agents_page import run_js
    text = PAGE.read_text()
    notice = re.search(r'objectName: "neverUnreadable"(.*?)\n      }', text, re.S).group(1)
    clear = re.search(r'objectName: "neverClear"\s*visible: ([^\n]+)', text).group(1)
    assert 'page.s.goTo("appagents", "", "")' in notice
    assert '"--page"' in text
    result = run_js('var page = {neverProblem: ""};\n' +
                    function_source(PAGE, "neverReportWhy") +
                    '\nconsole.log(JSON.stringify([neverReportWhy({state: "unreadable", why: "no record"}), ' +
                    'neverReportWhy({state: "ok", why: ""}), ' + clear + ']));')
    assert result == ["no record", "", False]
