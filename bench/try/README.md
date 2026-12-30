# The try-out

`bench/try/try.py` opens one window with this checkout running in it, on copies:
the Omarchy shell as installed, the daemon, the settings pages and the five
example agents waiting for approval, with a few made-up shared notes (`notes/`). Closing the window, Ctrl+C or `bench/try/try.py stop` ends
it and removes everything it made. `--agent FOLDER` puts a draft of your own there
too, waiting for approval in the copy.

**What seals it off.** `sway` draws the window. Everything else runs in a
bubblewrap box with its own process list, whose home (`/home/try`) and runtime
folder are made for the run in `/tmp/voice-try.*`. The person's home, runtime
folder, desktop socket, session bus and systemd are not in it, so nothing in it
can name them. It is given, to read only, `/usr`, a few files of `/etc`, this folder,
and one file saying whether the real screen is locked.

**How it looks.** Like the person's own shell: `look()` copies in their theme's colours and its own
picture, the shell's text size and the settings window's sizes, and nothing else of their settings. It
only reads them. A headless test looks as Omarchy ships it unless told `--look mine`.

**What it can still reach.** Claude's own address, `api.anthropic.com`, and nothing
else: the box has no network, and `way_out.py` passes on calls to that address only. So
this machine's own ports, other sites and downloads are out, and web pages an agent
is asked for are refused. The graphics card. An agent in the box can read the
short-lived token and use it at that address while it lasts, as any agent on the
desktop can.

**The sign-in.** `sign_in()` reads Claude's sign-in file and hands the box only the
short-lived access token, through a file that exists in memory. The token that
renews it stays out. It does not start with under an hour left. `--no-sign-in`
leaves it out: every page works and no agent answers.

**No check is changed.** The shell in the box runs from `/usr/share/omarchy/shell`,
so the daemon's check on who approves passes for the reason it does on the desktop.
A locked or unreadable screen refuses there too.

**Things to watch** (`play/`, `jobs/`). A button at the bottom left, behind the settings, opens a panel that starts
a pretend download, a program that ends well, one that fails, and a window that says when it is
done: about three minutes each, as often as you like. "Claude Code" opens a real session in a
terminal, on the same sign-in. None of it is part of Agent Voice, and it can approve nothing.

**Notices.** `notify-send` is the real one, on a session bus of the box's own, so a notice shows in the window as
the shell shows it. `notify-phone` sends nothing: its exact text appears on a pretend phone at the bottom right.
Both are in the box's `notices.log` too.

**Antigravity.** Visualizer and Web agent run on it. Its Google sign-in is never brought in, and there is
no systemd to make its closed box with, so their pages, approval and settings work and they can't
answer; the window says so when one is asked. Visualizer names a skill that is a placeholder: the box
has a made-up one (`skills/sample-design`), or it could not be approved.

**What stands in for something** (`bin/`, `lib/`): the microphone, wake word and transcription do nothing;
`systemctl` starts and stops only the box's daemon; `systemd-run` starts only the index's helper, in the
helper's own sandbox but without systemd's memory and priority limits. `hyprctl` answers two questions,
from files `try.py` writes outside the box: is the real screen locked, and which windows are open in the box,
as sway has them. The box isn't given sway's own socket, because that would start programs outside it. Pictures
of a window are the real `grim`'s; the list of windows is sway's, not Hyprland's. The shell's screensaver
and lock are off, since the box has no password to unlock with. Python is the system's, not the install's.

**Testing it.** `--headless` draws on no screen. It is a test of its own kind, which may run beside the
person's and is reached only by `stop --headless` and `ask --headless`. `pointer.py` clicks there,
`try.py ask` types to an agent, `--keep-logs` keeps the logs, and `listing.py` before
and after shows that nothing of the person's changed.
