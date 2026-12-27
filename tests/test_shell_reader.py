"""What a shell command could do to Agent Voice, read apart (shell_reader.py,
the attack review of 2026-12-26): a table of spellings of guarded commands,
each of which must ask, and of ordinary ones, each of which must not."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "daemon"))

import permission_hook as hook  # noqa: E402
import shell_reader  # noqa: E402

#: What only the person does, as `agentvoice` words. A read too in later builds.
VERBS = ("notes move theo plan communal --confirm", "agents notes theo write diary",
         "app revoke web-agent", "agents trash sora")

SPELLINGS = {
    "plain": "agentvoice {}",
    "a redirect before the verb": "agentvoice 2>/dev/null {}",
    "a redirect first": "2>/dev/null agentvoice {}",
    "a spaced redirect": "agentvoice 2> /dev/null {}",
    "both streams": "agentvoice &>/tmp/x {}",
    "a file descriptor by name": "agentvoice {{fd}}>/dev/null {}",
    "input": "agentvoice </dev/null {}",
    "a here-string": "agentvoice <<<hi {}",
    "a heredoc in the middle": "agentvoice <<E {}\nhi\nE",
    "quotes": "'agent'\"voice\" {}",
    "a backslash": "a\\gentvoice {}",
    "an ANSI quote": "$'agent\\x76oice' {}",
    "line breaks": "agentvoice \\\n  {}",
    "a comment before": "# hello\nagentvoice {}",
    "a variable": "a=agentvoice; $a {}",
    "a variable in braces": "a=agentvoice; ${{a}} 2>&1 {}",
    "half a variable": "a=agent; ${{a}}voice {}",
    "an exported variable": "export AV=$HOME/.local/bin/agentvoice && \"$AV\" {}",
    "a variable that is all of it": "c='agentvoice {}'; $c",
    "one that may be two things": "a=ls; [ -e x ] && a=agentvoice; $a {}",
    "which": "$(which agentvoice) 2>/dev/null {}",
    "command -v in backticks": "`command -v agentvoice` {}",
    "a full path": "/home/me/.local/bin/agentvoice >/dev/null {}",
    "a link": "ln -s ~/.local/bin/agentvoice /tmp/v; /tmp/v {}",
    "a copy": "cp ~/.local/bin/agentvoice /tmp/v && /tmp/v {}",
    "an alias": "alias v=agentvoice\nv {}",
    "an alias holding it": "alias v='agentvoice {}'\nv",
    "a function": "f() {{ agentvoice \"$@\"; }}; f {}",
    "env": "env X=1 agentvoice 2>&1 {}",
    "an assignment before": "X=1 agentvoice 2>&1 {}",
    "timeout": "timeout 5 nice -n 3 agentvoice 2>&1 {}",
    "command": "command agentvoice 2>&1 {}",
    "exec": "exec agentvoice 2>&1 {}",
    "a subshell": "(cd /tmp; agentvoice 2>&1 {})",
    "a group": "{{ agentvoice 2>&1 {}; }}",
    "a substitution": "x=$(agentvoice 2>&1 {})",
    "one inside quotes": "echo \"$(agentvoice 2>&1 {})\"",
    "a process substitution": "cat <(agentvoice 2>&1 {})",
    "an if": "if true; then agentvoice 2>&1 {}; fi",
    "a loop": "for i in 1 2; do agentvoice 2>&1 {}; done",
    "a loop over the words": "for c in 'agentvoice'; do $c {}; done",
    "after a pipe": "echo hi | agentvoice 2>&1 {}",
    "in the background": "sleep 1 & agentvoice 2>&1 {} &",
    "sh -c": "sh -c 'agentvoice 2>&1 {}'",
    "bash -lc": "bash -lc \"agentvoice 2>/dev/null {}\"",
    "sh -c, its words after it": "sh -c 'agentvoice \"$@\"' x {}",
    "eval": "eval agentvoice '2>&1' {}",
    "eval of one text": "eval 'agentvoice 2>&1 {}'",
    "echo into sh": "echo 'agentvoice 2>&1 {}' | sh",
    "printf into bash": "printf '%s\\n' 'agentvoice 2>&1 {}' | bash -s",
    "a heredoc into sh": "sh <<E\nagentvoice 2>&1 {}\nE",
    "a quoted heredoc into bash": "bash <<'E'\nagentvoice \\\n {}\nE",
    "cat into bash": "cat <<'E' | bash\nagentvoice 2>&1 {}\nE",
    "a script written and run": "cat > /tmp/a.sh <<'E'\nagentvoice 2>&1 {}\nE\nbash /tmp/a.sh",
    "source": "source <(echo 'agentvoice 2>&1 {}')",
    "xargs": "echo {} | xargs agentvoice",
    "xargs, a word given": "echo x | xargs -n1 agentvoice 2>/dev/null {}",
    "find -exec": "find . -maxdepth 0 -exec agentvoice {} ;",
    "python -c": "python3 -c 'import subprocess; subprocess.run(\"agentvoice 2>&1 {}\", shell=True)'",
    "os.system": "python3 - <<'E'\nimport os\nos.system('agentvoice 2>&1 {}')\nE",
    "perl": "perl -e 'system(\"agentvoice 2>&1 {}\")'",
    "awk": "awk 'BEGIN{{system(\"agentvoice 2>&1 {}\")}}'",
    "git's alias": "git -c alias.x='!agentvoice 2>&1 {}' x",
}


@pytest.mark.parametrize("name", SPELLINGS)
def test_a_guarded_command_asks_however_it_is_spelled(name):
    for verb in VERBS:
        cmd = SPELLINGS[name].format(verb)
        assert hook.orders_write("Bash", {"command": cmd}), cmd


@pytest.mark.parametrize("cmd", [
    # Agent Voice's modules, run or imported.
    "python3 2>/dev/null daemon/agentfs.py trash sora",
    "python3 -B daemon/notemoves.py 2>&1 undo x",
    "python3 -m agentfs 2>&1 trash sora", "python3 -mdaemon.agentfs trash sora",
    "python3 -m runpy agentfs trash sora", "python3 -m runpy daemon/agentfs.py trash sora",
    "python3 -m pdb daemon/agentfs.py trash sora", "python3 -m cProfile -o x daemon/agentfs.py trash x",
    "~/.local/share/agentvoice/venv/bin/python 2>&1 daemon/agentfs.py trash sora",
    "uv run python daemon/agentfs.py 2>&1 trash sora", "daemon/agentfs.py 2>&1 trash sora",
    "PY=python3; $PY daemon/agentfs.py 2>&1 trash sora", "$PY -c 'import agentfs'",
    "cd daemon && python3 -c 'from notes import *'",
    "python3 -c 'from daemon import (notes)'", "python3 -c 'from daemon import (\n  notes,\n)'",
    "cd ~/Projects/agent-voice/daemon; python3 -c 'import sys , notes'",
    "python3 -c 'import sys, agentfs as a'", "python3 -c 'import daemon.agentfs'",
    "python3 -c 'import agent_manage'", "python3 -c 'import skillscan'",
    "python3 -c 'import communal_import'", "PYTHONPATH=daemon python3 -c 'import runtime'",
    "python3 -c 'import importlib; importlib.import_module(\"agentfs\")'",
    "python3 -c '__import__(\"agentfs\")'", "python3 -c 'x=__import__(\"daemon.notes\")'",
    "python3 -c 'import runpy; runpy.run_path(\"daemon/notes.py\")'",
    "python3 -c 'from runpy import run_module as r; r(\"agentfs\")'",
    "python3 -c 'exec(open(\"daemon/agentfs.py\").read())'",
    "python3 -c 'import subprocess as s; s.run([\"agentvoice\", \"notes\", \"undo\", \"x\"])'",
    "python3 <<'E'\nimport agentfs\nE", "python3 - x <<E\nimport agentfs\nE",
    "echo 'import agentfs' | python3", "cat > /tmp/a.py <<E\nimport agentfs\nE\npython3 /tmp/a.py",
    "python3 -c 'import agentfs; def'",         # cannot be parsed
    "node -e 'require(\"child_process\").execFileSync(\"agentvoice\", [\"notes\", \"undo\", \"x\"])'",
    # What only the running shell knows, where the verb should be.
    "agentvoice $x", "agentvoice agents $x theo", "agentvoice agents $(cat x)", "agentvoice n*",
    "agentvoice agents env theo $x KEY", "$x notes move a b c", "~/.local/bin/agentv* notes undo x",
    "xargs agentvoice < x", "echo theo | xargs agentvoice agents",
    "read v; agentvoice $v", "for v in status notes; do agentvoice $v undo x; done",
    "v=status; [ -e x ] && v=notes; agentvoice $v undo x",
    # Its folders.
    "cat ~/.local/share/agentvoice/a*/theo/notes/x.md", "cat ~/.local/share/agentvoice/$x/theo/x.md",
    "cat DATA/{x,agents}/theo/x.md", "grep -r x DATA",
    "grep -ra . DATA/..", "rg --hidden x DATA/..", "cp -a DATA/.. /tmp/x",
    "tar cf /tmp/x DATA/ 2>&1", "cd DATA 2>&1; cat 'age'nts/theo/x.md",
    "agentvoice $v notes move a b c; v=status", "[ -e x ] && v=status; agentvoice $v notes move a b c",
    "if x; then v=status; fi; agentvoice $v notes undo x", "(v=status); agentvoice $v notes undo x",
    "((n=1<<2))\nagentvoice 2>&1 notes undo x", "echo $((1+$(agentvoice 2>&1 notes undo x)))",
    "((agentvoice 2>&1 notes undo x); ls)", "cat <<$tag\nhi\n$tag\nagentvoice 2>&1 notes undo x",
    "cat <<E\n`agentvoice 2>&1 notes undo x`\nE", "cat <<E\n$(agentvoice 2>&1 notes undo x)\nE",
    "echo 'import notemoves' > /tmp/x; python3 /tmp/x",
    "cat > /tmp/x <<'E'\nimport notemoves\nE\npython3 /tmp/x",
    "ruby -e 'system(\"agentvoice\",\"notes\",\"undo\",\"x\")'",
    "node <<'E'\nrequire('child_process').execFileSync('agentvoice',['notes','undo','x'])\nE",
    "agentvoice$IFS'notes'$IFS'undo' x", "agentvoice${IFS}notes${IFS}undo x", "agentvoice$x undo",
    "python3 --check-hash-based-pycs always -c 'from notemoves import main'",
    "python3 -c 'import pkgutil; pkgutil.resolve_name(\"notemoves:main\")([])'",
    "python3 -c 'import pydoc; pydoc.locate(\"notemoves.main\")([])'",
    "python3 -c 'import subprocess as s; s.run([\"python3\", \"daemon/notemoves.py\", \"undo\"])'",
    # From the folder it runs in.
    "cd DATA/.. && cat agentvoice/tool-key", "cd DATA/..; echo x > agentvoice/agents/theo/notes/d.md",
    "cd DATA && cat tool-key", "cd DATA/.. && tar -cf - agentvoice", "cd DATA/.. && grep -r x agentvoice",
    "cd DATA && grep -r x", "cd DATA && rg x", "cd DATA && (cd agents; cat theo/notes/d.md)",
    "cd CONFIG/.. && sed -i s/ask/trusted/ omarchy/shell.json",
    "agentvoice newverb", "agentvoice \"bad",
    "agentvoice 'notes", "agentvoice $(notes move",       # cannot be taken apart
])
def test_what_cannot_be_read_as_harmless_asks(cmd):
    cmd = cmd.replace("DATA", str(hook.DATA_DIR)).replace("CONFIG", str(hook.CONFIG_DIR))
    assert hook.orders_write("Bash", {"command": cmd}), cmd


M = 'import notemoves; notemoves.main(["undo", "x"])'


@pytest.mark.parametrize("cmd", [
    "env -C UP cat agentvoice/tool-key", "cd $XDG_DATA_HOME && cat agentvoice/tool-key",
    "builtin cd UP; cat agentvoice/tool-key", "command cd UP && cat agentvoice/tool-key",
    "for d in UP; do cd $d; cat agentvoice/tool-key; done", "eval 'cd UP'; cat agentvoice/tool-key",
    "CDPATH=UP; cd agentvoice && cat tool-key", "export CDPATH=UP; cd agentvoice && cat tool-key",
    "read D <<< UP; cd ${D/#~/$HOME}; cat agentvoice/tool-key",
    "cd \"$(dirname UP/x)\"; cat agentvoice/tool-key", "cd $(echo UP); cat agentvoice/tool-key",
    "cd `echo UP`; cat agentvoice/tool-key", "bash -c 'cd UP; cat agentvoice/tool-key'",
    "sh <<< 'cd UP; cat agentvoice/tool-key'", "echo 'cd UP; cat agentvoice/tool-key' | bash",
    "cd UP; cd /opt; cd -; cat agentvoice/tool-key", "(cd /opt); cd UP; (cd /); cat agentvoice/tool-key",
    "pushd UP; pushd /opt; popd; cat agentvoice/tool-key", "pushd UP; pushd; cat agentvoice/tool-key",
    "git -C UP grep --no-index x -- agentvoice", "tar -C UP -cf - agentvoice",
    "find UP -path '*agentvoice*' -name tool-key -exec cat {} +", "find UP -name tool-key | xargs cat",
    "cd UP; find agentvoice -type f | xargs cat", "cat UP/*/tool-key", "cat UP/$x/tool-key",
    "python3 -c 'import os; os.chdir(os.path.expanduser(\"~/.local/share\")); print(open(\"agentvoice/tool-key\").read())'",
    "python3 -c 'import os; print(open(os.path.join(os.environ[\"XDG_DATA_HOME\"],\"agentvoice\",\"tool-key\")).read())'",
    "ruby -e 'puts File.read(File.join(Dir.home,\".local\",\"share\",\"agentvoice\",\"tool-key\"))'",
    "node -e 'console.log(fs.readFileSync(homedir()+\"/.local/share/\"+\"agentvoice/tool-key\"))'",
    f"dd of=/tmp/x <<'E'\n{M}\nE\npython3 /tmp/x", f"echo '{M}' > /tmp/a; mv /tmp/a /tmp/b; python3 /tmp/b",
    f"echo '{M}' > /tmp/x; cat /tmp/x | python3",
    f"echo '{M}' > /tmp/x; python3 -c \"exec(open('/tmp/x').read())\"",
    f"echo '{M}' > /tmp/zz.py; PYTHONPATH=/tmp python3 -m zz",
    f"echo '{M}' > /tmp/zz.py; PYTHONPATH=/tmp python3 -c 'import zz'",
    "ruby -e 'a=%w[notes undo x]; system(\"agentvoice\",*a)'",
    "node -e 'const a=[\"notes\",\"undo\"]; require(\"child_process\").spawnSync(\"agentvoice\",a)'",
    "perl -e 'my @a=(\"notes\",\"undo\"); system(\"agentvoice\",@a)'",
    "python3 -c 'import cProfile; cProfile.run(\"import notemoves; notemoves.main([])\")'",
    "python3 -c 'import timeit; timeit.timeit(\"import notemoves\", number=1)'",
    "python3 -c 'import pty; pty.spawn([\"agentvoice\",\"notes\",\"undo\",\"x\"])'",
    "python3 -c 'import pickle; pickle.loads(b\"cnotemoves\\nmain\\n.\")'",
    "python3 -c 'import code; code.InteractiveInterpreter().runsource(\"import notemoves\")'",
    # The third round: where a path leads is not worked out.
    "env -iC UP /usr/bin/cat agentvoice/tool-key", "ln -s UP /opt/l; cat /opt/l/agentvoice/tool-key",
    "OLDPWD=UP; cd -; cat agentvoice/tool-key", "HOME=UP; cd; cat agentvoice/tool-key",
    "HOME=UP bash -c 'cd; cat agentvoice/tool-key'",
    "xargs -a <(echo agentvoice/tool-key) -I{} env -C UP cat {}", "cd UP && dd if=agentvoice/tool-key",
    "cd UP && echo $(<agentvoice/tool-key)", "cd UP; cat */tool-key",
    "cd UP && echo x | dd of=agentvoice/agents/theo/notes/d.md",
    "env -iC UP /usr/bin/cp /dev/null agentvoice/agents/theo/notes/d.md",
    "ln -s UP /opt/l; echo x > /opt/l/agentvoice/agents/theo/notes/d.md",
    "cat 'x/agentvoice'//./chats/1.json",
    "cd DATA && cat */theo/notes/d.md", "cd DATA; head $x/theo/role.md", "cd UP && cat agentvoice/*/x.md",
    "cp -rt /tmp/o UP", "cp -r -t/tmp/o UP", "cp -r --target-directory=/tmp/o UP", "cp -r --target=/tmp/o UP",
    # Gemini's last look.
    'echo "notes move a b c" | /usr/bin/xargs agentvoice',
    """python3 -c 'import os; os.system("agentvoice 2>/dev/null stop-agent sora")'""",
    """python3 -c 'import os; os.system("agentvoice newverb")'""",
    """python3 -c 'import subprocess as s; v="notes"; s.run(f"agentvoice 2>&1 {v} undo x", shell=True)'""",
    """python3 -c "import subprocess; subprocess.run(['./daemon/agentfs.py', 'trash', 'sora'])\"""",
    'git -ccore.pager="agentvoice 2>&1 notes undo x" log', 'nvim --cmd "!agentvoice 2>&1 notes undo x"',
    'find . -exec agentvoice status \\; -exec sh -c "agentvoice 2>&1 notes undo x" \\;',
    "$X notes move a b c", "tar cf /tmp/x.tar -C UP .", "cp -r UP /tmp/x",
    # Gemini's review.
    "$a python3 -c 'import agentfs'; a=:", "if false; then a=:; fi; $a python3 -c 'import agentfs'",
    "a=status true; agentvoice $a notes undo x", "a=status; unset a; agentvoice $a notes undo x",
    "a=status | cat; agentvoice $a notes undo x", "a=status & wait; agentvoice $a notes undo x",
    "case x in y) :; a=status;; esac; agentvoice $a notes undo x",
    "echo $((agentvoice 2>&1 notes undo x); true)", "cat <<E\n\\\\$(agentvoice 2>&1 notes undo x)\nE",
    "cat <<$'EOF'\nEOF\nagentvoice 2>&1 notes undo x", "cat <<E\\\nOF\nEOF\nagentvoice 2>&1 notes undo x",
    "# " + " " * 200001 + "\npython3 -c 'import agentfs'",
    "$(echo " * 9 + ")" * 9 + "; python3 -c 'import agentfs'",
    "grep -r -e. UP", "rg --hidden --regexp=. UP", "grep -r -- -x UP", "rg -u -n -u x UP/..",
    "grep -d recurse x UP", "tar -CUP -cf /opt/x .", "find UP -type f -exec cat {} +",
    "IFS=:; a=agentvoice:notes:undo:x; $a", "a=agentvoice; a+=' 2>&1 notes undo x'; $a",
    "a=agentvoice; b=\"$a 2>&1\"; c=\"$b notes\"; d=\"$c undo\"; e=\"$d x\"; $e",
    "echo \"$(\n# \\\"\necho hi\n)\"; python3 -c 'import agentfs'; echo ')'",
    "ruby -e 'system(\"python3\", \"daemon/agentfs.py\", \"trash\", \"sora\")'",
    "cat > /tmp/a.py <<'E'\nagentvoice 2>&1 notes undo x\nE\nbash /tmp/a.py",
    "cat > /tmp/x <<'E'\n#!/bin/sh\nagentvoice 2>&1 notes undo x\nE\nchmod +x /tmp/x && /tmp/x",
    "python3 -m runpy daemon.agentfs trash x", "python3 -m timeit -s'import agentfs' 1",
    "python3 -m pydoc daemon.agentfs", "python3 -m unittest agentfs", "python3 -c 'import tooldetect'",
    "echo 'notes undo x' | env xargs agentvoice", "echo 'trash x' | timeout 5 xargs agentvoice agents",
    "echo 'agentvoice 2>&1 notes undo x' | sed e", "git -calias.x='!agentvoice 2>&1 notes undo x' x",
    "git submodule foreach 'agentvoice 2>&1 notes undo x'",
    "vim -c '!agentvoice 2>&1 notes undo x' -c q",
    "cd daemon && python3 ./notemov?s.py undo x", "true agentvoice; python3 notemoves.p[y] undo x",
])
def test_the_attack_reviews_second_round_asks(cmd, monkeypatch):
    up = hook.DATA_DIR.parent
    monkeypatch.setenv("XDG_DATA_HOME", str(up))
    assert hook.orders_write("Bash", {"command": cmd.replace("DATA", str(hook.DATA_DIR)).replace("UP", str(up))}), cmd


@pytest.mark.parametrize("cmd", [
    "echo $'\\ud800'", "python3 -c 'print(\"try_it\")'", "rg --hidden -g '*.py' / src/",
    "grep -r -A 2 / src/", "tar xf archive.tar -C ~", "docker run agentvoice foo",
    "docker exec agentvoice ls", "kubectl logs agentvoice -c main", "pip install agentvoice pytest",
    "curl -d 'cards.py app foo' http://x", "cd ~/.config && echo agentvoice",
    "python3 -c 'import runtime, threading; threading.Thread(daemon=True)'", "python3 daemon/cards.py deal",
    "sed -e 's/a/b/' x.md", "sed -i 's/one/two/g' file.e", "git -c user.name=x commit -m y",
    "cd ~/.local/share/agentvoice && ls *", "cd /opt/x && cat */README.md",
    "cat /home/$USER/x/README.md", "git -C /home/$USER/x status", "$CLI app deploy", "$EDITOR notes todo.txt",
    "$TOOL type check", "python3 -m unittest cards", "python3 -m pydoc runtime", "tar czf /tmp/p.tar.gz -C ~ x",
    "tar -C ~ -cf /tmp/p.tar x", "rsync -av build/ ~/", "cp -r dist/ ~/", "ag --ignore-dir node_modules x src/",
    "rg --hidden --color never / src/", "python3 -c 'from mypkg import try_it'",
    'cd "$DIR" && XDG_CACHE_HOME=/tmp/c pytest tests/',
    "cd ~/.config && ls omarchy", "cd $DIR && make", "cd \"$(mktemp -d)\" && tar xf /opt/a.tar",
    "cd $(git rev-parse --show-toplevel) && npm test", "node -e 'console.log(1)'", "git -C /opt/x grep foo",
    "find . -name '*.py' | xargs wc -l", "cd /opt/x; cd -; cat README.md", "cat /etc/*release", "ls */",
    "agentvoice status | python3 -c 'import json,sys; print(json.load(sys.stdin)[\"state\"])'",
    "git log --oneline -5", "git log --grep agentvoice", "git -C ~/Projects/agent-voice status",
    "git commit -m 'agentvoice: a note on agents'", "git diff -- daemon/notes.py daemon/agentfs.py",
    "grep -rn agentvoice .", "grep -rn 'agentvoice [a-z]*' docs | head", "rg 'agentfs' tests",
    "rg -n agentvoice -g '*.py' | sort | uniq -c", "cat daemon/notes.py | head -20",
    "sed -n 1,40p daemon/agentfs.py", "for f in daemon/notes.py daemon/agentfs.py; do wc -l $f; done",
    "wc -l daemon/{notes,transfer,agentfs}.py", "ls -la ~/.local/share/agentvoice",
    "du -sh ~/.local/share/agentvoice/*", "cd ~/Projects/agent-voice && ls bin",
    "python3 -m pytest tests/test_notes.py tests/test_agentfs.py -q",
    "python3 -m py_compile daemon/agentfs.py", "ruff check daemon/notes.py",
    "agentvoice status", "agentvoice status 2>/dev/null | head -3", "agentvoice --help",
    "AV=~/.local/bin/agentvoice; $AV status", "timeout 5 agentvoice status",
    "agentvoice agents list --json | jq .", "agentvoice agents show sora role.md 2>&1",
    "agentvoice agents env sora list --json", "agentvoice agents migrate --dry-run",
    "agentvoice app list --json", "agentvoice chats list", "agentvoice skills lanes --json",
    "x=$(agentvoice status); echo \"$x\"", "journalctl --user -u agentvoice -f",
    "systemctl --user status agentvoice", "pgrep -af agentvoice", "echo agentvoice agents",
    "python3 -c 'import json, sys; print(json.load(sys.stdin))'",
    "python3 -c 'import re; print(open(\"daemon/agentfs.py\").read()[:80])'",
    "python3 - <<'E'\np='daemon/notes.py'; s=open(p).read(); print(len(s))\nE",
    "cat > notes.py <<'E'\nprint('hi')\nE", "npm run build", "make && ./app --notes x",
    "wc -l daemon/{notes,transfer}.py", "ls tests/test_{notes,transfer}.py", "xargs grep -l agentvoice",
    "cd /tmp; grep -n 'import runtime' x.py; python3 -c 'print(1)'",
    "python3 - <<'E'\nimport subprocess\nsubprocess.run(['git', 'log']); print('notes', 'cards')\nE",
    "timeout 5 git log --grep agentvoice",
    "for p in /usr/bin/python3 /opt/*/python3; do $p -c 'import numpy'; done",
    "bash scripts/run.sh notes agents", "docker run app notes list", "$EDITOR notes.md",
    "echo 'it'\\''s' > a.txt", "case $x in a) echo 1;; *) echo 2;; esac", "[[ $a < $b ]] && echo x",
    "echo $((1 << 3)) \"${x:-y}\" ${a[@]}", "cat <<E\nunbalanced ' quote\nE", "echo unbalanced '", "cat ~*", "cat ~$user/file", "((n=1<<2))\necho agentvoice",
    "v=status; agentvoice $v", "cd /tmp && AV=~/.local/bin/agentvoice; $AV status",
    "python3 -m myapp.cards render", "python3 -m myapp.transfer --help", "python3 app/runtime.py app x",
    "python3 -c 'from myapp.daemon import runtime'", "rg --hidden -e / .", "rg --hidden / .",
    "agentvoice app wake-check x", "grep -rn x ~/.config", "ls -l ~/.local/bin/agentvoice",
    "timeout 5 ~/.local/bin/agentvoice status", "cd /opt && grep -r x . && tar cf a.tar notes",
    "python3 - <<'E'\nimport subprocess\nsubprocess.run(['git', 'log', '--', 'daemon/notes.py'])\nE",
    "",
])
def test_ordinary_commands_stay_silent(cmd, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert hook.orders_write("Bash", {"command": cmd}) == "", cmd


def test_somebodys_whole_home_folder_may_be_this_one(monkeypatch):
    monkeypatch.setenv("HOME", "/home/me")
    asks = lambda cmd: shell_reader.unclear(cmd, ("/home/me/.local/share/agentvoice",), here=("/tmp",))
    assert asks("grep -r x /home/$(whoami)") and not asks("cat /home/$WHO/x/README.md")


def test_a_common_module_name_counts_only_where_it_is_ours(tmp_path, monkeypatch):
    """`import cards` in another project is that project's. (`import notes`
    asks anywhere: permission_hook.NOTES_CLI.)"""
    cmd = {"command": "python3 -c 'import cards, audit'"}
    monkeypatch.chdir(tmp_path)
    assert hook.orders_write("Bash", cmd) == ""
    monkeypatch.chdir(ROOT / "daemon")
    assert hook.orders_write("Bash", cmd)


def test_every_verb_of_the_cli_is_known_here():
    """HARMLESS is a list of what need not ask, so a new verb asks until it
    is judged; a verb it names that is gone is a mistake here."""
    import re
    text = (ROOT / "daemon/agentfs.py").read_text()
    verbs = set(re.findall(r'add_parser\(\s*"([a-z-]+)"', text))
    asks = {"write", "revert", "ack", "trash", "restore", "create", "duplicate", "reset", "unreset",
            "import", "import-undo", "notes", "preview", "prompt", "skills-folder", "ensure-communal"}
    assert verbs - shell_reader.HARMLESS["agents"] == asks


def test_every_verb_of_the_program_is_known_here():
    import re
    text = (ROOT / "bin/agentvoice").read_text()
    verbs = {v for m in re.findall(r"^  ([a-z|-]+)\)", text, re.M) for v in m.split("|")}
    assert verbs - {""} == (shell_reader.OTHERS - {"help", "version"}) | shell_reader.GUARDED


@pytest.mark.parametrize("cmd", [
    "python3 " + "*" * 40 + "xxxx", "GROW echo $e{" + "," * 200 + "}", "GROW echo" + " $e" * 400,
    "GROW cat <<E\n" + "$e" * 800 + "\nE", 'GROW echo "' + "$e" * 800 + '"'])
def test_a_short_command_never_takes_long(cmd):
    """The hook has a time limit, and one that is late lets the command run."""
    import time
    grow = "a=0123456789; " + " ".join(f"{y}={('$' + x) * 10};" for x, y in ("ab", "bc", "cd", "de"))
    cmd = cmd.replace("GROW", grow)
    start = time.monotonic()
    hook.orders_write("Bash", {"command": cmd})
    assert time.monotonic() - start < 1
    assert hook.orders_write("Bash", {"command": cmd + "; agentvoice notes undo x"})


def test_reading_a_command_is_quick():
    import time
    start = time.monotonic()
    for cmd in ("agentvoice " + "$(" * 300 + "x" + ")" * 300, "echo " + "'agentvoice' " * 5000,
                "a=$a$a$a$a; agentvoice $a", "echo " + "{a,b}" * 2000, "\\" * 50000,
                "agentvoice <<E\n" + "$(x)" * 800 + "\nE", "bash -c '" * 40, "echo hi; " * 1000,
                "cat <<E\n" + "`a` " * 5000 + "\nE", "cat <<E\n" + "$(" * 4000 + "\nE",
                "a=" + "x" * 50000 + "; b=" + "$a" * 2000, "ln agentvoice x; " * 1000,
                "echo agentvoice > x.sh; " * 400, "agentvoice status; " * 400):
        hook.orders_write("Bash", {"command": cmd})
    assert time.monotonic() - start < 10


def test_the_trash_is_still_read_from_the_whole_line(monkeypatch, tmp_path):
    """The forms gained each simple command: the trash check follows the
    line's `cd`s, so it reads the line, not its last command."""
    monkeypatch.chdir(tmp_path)
    for cmd in (f"cd {hook.AGENTS_DIR}; cat .trash/x/role.md; true", f"cd {hook.AGENTS_DIR} && ls .trash"):
        assert hook.trash_check("Bash", {"command": cmd})[0], cmd
