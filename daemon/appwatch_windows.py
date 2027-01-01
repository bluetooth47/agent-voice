"""Window identity and matches. Only the hash and phrase numbers survive a look."""
import hashlib
import json
import os
import re
import time

from appsettings import plain_label
from appwatch_local import Pause, boot, command, process, stuck


class Locked(Exception):
    pass


KEYS = ("error", "finished", "answer")


def instance():
    return os.getenv("HYPRLAND_INSTANCE_SIGNATURE", "")


def clients(engine):
    engine.unlocked()
    rows = json.loads(command(engine.world, ["hyprctl", "clients", "-j"]))
    if not isinstance(rows, list):
        raise ValueError
    for r in rows:
        if not re.fullmatch("[0-9a-fA-F]{1,16}", r["stableId"]) or not all(
                isinstance(r[k], str) for k in ("address", "class", "title")):
            raise ValueError
        int(r["pid"])
    return rows


def windows(engine):
    for r in clients(engine):
        p = process(r["pid"])
        if p:
            yield dict(pid=r["pid"], start=p[0], boot=boot(), instance=instance(),
                       title=plain_label(r["title"] or r["class"]),
                       full_title=r["title"],
                       **{k: r[k] for k in ("class", "address", "stableId")})


def locate(engine, t, m):
    rows = clients(engine)
    old = m.get("instance", t["instance"]) == instance()
    if old:
        rows = [r for r in rows if r["stableId"] == m.get("stableId", t["stableId"])]
        if not rows:
            return None
    rows = [r for r in rows if r["pid"] == t["pid"] and r["class"] == t["class"]]
    p = process(t["pid"])
    if len(rows) != 1 or not p or p[0] != t["start"] or boot() != t["boot"]:
        raise Pause("can't find the window")
    m.update(instance=instance(), stableId=rows[0]["stableId"])
    return rows[0]


def matches(t, text):
    text = " ".join(text.casefold().split())
    return [key + str(i) for key in KEYS for i, word in enumerate(t[key])
            if " ".join(word.casefold().split()) in text]


def picture(engine, item, m):
    world = engine.world
    epoch = engine.epoch
    for i in range(3):
        if i and world.mono is time.monotonic:
            time.sleep(1)
        engine.unlocked()
        if epoch != engine.epoch:
            raise Locked
        png = command(world, ["grim", "-T", m["stableId"], "-"])
        engine.unlocked()
        if epoch != engine.epoch:
            raise Locked
        if not png:
            raise ValueError
    digest = hashlib.sha256(png).hexdigest()
    if digest != m.get("hash"):
        text = command(world, ["tesseract", "-", "-"], png).decode()
        engine.unlocked()
        if epoch != engine.epoch:
            raise Locked
        m.update(hash=digest, words=matches(item["target"], text))


def window(engine, item, m, pictures):
    t = item["target"]
    row = locate(engine, t, m)
    if row is None:
        return "stopped", "the window closed"
    seen = set(matches(t, row["title"]))
    old = set(m.get("seen", t["initial"]))
    if pictures:
        if "seen" not in m and "baseline" in t:
            m.update(t["baseline"])
            m["stableId"] = row["stableId"]
        first = "hash" not in m
        picture(engine, item, m)
        if first:
            old.update(m["words"])
        seen.update(m["words"])
    else:
        for key in ("words", "hash", "changed"):
            m.pop(key, None)
    m["seen"] = sorted(seen)
    for key in sorted(KEYS, key=lambda key: not item["values"][key]):
        fresh = sorted(word for word in seen - old if word.startswith(key))
        if fresh:
            if key == "answer":
                m["answerWords"] = fresh
            return key, "the window now shows words you asked about"
    if pictures:
        return stuck(engine.world, item, m, m["hash"], "the picture has not changed")
