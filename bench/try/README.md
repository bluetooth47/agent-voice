# The try-out

`bench/try/try.py` opens one window with this checkout running in it, on copies:
the Omarchy shell as installed, the daemon, the settings pages and File agent
waiting for approval. Closing the window, Ctrl+C or `bench/try/try.py stop` ends
it and removes everything it made. `--agent FOLDER` puts a draft of your own there
too, waiting for approval in the copy.

**What seals it off.** `sway` draws the window. Everything else runs in a
bubblewrap box with its own process list, whose home (`/home/try`) and runtime
folder are made for the run in `/tmp/voice-try.*`. The person's home, runtime
folder, desktop socket, session bus and systemd are not in it, so nothing in it
can name them. It is given, to read only, `/usr`, a few files of `/etc`, this folder,
and one file saying whether the real screen is locked.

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

**What stands in for something** (`bin/`, `lib/`): the microphone, wake word,
transcription, `notify-send` and `notify-phone` do nothing (what would have been
sent is in the box's `notices.log`); `systemctl` starts and stops only the box's
daemon; `systemd-run` starts only the index's helper, in the helper's own
sandbox but without systemd's memory and priority limits; `hyprctl` answers only
the lock check. Python is the system's, not the install's.

**Testing it.** `--headless WxH` draws on no screen, `pointer.py` clicks there,
`try.py ask` types to an agent, `--keep-logs` keeps the logs, and `listing.py` before
and after shows that nothing of the person's changed.
