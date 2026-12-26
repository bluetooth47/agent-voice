"""The voice library behind the Voice page: fetch, hear and remove a voice.

    agentvoice voice fetch <voice>          download it, checked against models.lock
    agentvoice voice sample <voice> [speed] read about a minute of text in it,
                                            or, for a voice not downloaded, play
                                            the short recording of it in samples/
    agentvoice voice remove <voice>         delete it from disk

Run by the settings screen, which reads stdout line by line: `progress <pct>`
while downloading, then `done`, or `error <why>` and a non-zero exit.

A download here is held to the same rules as install.sh's: the revision and
the sha256 come from models.lock, a voice with no recorded hash is refused,
nothing but https is followed, and the file is written under a temporary name
and renamed only once its hash matches -- so an interrupted download never
leaves a file that looks installed.

A Supertonic voice is one of ten inside a single archive, so fetching any of
them fetches all ten and removing any removes all ten. The archive is held to
the same hash rule, and only the files the engine opens are taken out of it.

A voice can be heard before it is downloaded: samples/ holds a few seconds of
every voice the page offers, recorded from the pinned models by
bench/render-samples.py. A recording is only ever played for the voice it is
named after, and never once that voice is on disk.
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
import urllib.request
from pathlib import Path

from paths import (ROOT, SUPERTONIC_FILES, SUPERTONIC_MODEL, VOICE_ID, is_supertonic,
                   piper_voices, supertonic_dir, voice_stem)

REPO = "rhasspy/piper-voices"

#: A GitHub release asset: a name, not a version, so the hash in models.lock
#: is what makes it the file that was measured.
SUPERTONIC_ARCHIVE = f"{SUPERTONIC_MODEL}.tar.bz2"
SUPERTONIC_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
                  + SUPERTONIC_ARCHIVE)

#: The voice every install has. Removing it would leave nothing to fall back
#: on when another voice is missing, so it stays.
DEFAULT_VOICE = "lessac-medium"

#: About a minute at normal speed: 219 words, which lessac-medium read in 68
#: seconds on this machine (Piper runs near 195 words a minute). Varied on purpose -- a question, numbers, a list said as
#: a sentence, a long clause -- because that is where voices differ.
SAMPLE = (
    "Hello. This is a preview of how I sound, so take a minute and listen. "
    "I will be the one reading your answers out loud, so it matters that I am "
    "easy to follow. Here is the kind of thing I might say. The build finished "
    "in forty two seconds, and all one hundred and twelve tests passed. Two "
    "files changed: the settings page and the installer. Would you like me to "
    "commit them now, or look over the changes first? "
    "Some voices are warmer, some are crisper, and some are simply faster. "
    "A low quality voice is lighter on your machine and a little thinner to "
    "the ear. A high quality voice is fuller, and about twice the size to "
    "download. "
    "If I am talking too quickly or too slowly, you can change my speed on the "
    "agent's Setup tab, and it applies from the very next reply, with nothing to "
    "reload. "
    "One more sentence, to hear how I handle a longer thought: when you wake "
    "me with your phrase, I listen until you pause, write down what you said, "
    "hand it to your agent, and read its answer back to you, a sentence at a "
    "time, so you hear the start while the rest is still being written. "
    "That is the end of the preview. Thanks for listening."
)


#: What every recording in samples/ says: about nine seconds, the same words in
#: every voice so two of them can be told apart by ear. Numbers are written as
#: words because that is how a reply reaches the voice (supertonic.spoken).
PREVIEW = (
    "Hello. This is how I sound. The build finished in forty two seconds, and "
    "all one hundred and twelve tests passed. Would you like me to commit the "
    "changes now, or look them over first?"
)

#: The recordings: <voice>.ogg, Opus, one per voice the Voice page offers.
CLIPS = ROOT / "samples"

#: Opus is 48kHz whatever was put into it.
CLIP_RATE = 48000

#: No recording is near this; a file that is cannot be one of them.
CLIP_MAX_BYTES = 1 << 20


def say(line: str) -> None:
    print(line, flush=True)


def fail(why: str) -> int:
    say(f"error {why}")
    return 1


def check_name(voice: str) -> str | None:
    return voice if VOICE_ID.fullmatch(voice or "") else None


def lock(path: Path | None = None) -> tuple[str, dict[str, str]]:
    """The pinned revision and every recorded hash, from models.lock."""
    text = (path or ROOT / "models.lock").read_text()
    rev = re.search(r"^revision piper ([0-9a-f]{40})$", text, re.M)
    hashes = dict(re.findall(r"^sha256 (\S+)\s+([0-9a-f]{64})$", text, re.M))
    return (rev.group(1) if rev else ""), hashes


def url_for(voice: str, rev: str, suffix: str = "") -> str:
    stem = voice_stem(voice)
    locale, rest = stem.split("-", 1)
    name, quality = rest.rsplit("-", 1)
    return (f"https://huggingface.co/{REPO}/resolve/{rev}/"
            f"{locale[:2]}/{locale}/{name}/{quality}/{stem}.onnx{suffix}")


class HttpsOnly(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to another https URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise urllib.error.URLError(f"refused a redirect to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener():
    return urllib.request.build_opener(HttpsOnly)


def download(url: str, dest: Path, want: str, progress=None,
             opener=None) -> None:
    """Fetch `url` to `dest`, refusing anything whose sha256 is not `want`."""
    if not url.startswith("https://"):
        raise ValueError("only https")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / f".download.{dest.name}.{os.getpid()}"
    digest = hashlib.sha256()
    try:
        with (opener or _opener()).open(url, timeout=60) as resp, open(tmp, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            got = 0
            while True:
                block = resp.read(1 << 16)
                if not block:
                    break
                out.write(block)
                digest.update(block)
                got += len(block)
                if progress and total:
                    progress(got, total)
        if digest.hexdigest() != want:
            raise ValueError(f"{dest.name} does not match the hash in models.lock")
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def supertonic_present(dest: Path) -> bool:
    return all((dest / n).is_file() for n in SUPERTONIC_FILES)


def unpack_supertonic(archive: Path, dest: Path) -> None:
    """Take the engine's files out of `archive` and put them at `dest`.

    Each one is looked up by its exact name and copied out as bytes into a
    name chosen here, so nothing the archive says about paths, links or
    modes is acted on. Built in a temporary folder beside `dest` and moved
    into place whole: an unpack cut short leaves nothing that looks
    installed, the same rule the sherpa-onnx wake model follows.
    """
    import shutil
    import tarfile
    import tempfile
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".supertonic.", dir=dest.parent))
    try:
        with tarfile.open(archive, "r:bz2") as tar:
            for name in SUPERTONIC_FILES:
                try:
                    member = tar.getmember(f"{SUPERTONIC_MODEL}/{name}")
                except KeyError:
                    raise ValueError(f"the archive has no {name}") from None
                if not member.isfile():
                    raise ValueError(f"{name} in the archive is not a plain file")
                with tar.extractfile(member) as src, open(tmp / name, "wb") as out:
                    shutil.copyfileobj(src, out)
        if dest.exists():
            shutil.rmtree(dest)
        os.replace(tmp, dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def fetch_supertonic(dest: Path | None = None, lock_path: Path | None = None,
                     opener=None) -> int:
    """Download the Supertonic model, which is every Supertonic voice."""
    dest = dest or supertonic_dir()
    if supertonic_present(dest):
        say("progress 100")
        say("done")
        return 0
    import supertonic
    if not supertonic.runnable():
        # 145MB that nothing here could play, and a row that then says
        # "downloaded" over a voice that still falls back to another.
        return fail("Supertonic voices are spoken by sherpa-onnx, which is not "
                    "installed. Run ./install.sh --sherpa, then try again")
    _, hashes = lock(lock_path)
    if SUPERTONIC_ARCHIVE not in hashes:
        return fail("the Supertonic model is not in models.lock, so it cannot be installed")
    last = [-1]

    def progress(got, total):
        pct = min(99, got * 100 // total)
        if pct != last[0]:
            last[0] = pct
            say(f"progress {pct}")

    archive = dest.parent / f".{SUPERTONIC_ARCHIVE}"
    try:
        download(SUPERTONIC_URL, archive, hashes[SUPERTONIC_ARCHIVE], progress,
                 opener=opener)
        unpack_supertonic(archive, dest)
    except Exception as e:  # noqa: BLE001 -- reported, not raised
        return fail(str(e) or type(e).__name__)
    finally:
        archive.unlink(missing_ok=True)
    say("progress 100")
    say("done")
    return 0


def fetch(voice: str, folder: Path | None = None, lock_path: Path | None = None,
          opener=None) -> int:
    if not check_name(voice):
        return fail("that is not the name of a Piper voice")
    if is_supertonic(voice):
        return fetch_supertonic(folder / SUPERTONIC_MODEL if folder else None,
                                lock_path, opener)
    folder = folder or piper_voices()
    stem = voice_stem(voice)
    if (folder / f"{stem}.onnx").exists() and (folder / f"{stem}.onnx.json").exists():
        say("progress 100")
        say("done")
        return 0
    rev, hashes = lock(lock_path)
    model, config = f"{stem}.onnx", f"{stem}.onnx.json"
    if not rev or model not in hashes or config not in hashes:
        return fail(f"{voice} is not in models.lock, so it cannot be installed")
    last = [-1]

    def progress(got, total):
        pct = min(99, got * 100 // total)
        if pct != last[0]:
            last[0] = pct
            say(f"progress {pct}")

    try:
        # The small config first: a model with no config cannot be loaded,
        # and the model is what makes the file "present".
        download(url_for(voice, rev, ".json"), folder / config, hashes[config],
                 opener=opener)
        download(url_for(voice, rev), folder / model, hashes[model], progress,
                 opener=opener)
    except Exception as e:  # noqa: BLE001 -- reported, not raised
        return fail(str(e) or type(e).__name__)
    say("progress 100")
    say("done")
    return 0


def remove(voice: str, folder: Path | None = None) -> int:
    if not check_name(voice):
        return fail("that is not the name of a Piper voice")
    if voice == DEFAULT_VOICE:
        return fail("the default voice stays, so there is always one to fall back on")
    if is_supertonic(voice):
        # One model for all ten: there is no removing one of them.
        import shutil
        shutil.rmtree(folder / SUPERTONIC_MODEL if folder else supertonic_dir(),
                      ignore_errors=True)
        say("done")
        return 0
    folder = folder or piper_voices()
    stem = voice_stem(voice)
    for name in (f"{stem}.onnx", f"{stem}.onnx.json"):
        (folder / name).unlink(missing_ok=True)
    say("done")
    return 0


def clip_for(voice: str, clips: Path | None = None) -> Path | None:
    """The recording of `voice`, or None when there is none to play."""
    if not check_name(voice):
        return None
    path = (clips or CLIPS) / f"{voice}.ogg"
    try:
        ok = path.is_file() and 0 < path.stat().st_size <= CLIP_MAX_BYTES
    except OSError:
        return None
    return path if ok else None


def decode_clip(path: Path) -> bytes:
    """`path` as 16-bit mono PCM at CLIP_RATE.

    PyAV reads it, which every install has: faster-whisper needs it to read
    audio at all. Imported here, as every heavy import in the daemon is.
    """
    import av
    pcm = bytearray()
    with av.open(str(path)) as box:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=CLIP_RATE)
        for frame in box.decode(audio=0):
            for out in resampler.resample(frame):
                pcm += bytes(out.planes[0])[:out.samples * 2]
        for out in resampler.resample(None):
            pcm += bytes(out.planes[0])[:out.samples * 2]
    return bytes(pcm)


def play_clip(path: Path) -> None:
    """Play a recording through the default output, as Speaker does."""
    pcm = decode_clip(path)
    import sounddevice as sd
    # A twentieth of a second at a time: a blocking write of the whole clip
    # could not be interrupted.
    step = CLIP_RATE // 20 * 2
    with sd.RawOutputStream(samplerate=CLIP_RATE, channels=1, dtype="int16") as out:
        for at in range(0, len(pcm), step):
            out.write(pcm[at:at + step])


def sample(voice: str, speed: int = 100, clips: Path | None = None,
           play=None) -> int:
    """Read SAMPLE in `voice`, or play its recording when it is not on disk.

    Never a substitute: hearing a different voice than the one asked about
    would be a preview that lies. The recording is `voice` itself, a few
    seconds of it at its normal speed, so `speed` does not apply to it.
    """
    if not check_name(voice):
        return fail("that is not the name of a Piper voice")
    if is_supertonic(voice):
        here = supertonic_present(supertonic_dir())
    else:
        here = (piper_voices() / f"{voice_stem(voice)}.onnx").exists()
    if not here:
        clip = clip_for(voice, clips)
        if clip is None:
            return fail(f"{voice} is not downloaded")
        say("recording")
        try:
            (play or play_clip)(clip)
        except Exception as e:  # noqa: BLE001 -- reported, not raised
            return fail(f"the recording of {voice} could not be played: "
                        f"{str(e) or type(e).__name__}")
        say("done")
        return 0
    if is_supertonic(voice):
        import supertonic
        if not supertonic.runnable():
            return fail("sherpa-onnx is not installed, so this voice cannot play")
    from runtime import Speaker, speed_pct
    sp = Speaker(voice)
    sp.speed = speed_pct(speed)
    say("playing")
    sp.say(SAMPLE)
    say("done")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("fetch", "sample", "remove"):
        print("usage: agentvoice voice fetch|sample|remove <voice> [speed]",
              file=sys.stderr)
        return 2
    cmd, voice = argv[0], argv[1]
    if cmd == "fetch":
        return fetch(voice)
    if cmd == "remove":
        return remove(voice)
    speed = int(argv[2]) if len(argv) > 2 and argv[2].isdigit() else 100
    return sample(voice, speed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
