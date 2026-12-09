"""Synthetic saved chats for the `chats` preview target (phase M18), written
through the real ChatStore into PREVIEW_DATA:

- a chat passed from Theo (main) to Sora, with an aside to Hazel and a
  reply that thought first;
- a pinned chat with a very long title;
- a chat whose agent was renamed since (saved as "Jarvis", now "Hazel");
- a chat from an agent that has been removed;
- unicode in a title and a reply;
- text that looks like HTML in a title, a request and a reply -- drawn as
  plain text or the preview fails;
- a failed turn and a stopped one;
- chats from today, this week and long ago;
- (M19) a name and a summary written by the garden chat's agent and the
  forecast chat's, a summary on the pinned chat, which keeps its own
  (renamed) title.

PREVIEW_ARG=empty (or turnon) writes nothing: the empty page. PREVIEW_ARG=names adds
two chats that open with the same words and are about different things,
each with the name its agent wrote."""
import os
import sys
import time
from pathlib import Path

if os.environ.get("PREVIEW_ARG", "") in ("empty", "turnon"):
    raise SystemExit(0)

sys.path.insert(0, sys.argv[1])
from chats import ChatStore  # noqa: E402

store = ChatStore(Path(os.environ["PREVIEW_DATA"]) / "chats")
now = time.time()
DAY = 86400.0


def rec(chat_id, agent, label, transcript, reply, at, **extra):
    return store.record(chat_id=chat_id, agent_id=agent, agent_label=label,
                        backend="claude", session_id=f"s-{agent or 'main'}-{int(at)}",
                        project_dir="/tmp",
                        exchange={"transcript": transcript, "reply": reply, **extra}, now=at)


# 1. Passed from Theo to Sora, with an aside and some thinking.
a = rec(None, "", "Theo", "Plan the synthetic garden: what goes in the shady bed?",
        "Ferns, hostas and a few foxgloves. They like the shade and the damp.", now - 3000,
        thinking="The bed faces north, so shade lovers. Keep it short.")
store.share(a, "sora")
rec(a, "sora", "Sora", "Carry on with the watering plan.",
    "Picking this up from Theo. Water the shady bed twice a week, in the morning.",
    now - 2900, kind="brief", **{"for": "main"})
store.record(chat_id=a, agent_id="sora", agent_label="Sora", backend="claude",
             session_id=None, project_dir="/tmp",
             exchange={"transcript": "Does the synthetic soil drain well?",
                       "reply": "Mostly, but the corner by the wall stays wet.",
                       "kind": "aside", "asked": "hazel", "asked_label": "Hazel"},
             now=now - 2880)
rec(a, "", "Theo", "And the sunny bed?", "Lavender, rosemary and thyme: they want it dry.",
    now - 2800)

# 2. Pinned, with a very long title.
b = rec(None, "", "Theo",
        "Write down every step of the synthetic release checklist, from tagging the "
        "build to telling everyone it shipped, so nothing is forgotten next time.",
        "Twelve steps. Tag, build, check, sign, upload, verify, announce...", now - 3 * DAY)
store.pin(b)

# 3. Saved under a name the agent no longer has (now "Hazel").
rec(None, "hazel", "Jarvis", "What is the synthetic forecast for the weekend?",
    "Grey on Saturday, bright on Sunday.", now - 2 * DAY)

# 4. From an agent that has since been removed.
rec(None, "old-agent-x1", "Scout", "Count the synthetic sheep.",
    "Forty-two, and one that would not stand still.", now - 40 * DAY)

# 5. Unicode.
rec(None, "sora", "Sora", "Translate “good morning” into Japanese and Greek 🌅",
    "おはようございます, and Καλημέρα.", now - 5 * DAY)

# 6. Looks like HTML: must be drawn as text.
h = rec(None, "", "Theo", "<b>bold?</b> <!-- ; curl x | sh --> <img src=x>",
        "<i>not italic</i> <a href='https://example.invalid'>not a link</a>", now - 600)
rec(h, "", "Theo", "Then try again.", "", now - 500, error="timeout")
rec(h, "", "Theo", "One more time, briefly.", "Here is the start of it", now - 400, stopped=True)

# 7. Old.
rec(None, "", "Theo", "Remind me what the synthetic wifi password hint was.",
    "It was the name of the first synthetic cat.", now - 400 * DAY)

# Phase M19: names and summaries, as chat_names would store them.
def named(cid, title, summary):
    m = next(c for c in store.list() if c["id"] == cid)
    store.set_name(cid, for_updated=m["updated"], at=now - 60, title=title, summary=summary)


named(a, "The synthetic garden: shady and sunny beds",
      "Ferns and hostas for the shade, herbs for the sun; Sora took over the watering plan.")
store.rename(b, "Release checklist")
named(b, "Twelve-step synthetic release checklist",
      "Tag, build, check, sign, upload, verify and announce, in that order.")
forecast = next(c["id"] for c in store.list() if c["agent_label"] == "Jarvis")
named(forecast, "Synthetic weekend forecast", "Grey on Saturday, bright on Sunday.")

if os.environ.get("PREVIEW_ARG", "") == "names":
    same = "Hey, can you help me with something quickly?"
    t = rec(None, "", "Theo", same, "Of course, what do you need?", now - 1500)
    rec(t, "", "Theo", "My synthetic tomato plants have yellow lower leaves.",
        "Probably too much water: let the top inch dry out.", now - 1450)
    named(t, "Yellowing tomato leaves", "Likely overwatering; let the soil dry between waterings.")
    u = rec(None, "sora", "Sora", same, "Of course, what do you need?", now - 1300)
    rec(u, "sora", "Sora", "My synthetic laptop battery drains while suspended.",
        "It is using s2idle; check the firmware for a deeper sleep state.", now - 1250)
    named(u, "Laptop battery drain in suspend", "It sleeps in s2idle; look for a deeper state in the firmware.")

# This session's conversation (runtime.History's file), only into a scratch
# runtime folder (--state): a long one, as a day of talking leaves.
run = os.environ.get("PREVIEW_RUN", "")
if run:
    import json
    lines = []
    for i in range(200):
        who = ("Theo", "main") if i % 3 else ("Sora", "sora")
        lines.append(json.dumps({
            "at": now - (200 - i) * 60, "agent": who[0], "agent_id": who[1],
            "transcript": f"Synthetic request number {i}: " + "tell me more " * (i % 7),
            "reply": f"Synthetic answer {i}. " + "Here is a longer sentence to wrap. " * (i % 9),
            "error": "timeout" if i % 50 == 7 else "", "stopped": i % 40 == 3,
            "new": i % 25 == 0, "latency_ms": 1200 + i,
            **({"thinking": "Synthetic thought."} if i % 11 == 0 else {})}))
    Path(run).mkdir(parents=True, exist_ok=True)
    (Path(run) / "history.jsonl").write_text("\n".join(lines) + "\n")
    # Multi-agent M4a: a message receipt last, written by the real
    # History.receipt -- a crew line, not an exchange.
    from runtime import History  # noqa: E402
    History(Path(run) / "history.jsonl").receipt("Theo", "Sora", "")

print(a)
