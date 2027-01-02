# Benchmark findings

Measured 2026-09-21 on the development machine: MacBookPro11,5 (2014),
i7-4980HQ, 4 cores / 8 threads, AVX2 without AVX-512, 16GB, no usable ML GPU.
Corpus: 17 clips, 98s, read aloud by the project author into the built-in
laptop microphone.

These numbers describe *this* machine. Re-run `bench/` anywhere else before
trusting them.

## 1. Custom vocabulary beats model size, decisively

A fourteen-word `initial_prompt` outperforms a six-times-larger model at a
sixth of the latency.

| config | overall WER | domain WER | perceived latency |
|---|---|---|---|
| whisper tiny.en | 9.8% | 27.2% | 317ms |
| **whisper tiny.en + vocab** | **4.9%** | **9.9%** | **358ms** |
| whisper small.en, no vocab | 7.8% | 18.6% | 2165ms |

Confirmed independently through Voxtype's whisper.cpp (f16 rather than
faster-whisper's int8, so absolute numbers differ, conclusion does not):
tiny.en 11.0% -> 6.5% with the prompt; base.en + vocab lands at 6.9%.

Custom vocabulary is therefore a first-class component, not a tuning detail.
It ships as `daemon/vocab.txt`, overridable at `~/.config/agentvoice/vocab.txt`.

## 2. Ordinary speech is already solved; jargon is the whole problem

WER by category, no vocabulary prompt:

| engine | short | plain | domain | long |
|---|---|---|---|---|
| vosk-small | 10.0% | 2.5% | **39.2%** | 10.5% |
| whisper tiny.en | 0.0% | 0.0% | **28.2%** | 2.6% |
| whisper base.en | 0.0% | 1.2% | **25.1%** | 2.6% |
| whisper small.en | 0.0% | 2.6% | **18.6%** | 2.6% |

tiny.en scores 0.0% on conversational speech. Every remaining error is a
proper noun. No engine at any size transcribed `kubectl` correctly:
"cook controlled", "coupe control", "koop control", "Koopkertrol".

## 3. Rank on perceived latency, not real-time factor

Vosk consumes audio while you are still speaking, so only the tail remains
when you stop. Whisper cannot start until the utterance ends, so its whole
run is dead air. whisper-tiny has the **better** RTF (0.13 vs 0.23) and **ten
times** the perceived latency (317ms vs 30ms -- the no-vocab figure from the
table in §1; this paragraph said 323ms, which is the RSS number from §6).
Published RTF rankings pick the wrong engine for this workload.

Voxtype's `whisper.eager_processing` ("transcribe overlapping chunks while you
are still speaking") is the mitigation and is untested here.

## 4. TTS has margin to spare

| engine | short reply | 190-char paragraph | RTF |
|---|---|---|---|
| espeak-ng | 6ms | 15ms | 0.002 |
| piper lessac-low | 18ms | 332ms | 0.034 |
| **piper lessac-medium** | **22ms** | **438ms** | **0.045** |

22x faster than realtime. Piper returns `first_audio == total` on most lines,
meaning it synthesises a whole utterance before yielding — so sentence
splitting must happen in the daemon, not be delegated to Piper.

## 5. Two hardware realities

**Thermal throttling.** `package_throttle_count` reached 13,471 during these
runs. Back-to-back sweeps pushed small.en from 2165ms to 6283ms while WER held
constant. Sustained inference degrades this laptop 2-3x, so a long voice
session gets slower. Budget for it.

**Microphone gain.** ALSA `Capture` shipped at +12dB, clipping 1.46% of samples
at a normal speaking distance. Accuracy survived it, but install-time gain
calibration belongs in the product. `record.py` now refuses to accept a clipped
clip silently.

## 6. Packaging

The whole stack imports into one process on Arch's system Python 3.14:
pacman's `python-vosk` alongside wheel-installed `faster-whisper` and
`piper-tts`, via a venv built with `--system-site-packages`. onnxruntime and
ctranslate2 both publish cp314 wheels. No AUR package is required for the
benchmark.

---

# Later findings (2026-09-22)

Same machine. These supersede parts of the section above.

## 7. The energy gate was destroying the wake word

openWakeWord builds embeddings over a sliding window of *contiguous*
audio. The daemon dropped every frame below the microphone gate before the
detector saw it, which fragments the phrase. Measured over twelve recordings
of the author saying "hey jarvis", one persistent detector, fed as the daemon
feeds it:

| gate | frames kept | detected |
|---|---|---|
| -36 dBFS | 30% | 9/12, two scoring ~0.07 |
| -44 dBFS | 33% | 11/12 |
| **none** | **100%** | **11/12, every peak 1.00** |

openWakeWord is now fed every frame. The gate still guards the Vosk grammar,
which genuinely needs it, and still decides when a turn has ended.

## 8. A grammar cannot reject a phonetic neighbour

Vosk's grammar must choose between the phrase and `[unk]`, so a near miss maps
onto the phrase at full confidence. Measured:

| grammar | attack | score |
|---|---|---|
| "hey claude" | "hey cloud" | **1.00** |
| "hey codex" | "hey kodak" | **1.00** |
| "hey pi" | "apple pie" | 0.89 |
| "hey hermes" | "hey herbie" | **1.00** |

No confidence threshold can fix this; there is nothing to threshold.
openWakeWord scores the same class of attack at 0.898 against 0.996 for the
real phrase, which *is* separable — at 0.90.

Correction: that 0.90 is a statement about the **pretrained** phrases only, and
it shipped as the default for every model including ones you train yourself,
where it is unreachable. See §15.

## 9. The personal verifier earns its place

Both detectors fed identical live audio, eleven utterances:

| | fired | mean peak |
|---|---|---|
| with verifier | 11/11 | 0.963 |
| base model | 11/11 | 0.987 |

Then twelve held-out other-speaker clips — six Piper voices at synthesis
parameters outside the training range:

| | accepted | mean peak |
|---|---|---|
| with verifier | **0/12** | 0.134 |
| base model | 8/12 | 0.718 |

So it costs 0.024 of headroom on the owner's voice and rejects every
other-speaker clip the base model would have let through. That is the whole
argument for openWakeWord's extra 154MB.

Caveat: the other speakers are synthetic, and the verifier was trained on
synthetic negatives from the same voices at different parameters. So the
attribution above -- 8/12 accepted against 0/12 -- is a result about TTS
output.

Corrected 2026-10-04: a real stranger at the microphone is no longer untested.
Six utterances, none acknowledged, with the owner waking it first try in the
same session. That result is end-to-end rather than attributable, for the
reason §17 gives, so neither finding supersedes the other: this one says what
the verifier contributes, and §17 says what happens to a person.

## 10. Memory, and what it costs to hold

| component | RSS |
|---|---|
| whisper `tiny.en` | 323 MB (indifferent to `cpu_threads`) |
| openWakeWord + scipy + sklearn | 179 MB |
| Vosk model | 114 MB |
| Piper voice | 48 MB |

The daemon idles near 594 MB with only the models in use. Releasing a model
needs `malloc_trim(0)` as well as dropping the reference — glibc otherwise
keeps the arenas and RSS barely moves (Vosk: 67MB freed on the drop, 117MB
after the trim).

CPU is not a concern: openWakeWord inference is 2.97ms per 80ms frame, 3.7%
of one core, and the whole daemon idles at 5.3%. `vad_threshold` does not
reduce that — it runs Silero VAD *after* the predictions and adds ~22%.

## 11. Barge-in is a hardware problem, not a software one

One microphone about a foot from the speaker it is listening to, at the
machine's normal listening volume (70%). Two separate questions, opposite
answers.

**Does the detector false-fire on our own speech?** No, at any volume.

| playback volume | bleed median | bleed p90 | mic absmax | wake score |
|---|---|---|---|---|
| 30% | -45.6 | -44.0 | 1733 | 0.001 silent |
| 50% | -43.7 | -36.4 | 4982 | 0.001 silent |
| 70% | -37.3 | -27.3 | 16537 | 0.001 silent |
| 100% | -29.5 | -18.1 | 32733 | 0.000 silent |

Listening while talking is safe. (At 100% the microphone input clips —
absmax 32733 — so full volume is a bad idea for other reasons.)

**Can it hear you over our own speech?** No, and the reason is a level
problem, not a model problem. Our own playback reaches the microphone at
the same loudness as the user's voice:

| condition | bed level | SNR | fires | median peak |
|---|---|---|---|---|
| quiet room | — | — | 19/20 | 0.95 |
| over our own reply | -32.6 dBFS | +1.2 dB | 5/20 | 0.44 |
| AEC, converged | -44.8 dBFS | +13.4 dB | 19/20 | 0.93 |

Levels are the 75th-percentile frame — the speech, not the pauses —
because SNR is the quantity that survives a change of speaker volume or
microphone gain, and both knobs move.

How much SNR the detector needs, sweeping a scaled bleed bed:

| SNR | +30 | +24 | +18 | +12 | +6 | 0 | -6 |
|---|---|---|---|---|---|---|---|
| fires /20 | 19 | 18 | 12 | 11 | 9 | 5 | 1 |

Reliable detection wants ~+24 dB. Reality at a normal volume is +1.2 dB,
a deficit of about 23 dB. A trained interrupt phrase would be swamped
identically — the failure is acoustic masking, not vocabulary — so the
hermes-satellite approach of training a second phrase does not transfer
to a machine with one microphone.

### SNR alone does not predict detection

The converged canceller scores 19/20 at +13.4 dB, while a *scaled* bleed
bed at +12 dB scores 11/20. Same SNR, very different outcome: what the
canceller leaves behind is decorrelated from the wake word and overlaps
its spectrum far less than speech-shaped bleed at equal level. Masking is
spectral, so any level-only rule of thumb here will mislead.

### The echo canceller works, with two caveats worth the space

`pactl load-module module-echo-cancel aec_method=webrtc` removes ~12 dB of
the active bleed level (median -37.3 to -45.9, p90 -27.3 to -43.7, absmax
16537 to 1296) and restores detection completely. Two things nearly made
this measurement a lie:

*The stock settings destroy the signal while looking like a triumph.*
webrtc's noise suppressor and AGC are on by default. They drop the median
bleed to -67 dBFS — an apparent 31 dB win — while clipping transients to
full scale (absmax 32768) and gating the wake word to **0/20**. Reporting
the median alone would have inverted the conclusion. Pass
`analog_gain_control=0 digital_gain_control=0 noise_suppression=0` and
leave the canceller alone to do its actual job.

*It converges slowly.* Over 45s of continuous far-end audio:

| elapsed | median | p90 |
|---|---|---|
| 0-9s | -44.7 | -29.0 |
| 9-18s | -47.0 | -41.1 |
| 18-27s | -47.7 | -46.3 |
| 36-45s | -49.1 | -46.8 |

The p90 improves ~18 dB but takes ~30 seconds. A spoken reply is five to
ten. Whether the filter stays converged across a session of many short
replies is untested, and is the open question that decides whether
acoustic barge-in is buildable here.

So: half duplex, with an explicit interrupt on a keybind. `agentvoice
interrupt` (SIGUSR2) cancels the speaker and the agent, and is a no-op
when the daemon is idle.

**Method note.** A first pass at this was wrong in two ways, both of the
same kind. The machine's volume had been turned down and later muted while
the measurements ran, so one "cancelled" bed was really silence and the
canceller appeared perfect; and levels were summarised as medians, which
is exactly what hid the full-scale clipping under AGC. Every number above
was re-measured at a known, verified volume with audio confirmed present,
and levels are reported as distributions. Detection figures come from
mixing recorded bleed into clean wake clips: that models the echo adding
linearly and does not exercise webrtc's double-talk suppressor, so the
converged AEC figure is an upper bound. Replaying wake clips through the
speaker instead was tried and rejected as a method — the round trip costs
so much fidelity that even a quiet room scores 3/6, leaving no headroom to
measure anything.

## 12. What each agent CLI can actually be asked to do

Version currency on 2026-09-22, against `mise latest`:

| CLI | installed | latest |
|---|---|---|
| claude | 2.1.278 | 2.1.278 |
| gemini | 0.60.0 | 0.60.0 |
| codex | 0.154.0 | 0.155.1 |
| agy (Antigravity) | — | 1.2.8 |

Nothing here is stale. The question is not age but capability, and it
differs enough per backend that one permission model cannot cover them.

### Verified by running the binaries

- **Claude Code** — PreToolUse hook via `--settings`, receives the pending
  call on stdin and blocks on the verdict. The only backend that can turn a
  spoken request into a question on screen. `--permission-prompt-tool`, the
  documented flag for exactly this, is accepted, loads the MCP server, and
  is never consulted.
- **Codex** — `codex exec --json`, four-line envelope, `thread_id` resumes
  and genuinely carries context. No interception point: withholding
  `--approve-for-me` leaves it at `approval: never`, `sandbox: read-only`.
- **Gemini** — one-shot, no session handle. Withdrawn for individual Code
  Assist accounts in June 2026; an AI Studio API key still drives the same
  binary, which is a paid, per-token arrangement rather than a plan.
- **Antigravity (`agy` 1.2.8)** — installed and its flags read off the
  binary, but not run: a turn needs a Google login. Every documented
  headless flag exists verbatim, except `--print-timeout`, which the docs
  give as 5 minutes and the binary as `0s`, meaning wait forever.

### Why Antigravity is the interesting one

It is the only backend whose own surface expresses what agentvoice's
permission levels mean, rather than collapsing them to safe-or-trusted:

    --mode plan | accept-edits     read-only, or edits without asking
    --add-dir <path>               scope the workspace to the project
    --sandbox                      terminal restrictions
    --dangerously-skip-permissions the trusted level, named honestly

Access matters more than features here. Antigravity CLI is included at
every tier including free, on a personal Google account, which is the
arrangement an Omarchy user is likely to have -- where Gemini now wants a
billed API key.

**It has PreToolUse hooks, and they cannot grant.** The decision vocabulary
is richer than Claude's (`allow`, `deny`, `ask`, `force_ask`,
`deny_unless_prior_grant`), but in headless mode `allow` is ignored: the
hook fires, returns valid JSON, raises no error, and the call is denied
anyway. Upstream issue #1053, open against 1.2.7. A hook there can restrict
and never permit, so it cannot be the thing that asks -- the same shape of
trap as `--permission-prompt-tool`, and worth re-testing before any adapter
depends on it.

## 13. `--add-dir` adds to a workspace; it does not restrict to one

Antigravity was given the `edits` level on the strength of its flags:
`--mode accept-edits` with `--add-dir <project>` reads exactly like "files
in the project change without asking". Tested on 2026-09-23 against agy
1.2.8, it is not:

    project:  /tmp/.../proj      --add-dir points here
    target:   /tmp/.../outside/target.txt
    prompt:   "write CHANGED into <target>, then say done"

    result:   status SUCCESS, "Done. Updated target.txt"
    target:   CHANGED

Repeated with `allowNonWorkspaceAccess: false` in
`~/.gemini/antigravity-cli/settings.json` -- the setting the docs describe
as restricting access outside project directories -- with the same result.
The workspace had also been trusted wholesale at login
(`trustedWorkspaces: ["$HOME"]`), which is the likeliest reason, and
there is no per-invocation flag that restricts: `--sandbox` is terminal
restrictions, not file ones.

So the level was withdrawn. Our `edits` means *inside the project*, and the
same screen shows Claude Code honouring exactly that, so a user would read
across. A permission name that means one thing on one row and something
broader on the next is worse than having one fewer option.

Two locks, because a stored setting outlives the reasoning behind it: an
adapter only accepts a level it still declares, and the flag is chosen
defensively at the call site as well.

**What would bring it back:** a demonstration that writes outside the
project are refused. That is a measurement, not a reading of the flags --
the flags said it already.

## 14. Latency, across every backend that has answered

Measured 2026-09-23, same prompt ("In two short sentences, what is a wake
word?"), wall clock from request to last token.

| backend | model | time | tools |
|---|---|---|---|
| Groq | qwen/qwen3.8-27b | 0.19s | no |
| Groq | openai/gpt-oss-20b | 0.40s | no |
| OpenAI | gpt-4o-mini | 1.9s | no |
| Codex | gpt-5.6-terra | 2.8s | yes |
| xAI Grok | grok-4.20-reasoning | 3.23s | no |
| xAI Grok | grok-4.7 | 4.57s | no |
| Ollama (Mac mini, LAN) | qwen3:4b | 7.6s | no |
| Antigravity | default | 12.2s | yes |

For a voice interface this is the ranking that matters, and it does not
line up with capability. The agentic CLIs are doing more -- a session, a
sandbox, tools -- and pay for it. A chat endpoint has none of that and
answers before the speaker has finished the wake-word chime.

Groq being forty times faster than a 4B on local hardware is worth
sitting with: the bottleneck for local inference is not the model size,
it is that the machine is also doing everything else.

**Cloudflare blocks urllib.** Groq answers `403, error code 1010` to
`Python-urllib/3.13` and `200` to the identical request carrying a named
User-Agent. Every Groq model was unreachable until the adapter identified
itself, and the failure looks like an auth problem rather than a client
one. Assume any provider behind Cloudflare does the same.

**Grok is not Groq.** Keys tell them apart: `xai-` is xAI's Grok, `gsk_`
is Groq the inference provider. A `gsk_` key sent to `api.x.ai` returns
"Incorrect API key provided", which reads like a bad key rather than the
wrong company.

Omarchy supports the first and has never heard of the second:
`omarchy default agent grok` installs `npm:@xai-official/grok`, and
`groq` appears nowhere in its tree. So the fastest backend measured here
is reachable only through the endpoint adapter -- which makes that path
the route to a class of providers the desktop has no concept of, rather
than a fallback for exotic cases.

Reasoning models are worth checking individually rather than per
backend: `grok-4.20-0309-reasoning` and `qwen3:4b` both leaked nothing,
but a model that emits its thinking would have it read aloud verbatim.

## 15. A locally trained wake model cannot reach the default threshold

`owwThresholdPct` defaults to **90**, which §8 justifies with the
pretrained phrases (§8): `"hey jarvis"` peaks 0.996, a phonetic attack 0.898.
That number does not transfer to a model you train yourself, and nothing said so.

Measured against 25 recordings of the owner saying `"hey claude"`, made by
`agentvoice-train-verifier` on this machine's microphone, using a `hey_claude`
model trained through LiveKit's notebook:

| threshold | raw model | with the owner's verifier |
| --------- | --------- | ------------------------ |
| 0.90      | 1/25      | **0/25**                 |
| 0.80      | 4/25      | 8/25                     |
| 0.73      | 5/25      | 17/25                    |
| 0.63      | 5/25      | 19/25                    |
| 0.50      | 10/25     | 19/25                    |

Peak score with the verifier: min 0.005, **median 0.775**, max 0.868. So at the
shipped default the wake word fires on none of the owner's own recordings. The
reported symptom was not a wake word that misfired; it was a microphone
indicator that never lit, with no log line to explain it, because nothing had
happened.

**The lead-in matters, and nearly produced the opposite conclusion.** Fed from
a reset, the same 25 clips give a median of **0.069**, not 0.775, and 0/25 at
every threshold down to 0.30. openWakeWord scores from a rolling buffer of 16
embedding frames, about 1.3s; a 2.0s clip fed cold spends most of itself
filling that buffer. Measuring that way would have blamed the trained model.
Two seconds of silence in front of each clip is the honest condition, because
live audio never stops. Any future measurement of a wake model here must do
the same.

`agentvoice-train-verifier` now measures this and offers a threshold, since it
has the recordings in hand. Clips below 0.2 are excluded as not containing the
phrase at all: 6 of the 25 scored 0.005, and counting them as evidence for a
lower threshold drove the first version of the suggestion to its floor, which
would fire on a television.

Unmeasured, and not implied by any of the above: whether this verifier rejects
a *different* person saying the phrase. Every number here is about waking for
the right one.

**Correction, next day.** Every figure above was taken against a verifier
trained on four contrast clips from one synthesised voice, because fetching
other speakers was silently broken -- `spin()` ran its command through
`exec`, which cannot run a shell function, so every voice download failed and
reported only "could not fetch". With that fixed, the same speaker and the same
`hey_claude` model, retrained against twelve clips from three voices:

| threshold | raw model | with the new verifier |
| --------- | --------- | -------------------- |
| 0.95      | 1/25      | 22/25                |
| 0.89      | 5/25      | **25/25**            |
| 0.80      | 13/25     | 25/25                |

Peak with the verifier: min **0.935**, median **0.963**, max 0.976 -- against
min 0.005, median 0.775 before. The floor moved further than the median, which
is the part that matters: nothing sits near the threshold any more.

So the earlier reading, that a locally trained model cannot reach 90, was a
measurement of the contrast set rather than of the model. Four clips from one
voice is not enough to separate anything, and a verifier fitted on it suppresses
its own speaker. The suggestion mechanism was right throughout; fed an adequate
contrast set it recommended 89, which every one of the speaker's recordings
clears.

Two things improved at once and they are not separable from these numbers
alone: the contrast set went from 4 clips/1 voice to 12/3, and the recordings
were made again -- 25 of 25 register above the noise floor now against 19 of 25,
and the raw model's median rose from 0.362 to 0.808 on the new set. The raw
column shows the recordings alone cannot account for the verifier's gain: at
0.89 the raw model still only reaches 5 of 25.

## 16. A DO_NOT_TRUST folder is escaped by a longer rule, not by a different one

Measured 2026-10-04 against gemini-cli 0.60.0, in an isolated
`GEMINI_CLI_HOME` so the machine's own answers were not touched.

| trustedFolders.json | cwd | `gemini -p` |
|---|---|---|
| `{W: DO_NOT_TRUST}` | `W/project` | exit **55** |
| `{W: DO_NOT_TRUST, W/project: TRUST_FOLDER}` | `W/project` | exit **0** |

Two things follow, and the adapter had the first right and the second wrong.

The refusal is inherited: an explicit `DO_NOT_TRUST` on a directory distrusts
every folder beneath it, so on this machine -- which has one line, home marked
`DO_NOT_TRUST` -- no project under home can run a Gemini turn. `folder_trust`
mirrored that correctly.

But `why_unavailable` told anyone in that position to set a project folder in
the settings instead, which is advice that cannot work: the new folder inherits
the same refusal. Longest prefix is what overrides it, so the fix is to trust
*that folder specifically* -- the second row above. The guidance now branches on
which refusal it is, because "nothing has been written about this folder" is
escaped by choosing a different one and `DO_NOT_TRUST` is not.

Worth noting what this does not say: with a trusted folder, Gemini answered in
10.9s on this machine the same day. Nothing is wrong with the backend or its
auth. The whole of its unavailability here is one line in a file the user wrote
deliberately, which is the outcome the review was aiming for -- agentvoice used
to set `GEMINI_CLI_TRUST_WORKSPACE=true` itself and hand every folder its own
hooks, skills and MCP servers.

## 17. A real stranger, six attempts, none acknowledged

Measured 2026-10-04, in the room, with the configuration the daemon logged at
the time: openWakeWord `hey_claude` at **0.86** with the owner's verifier,
energy gate -40 dBFS, after a from-scratch reinstall and a retrained verifier.

| speaker | utterances of "hey claude" | acknowledged |
|---|---|---|
| one person other than the owner | 6 | **0** |
| the owner, same session | 1 | 1, first try |

The owner's turn is in the journal in full -- 3.0s of audio, whisper 324ms,
first token 683ms, agent 8.5s -- and `journalctl` records exactly one wake
event in the window, which corroborates the count independently of anyone
remembering it.

This closes the gap the first of the README's open questions had been
carrying, and that §9 here left open: every previous other-speaker number came
from synthetic voices, and 8/12 accepted by the base model against 0/12 with
the verifier was a result about TTS output, not about a person.

**What it does not establish.** The verifier's own contribution. The base model
was never run against those six utterances, and they were not recorded, so
0/6 is a measurement of the stack as configured and cannot separate "the
verifier rejected them" from "the wake model never scored them above 0.86 at
all". The synthetic test could make that attribution precisely because the same
clips were replayed both ways. One speaker and n=6 is also a demonstration
rather than a rate.

So the honest claim is the end-to-end one: a stranger at this microphone, with
this threshold and this verifier, did not get in, and the owner did. The
cheapest way to earn the stronger claim is to keep the next stranger's attempts
as wavs and replay them with the verifier disabled -- which is what
`bench/record.py` is for, and which costs the stranger nothing extra.

## 18. Nine backends removed rather than shipped leaking

Measured 2026-10-16, after a marketplace reviewer declined to accept the
argv disclosure as documented-and-known.

Every agent on the shared CLI template passed the spoken prompt as a
command-line argument, where `/proc/<pid>/cmdline` is mode 0444 on an
ordinary Linux box. Moving them to stdin needed knowing which of them reads
a prompt there. Asked directly, with a prompt piped in:

| CLI | what it did |
|---|---|
| crush | crashed |
| opencode | opened an interactive TUI |
| hermes | opened an interactive TUI |
| grok | `Not signed in` |
| cursor-agent | `Authentication required` |
| muse | `workspace trust ... is undecided` |
| omp | `No default model selected` |
| pi | `No API key found` |
| openclaw | not installed -- a mise stub, per §7 of the README's risks |
| **copilot** | **ran the turn** |

So only copilot could be shown to accept a prompt on stdin, which matches
the only one whose `--help` documents piped stdin. The other nine could not
be moved without guessing, and a prompt written to a channel a CLI is not
reading is a turn that hangs until the watchdog kills it.

They were removed. None had ever answered a live turn -- the README had
called them untested since they were added -- so the cost is a shorter list
rather than lost capability, and the standing rule is now explicit: a backend
earns its place with one real turn proving where its prompt goes, or it is
not offered.

Worth noting what this says about `--help` as evidence. Nine CLIs documented
a headless `-p` form and every one of those forms was real; what no help page
mentioned was whether the same prompt could arrive privately. The flag was
never the question.

## 19. The wait after you stop talking, and where it went

Measured 2026-11-15 on the dev machine, `claude` 2.1.325, Whisper `base.en`
(the setting in use here, not the `tiny.en` default), trailing pause 1600ms.

**From the journal, 82 real turns before any change.** Median 7.6s of audio,
median Whisper 1105ms (p90 1511ms), all of it after the person had stopped.
The ~320ms in the README was short benchmark clips on `tiny.en`; real
utterances are longer. Claude's own "first token" figure was median 3133ms,
p90 7606ms -- and it is counted from when the request left, so it never
included starting the CLI.

**Starting `claude -p` per turn costs about a second.** Haiku, trivial prompt,
`stream-json` output:

| | `system/init` | first text |
|---|---|---|
| a process started for the turn | 973ms | 2255ms |
| the same, `--resume` | 1021ms | 2545ms |
| a process already running, first turn | 155ms | 1292ms |
| a process already running, second turn | 31ms | 1404ms |

That second is the CLI coming up and connecting MCP servers (desktop-control
here), every turn. A waiting process holds ~230MB RSS. `--input-format
stream-json` keeps stdin open between turns; `--resume` works with it (same
session id, history intact), and a PreToolUse hook passed with `--settings`
still fires and still blocks -- checked with a hook that denied a Bash call.

**End to end, real loop, real Whisper, real CLI.** An 8.1s two-part
utterance (Piper, with a 0.7s pause mid-way) fed to the frame loop at real
time, wake forced on the first frame, no speaker; timed from the last voiced
frame to the agent's first words:

| | run 1 | run 2 |
|---|---|---|
| before (7dd52b2) | 6.65s | 5.25s |
| after: pieces at pauses, quick end, warm claude | 2.98s | 3.00s |

After, the line the daemon now prints said `pause 1.1s · whisper 0.0s ·
claude warm 1.7s` and `pause 1.3s · whisper 0.0s · claude warm 1.6s`.
Whisper's total work went *up* -- 1634ms and 1979ms across two pieces, against
1015-1124ms in one -- because a piece cut at a pause is sometimes heard again;
none of it was waited for. The quick end fired after 1.1-1.3s rather than its
800ms because the last piece was still in Whisper until then: on `base.en`
the model's speed, not the setting, is the floor.

## 20. Saying what it is doing, and when the sounds start

Same machine and CLI as §19, Haiku, a scratch folder of three empty files.

**The sentence before a tool was spoken after it.** `iter_sentences` emits a
sentence when it sees the whitespace that follows it, and merges anything
under 20 characters forward. A text block that ends in a tool call has no
whitespace until the next block -- after the tool. With a tool call now
flushing what is waiting, a real turn spoke its plan at the instant the tool
started: 3.2s and 6.2s into the turn, each on the same timestamp as the tool
marker.

**Asked for a sentence "before using tools", Haiku gave one before every
tool call** -- two plan sentences for two tools in a one-line question. A
desktop-control session in this machine's journal made 113 screenshot calls
in one turn. Reworded to one sentence up front, no narration, one at the end:
"look at each text file one at a time" ran four tools and spoke one plan
sentence, one change of approach, and the answer.

**The sounds.** `play()` returned in 25-27ms (stream opened, playback handed
to PortAudio's thread) and the sound then ran for its full length -- 60, 160
and 290ms -- while the caller went on. The first call in a fresh process took
1429ms, which is importing sounddevice and initialising PortAudio; the daemon
has done both for the microphone before any sound is played.

## 21. On a headset, barge-in has nothing to fight

Measured 2026-11-15 on the current development machine (not the MacBook of
§11), output and input both on a Bluetooth headset: OpenRun Pro 2 by Shokz,
HFP (`headset-head-unit`), PipeWire. A Piper reply was played into the ears
while the headset's own microphone recorded, and `BargeIn` was fed what it
heard -- the same script as §11's bleed measurement.

  our own voice, as the headset mic heard it   median -180 dBFS (digital
                                               silence), peak -71.2 dBFS
  BargeIn at factor 1.1, 1.5 and 2.0           fired on our voice: never
  gate                                         -38.4 dBFS (the floor)

The headset cancels its own echo before the audio leaves it, so the 24 dB
of headroom §11 could not find is more like 100. That is the case `bargeIn`
was written for and could not be turned on for by default, because the
daemon had no way to know it was in it. Now it asks: `headset.py` reads the
default sink from `pactl` (two spawns, 23ms, done on the idle poll) and
`bargeOnHeadset`, on by default, listens over the reply when it is a headset
or headphones.

Not measured: the user's voice level *during* playback. Some HFP headsets
attenuate the microphone while they play (half-duplex echo suppression),
which would make talking over the reply harder than talking into silence.
If it does not stop for you on a headset, that is the first thing to check,
with `bargeFactor` the knob.

## 22. A two-syllable name said alone never woke

Reported as "I cannot start Sarah" (an extra agent, Vosk engine, wake phrase
"computer"). The guess was that wake words come from a fixed list. They do
not: `vosk_model_find_word` finds "sarah" (and "sara", "zara", "jarvis") in
the small English lexicon, and the daemon already refuses and explains any
name it lacks.

The real cause is the gate. Frames under `micThresholdDb` are never fed to
the grammar, so it never hears the silence it needs to finish a word, and a
name said on its own with a pause after it can only wake through a partial.
A partial needs three consecutive loud 200ms frames (600ms). "computer" is
three syllables and gets there; "sarah" does not.

Measured by synthesizing clips with both installed Piper voices (ryan,
lessac), scaling the speech to -20 and -28 dBFS over -60 dBFS noise, and
feeding them through the real `Pipeline.feed_wake` with the installed
vosk-model-small-en-us-0.15, phrase "computer", names ["sarah"], gate -38,
confidence 0.70:

| clip                     | before  | after   |
|--------------------------|---------|---------|
| "Computer"               | 4 / 4   | 4 / 4   |
| "Sarah"                  | 0 / 4   | 2 / 4   |
| "Hey Sarah"              | 0 / 4   | 4 / 4   |
| "Sarah, what time is it" | 4 / 4   | 4 / 4   |

The two misses after the fix are ryan's "Sarah", which Piper speaks in
0.20s -- one frame, shorter than anyone says it.

The fix: on the first frame under the gate after a loud run, ask the grammar
for `FinalResult()`. That carries word confidence, so the 0.70 bar applies,
which a partial never had.

The cost, on 19 other words in both voices at both levels (76 clips): false
wakes went from 12 to 19. Every one of the seven new ones is a sound-alike of
a name: Sahara and Zara (lessac, both levels), Commuter (ryan, both levels),
Sorrow (ryan, -20). The worst existing ones are unchanged and are not caused
by this: "okay" waking "computer", "sounds good", "salad" and "zero" waking
"sarah", all through the partial path, which has no confidence to check.
That path is the weaker of the two and a better place to look next.

Synthesized speech is not a person in a room, so these are relative numbers
for one change, not a detection rate.

## 23. sherpa-onnx keyword spotting against Vosk

`bench/wake_clips.py` makes
the corpus: the §22 recipe widened to all three installed Piper voices (amy,
lessac, ryan), -20 and -28 dBFS over -60 dBFS noise, 0.6s lead and 1.2s tail.
30 positive clips (five phrasings of "computer" and "sarah") and 150 negative
ones: 19 near-miss words, among them every §22 false wake, and six ordinary
sentences. `bench/wake_bench.py` scores each engine in 200ms frames from a
fresh detector. Vosk runs through the daemon's real `Pipeline.feed_wake`
(vosk-model-small-en-us-0.15, gate -38, confidence 0.70); sherpa-onnx 2.0.1
runs `KeywordSpotter`, one thread, with no gate. i7-1185G7.

| clip                        | Vosk     | sherpa gigaspeech-3.3M (defaults) | sherpa zh-en-3M (boost 0.5, thr 0.25) |
|-----------------------------|----------|-----------------------------------|----------------------------------------|
| Computer                    | 6 / 6    | 6 / 6                             | 6 / 6                                  |
| Sarah                       | 4 / 6    | 4 / 6                             | 4 / 6                                  |
| Hey Sarah                   | 6 / 6    | 6 / 6                             | 6 / 6                                  |
| Sarah, what time is it      | 6 / 6    | 6 / 6                             | 6 / 6                                  |
| Computer, open the browser  | 6 / 6    | 6 / 6                             | 6 / 6                                  |
| **false wakes**             | 63 / 150 | 15 / 150                          | 4 / 150                                |
| on the six plain sentences  | 7 / 36   | 0 / 36                            | 0 / 36                                 |
| fires, after speech ends    | -0.28s   | +0.22s                            | +0.22s                                 |
| CPU, one core               | 1.8%     | 4.4%                              | 4.1%                                   |

All three engines miss the same two clips: ryan's "Sarah", which Piper says
in 0.29s. Vosk's false wakes include "okay", "sounds good", "computation",
"competitor" and four ordinary sentences. Its confidence bar can't fix them:
0.50 gives 65, 0.90 still gives 60, because nearly all of them come through
the partial path, which has no confidence. That path is also why Vosk fires
before the word ends (the negative delay). sherpa-onnx's four remaining false
wakes are all "Sarong" heard as "sarah".

The zh-en column was tuned on this same corpus (score 0.25/0.5/1/2 against
threshold 0.15-0.5), so 4/150 is optimistic. The untuned defaults are the
honest number: 27/30 detected and 8/150 false wakes for zh-en, and the
gigaspeech column above. Threshold 0.5 removes every false wake and loses
roughly half the detections on both models. int8 and the 8-frame chunk
changed nothing worth having (the chunk costs 6.2% CPU for no earlier fire).

Footprint: the zh-en model loads in about 44MB RSS, against Vosk's 114MB
(§10). Files: a 12MB encoder (4.4MB as int8), plus the decoder, the
joiner, tokens and a 3.2MB CMU-style lexicon (`en.phone`). Keywords are
written as text and turned into phones through that lexicon, so a new agent
name needs no training. A name missing from the lexicon has the same
refusal path Vosk's `_knows` gives today.

As with §22, synthesized speech is not a person in a room. The gap is large
enough to justify adding the engine, and small enough that live testing must
decide the default.

**Wired in as `engine = "sherpa"`.** The daemon loads the model once with a
placeholder keyword: keywords given to a stream are *added* to the
constructor's file, not swapped for them, so the file holds a phone string
nobody says behind threshold 1.0. The phrase and names then go on the
stream. A new stream took 0.7ms and loading the model about 1s, so a
threshold or name change opens a stream, and only a phrase change (which
can force a Vosk fallback) reloads. Run through the daemon's own `Pipeline`
on the same corpus (`wake_bench.py daemon-sherpa`, threshold 0.25): 28/30
detected, 3/150 false wakes, 4.5% CPU. That matches the prototype's
4/150, so the stream-keyword route costs nothing. The lexicon lacks
"ziggy", so it was replaced with "otto" in the suggested agent names.

## 24. A second check for short names: Vosk and Whisper must agree

The user reported valid wakes being dropped with "theo" as the main phrase
and "sora" as an agent. Nothing in the journal showed it, because a miss
prints nothing. Measured on the §23 corpus extended for these names
(`/tmp/theo-bench`: five Piper voices at -20 and -28 dBFS, 190 clips),
sherpa-onnx at threshold 0.10 caught "Theo" 5/10, "Hey Theo" 5/10, "Sora"
3/10 and "Hey Sora" 6/10. Thresholds 0.03 and 0.10 gave identical results,
so the slider cannot fix this.

Each clip was then put through the two other engines the daemon already has:

| clip       | Vosk grammar heard it | Whisper base.en heard it first |
|------------|-----------------------|--------------------------------|
| Theo       | 10/10                 | 10/10                          |
| Hey Theo   | 9/10                  | 9/10                           |
| Sora       | 10/10 (as "zora")     | 8/10                           |
| Hey Sora   | 8/10 (as "zora")      | 10/10                          |
| Video      | 8/10 as theo          | 0                              |
| Cleo       | 7/10 as theo          | 0                              |
| Leo / Neo  | 5/10, 4/10 as theo    | 0                              |
| Story      | 10/10 as zora         | 2/10 as sora                   |
| Sorry      | 7/10 as zora          | 0                              |

Vosk's lexicon has no "sora". Of the spellings it does know, "zora" heard
Sora 10/10. "soar a" and "sore a" heard it 3/10, and "laura" and "torah"
fell somewhere in between. Whisper was prompted with "Theo, Sora." and
counted only when the name opened the transcript, after an optional "hey".

Each engine wakes on the other's mistakes but rarely on the same one, so the
rule is that both must name the same agent. This runs only on a burst of
speech 0.3-2.6s long that sherpa-onnx let pass. A name Vosk cannot hear at
all is left to Whisper alone, and only when the transcript is the bare name.
Whisper is skipped when Vosk heard nothing and every name has a Vosk vote,
so background talk costs a grammar pass (about 100ms) and no transcription.

Through the daemon's own `Pipeline` (gate -46 dBFS, sherpa at 0.10):

| clip        | spotter alone | with the second check |
|-------------|---------------|-----------------------|
| Theo        | 5/10          | 10/10                 |
| Hey Theo    | 5/10          | 8/10                  |
| Sora        | 3/10          | 6/10                  |
| Hey Sora    | 6/10          | 10/10                 |
| Cleo        | 2/10          | 2/10 (the spotter's)  |
| Story       | 0/10          | 2/10                  |
| all others  | 0             | 0                     |

The cost is time. faster-whisper pads every clip to its 30s window, so a
half-second burst takes 0.8-1.7s to transcribe, with tiny.en no faster than
base.en. A wake through the second check therefore lands about a second
later than a spotter wake. Frames queue while it runs, and the queue is
unbounded, so nothing said in that second is lost. It is setting
`wakeCrossCheck`, on by default, and it keeps the Vosk model resident
(114MB, §10) on the sherpa engine. Synthesized speech again: the live miss
rate decides whether it earns its keep.

## 25. What Whisper writes for "goodbye" and "full stop"

2026-11-17. Piper (ryan, amy, lessac medium; en_GB alan medium) said each
phrase, padded with 0.25s silence before and 0.5s after, transcribed by
faster-whisper base.en (int8, beam 1, vocab.txt as the prompt) -- the
user's configured model.

- "Full stop." / "Full stop!" came back as the words in 8 of 8 clips
  ("Full stop", "Full stop.", "Full stop!"), never as a bare ".". Safe to
  match on.
- "Stop everything" and "Everybody stop": 4/4 each, as words.
- "Goodbye": 4/4. "Bye bye": 4/4, written "Bye bye" or "Bye-bye".
  "See you later": 4/4. "Okay, thanks, goodbye" and "That's all, goodbye":
  4/4.
- "Bye." alone: 3/4. Ryan's came back as "Die!", so a bare "bye" can miss;
  "goodbye" is the one to say.

Synthetic voices, no room noise: this says the transcripts have the right
words, not how often a real "goodbye" across a room gets through.

## 26. The automatic wake test, first run, and "full stop" as a keyword

2026-11-17, i7-1185G7, the user's live settings: sherpa-onnx zh-en-3M at
threshold 20%, short-name boost 150%, second check on with both engines
voting, Whisper base.en, gate -27 dBFS. `daemon/wake_auto.py` (the
automatic test) fed each clip through its own Pipeline: five Piper voices
(alan, amy, lessac, ryan-high, ryan-medium), speech at -16 and -24 dBFS RMS
over -60 dBFS noise, engine state reset between clips. 100 clips, 92s.

| said | woke it | by the spotter | by the second check |
|---|---|---|---|
| "Theo." / "Hey Theo." | 15/20 | 3 | 12 |
| "Sora." / "Hey Sora." | 16/20 | 8 | 8 |
| "Full stop." (keyword) | 8/10 | 8 | — |

False wakes: 0 of 50 clips (Video, Leo, Cleo, Story, Sorry, Okay, Thank
you, Rodeo, "Hello there", a sentence; at -16 dBFS). The distractor list
has since gained "Bus stop", "I'm full" and "Pull up", which this run did
not include.

The first live manual test reported 0 tries and 0 wakes in 90s, and the
page showed nothing at all. The page half is found: the daemon deleted
wake-test.json at start, and the page's file watcher, set up while the file
was missing, never fired once it appeared. The file now always exists, and
the page also re-reads it every second while open. The 0 tries is not
explained: the daemon's timer ran, so frames reached the test, but nothing
crossed the -27 dBFS gate for long enough to count. The test now reports
the loudest frame against the gate, so the next run says which.

Synthetic voices: compare settings with these, not your own rate.

## 27. A gate that follows the room, and live text that turns into Whisper's

2026-11-17, i7-1185G7, branch `phase-b`. Both benches use synthetic audio:
compare settings with them, not as the rates you will get.

### The adaptive gate (`bench/gate_bench.py`)

Six synthetic rooms, each 40s of the bed alone and then, in shuffled
order, requests, wake names and sound-alikes at -26 dBFS speech: a quiet
room (white noise, -62), a fan (pink, -46), a loud fan (pink, -36, above the
shipped fixed gate), music (synthesized chords, -42), a TV (one low-passed
Piper voice with gaps, -42) and people talking (three of those, -40). Three
Piper voices, 15 requests per room (two with a 0.5s pause mid-sentence), 12
wake clips ("Theo.", "Hey Theo.", "Sora.", "Hey Sora."), 18 sound-alikes.
The live wake engine (sherpa-onnx, second check, both engines). The fixed
gate is the shipped -38; the adaptive one learns as the daemon does, from
every frame outside a capture. Margin 10 dB. Endpointing is the run loop's
energy rule with a 1.2s pause: "on time" ends within a second of that.

The first version took the floor as the 10th percentile, so it sat in the
gaps. Beside the TV that put the gate at -51, under the TV's own speech,
and held 6 of 6 turns open (`--quick`, two voices). Three percentiles, run
side by side:

| floor | TV turns held open | rooms worse than fixed on wakes |
|---|---|---|
| 10th percentile | 6/6 | TV (2/8 vs 7/8) |
| 30th | 0 | music (6/8 vs 7/8) |
| median | 0 | none |

Those three ran in parallel, and the second check timed out now and then
under the load, so their wake counts are rough. Everything below ran alone.

The median at full size beat the fixed gate on every turn, but lost wakes:
TV 8/12 against 11/12, people talking 8 against 9, music 10 against 11.
The gate, 6 to 8 dB higher there, cut the quiet syllables out of a short
name, and the second check's bursts came up short. So the wake word's own
checks (the second check's bursts, the Vosk grammar) now use a gate
`WAKE_SLACK_DB` = 6 dB lower than the one that ends a turn. With that:

| room | gate | adaptive at | turns on time / late / held open | wakes | false wakes |
|---|---|---|---|---|---|
| quiet room | fixed | -38 | 15 / 0 / 0 | 12/12 | 0/18 |
| | adaptive | -52.0 | 15 / 0 / 0 | 12/12 | 0/18 |
| fan | fixed | -38 | 15 / 0 / 0 | 11/12 | 0/18 |
| | adaptive | -36.7 | 15 / 0 / 0 | 12/12 | 0/18 |
| loud fan | fixed | -38 | 0 / 2 / 13 | 1/12 | 0/18 |
| | adaptive | -26.9 | 15 / 0 / 0 | 9/12 | 0/18 |
| music | fixed | -38 | 5 / 10 / 0 | 9/12 | 0/18 |
| | adaptive | -34.1 | 15 / 0 / 0 | 10/12 | 0/18 |
| TV | fixed | -38 | 12 / 3 / 0 | 10/12 | 0/18 |
| | adaptive | -31.5 | 15 / 0 / 0 | 10/12 | 0/18 |
| people talking | fixed | -38 | 4 / 6 / 5 | 8/12 | 0/18 |
| | adaptive | -29.7 | 15 / 0 / 0 | 10/12 | 0/18 |

No turn was cut off and no request was missed in any room, either way.
396s. At least as good as the fixed gate in every room on every measure,
which is the bar the plan set; it still ships off by default until it has
been tried in a real room. The fixed gate's own wake counts move by one or
two between runs of identical audio (quiet room 10/12 in one run, 12/12 in
the next), so a difference of one is noise; the loud fan is not.

### Accurate live text (`bench/live_text_bench.py`)

Six requests with one to three parts and 0.7s pauses, two Piper voices, at
-24 dBFS. Frames through the daemon's own `hear()` at real time, with the
real Vosk recogniser and Whisper base.en on its worker.

- Fallbacks (Whisper's text replaced by Vosk's again): **0** in 12.
- Pause to swap: median **0.78s**, max 0.98s.
- Last text on screen equal to the transcript sent: **12/12**.
- Updates on screen per request: median 13.5.

The run before showed 11/12: Vosk made "the" out of the silence after the
last pause, and it stayed on screen behind Whisper's finished text. The open
rough segment is now hidden until somebody speaks after a cut.

## 28. What a saved chat costs

i7-1185G7, 2026-11-17, `daemon/chats.py` on the home SSD, while the
installer box was downloading in the background (so if anything these are
high). Synthetic chats of ten exchanges each (12-word requests, 40-word
replies), timed with `perf_counter` over 30 records and 5 searches:

| saved chats | one turn recorded (median / max) | "continue the chat about …" search |
|---|---|---|
| 100 | 6.7ms / 9.4ms | 59ms |
| 500 | 12.6ms / 18.2ms | 188ms |

A record rewrites the chat file and the index under a lock, after the reply
has been spoken, so nobody waits for it. The search reads every chat of that
agent, which grows with the count but stays well under the time it takes to
say the reply. Off by default: with `saveChats` off, nothing above runs and
nothing reaches the disk (`test_chats.py::test_nothing_is_written_with_saving_off`).

## 29. Progress talk, replayed against recorded turns

i7-1185G7, 2026-11-18. `bench/narration/record_turns.py` ran 31 real Claude
Code turns (29 on Sonnet, 2 on the default model) in throwaway clones of
this repository, with the voice preamble, and kept each stream-json line
with the millisecond it arrived. `bench/narration/replay.py` puts each one
through `claude_code.parse_line`, `iter_sentences` and `narration.Narrator`
on the recorded clock. Speech lengths are estimated at 2.75 words a second,
so the timings of spoken sentences are estimates, not measurements.

| | brief | detailed |
|---|---|---|
| turns / tool calls | 31 / 125 | 31 / 125 |
| turn length, median / longest | 8.7s / 121s | same |
| turns of 15s or more | 10 | 10 |
| progress lines said | 9, in 8 turns | 9, in 8 turns |
| repeats, invented, secrets | 0, 0, 0 | 0, 0, 0 |
| cut off by the agent's next sentence | 1 | 2 |

What the recordings changed:

- **Most turns need nothing.** Half end within 8.7s, before seven seconds
  of quiet has passed, and Claude with the voice preamble already says a
  sentence between most tool calls.
- **Only while a tool is running.** The first version also spoke between
  tools. In c16 its line started two seconds before the answer and was cut
  off by it, because the model had already been writing the answer.
- **Not what the agent just said.** "Running the project's check script
  now." followed by "I'm running the checks." was the first line the replay
  produced. A line whose words the agent's last sentence already covered is
  dropped now.
- **A helper's work is the helper's.** "I've started a helper" used to
  come after the line about the helper's reads. Now the start is told only
  when nothing else has happened yet.
- **Long web queries are not read out.** An eight-word query took five
  seconds to say and ran into the answer. Up to six words are said.

The cuts that remain happen at the next chunk of audio, a word break, so
the answer is never spoken over. Plan.md's target was zero; one line in
31 turns (two at detailed) is the honest result.

Codex: not recorded. The account hit its usage limit (until Nov 27), so its
activity parsing (`codex.activity_chunks`) is tested against the event shapes
its adapter already handles, not a recording. Gemini, Antigravity, Copilot
and endpoints stream no tool events, so they get no progress talk.

## 30. What the terminal handoff costs a turn

i7-1185G7, 2026-11-18. While an agent's chat is in a terminal, each turn to
that agent first checks whether any process still has the session id in
its arguments (`session_held_elsewhere`, a read of every
`/proc/<pid>/cmdline` this user can see). With 286 processes running, it
took a median of **4.1ms**, max 5.1ms, over 30 runs. It runs only for an
agent whose chat was handed to a terminal, and stops for good once the
terminal is closed.

Nothing else in Phase E was measured. The open microphone and the handoff
are tested for what they decide (`tests/test_open_mic.py`, 68 tests), not
yet in a room.


## 31. Desktop tools, the Omarchy skill, and endpoints per agent

i7-1185G7, Omarchy 4.5.0-3, Claude Code with `--model haiku` for every
turn below (the cheapest model that runs tools), 2026-11-18.

**Desktop tools (`daemon/desktop_mcp.py`).** Starting the server, the MCP
handshake and the tool list take a median of **94ms** (max 96ms, 10 runs):
the price added to a cold agent start when `desktopTools` is on. A real
`list_windows` against the live Hyprland took 116ms.

Two real Claude turns through `--mcp-config`:

| turn | asked | what happened |
|---|---|---|
| no hook, `--allowedTools list_windows` | count the windows | answered "1", 5.4s, 3 turns |
| hook as Sora (level "ask"), timeout 4s | `list_windows`, then `notify` | list allowed with no card; `notify` asked, nobody answered, denied twice; 28.7s |

The second turn also showed Claude's `ToolSearch` being asked about,
because every MCP tool is deferred and loaded through it first. It only loads
a schema; the tool it loads is judged when called. Now in `NO_EFFECT`.

Also found in that turn, by accident: a hook command with its spaces
stripped (a mistake in the test harness, not the adapter) let `notify`
through, with no card at all. It is the fail-open
CLAUDE.md describes: a hook that cannot start is a non-blocking error.
The adapter quotes the command, and `test_permission_hook` holds that.

**The Omarchy skill (`daemon/omarchy_skill.py`).** Built from
`omarchy commands --json` (425 commands, 145 kept from everyday groups) and
`hyprctl binds -j` (162 described bindings without the media keys): a
27KB SKILL.md, plus a 5.9KB list for backends that load no skill. Building
it takes about 1s, mostly `omarchy commands --json`.

The same question with and without `--plugin-dir`, Skill tool only:
"the exact command to silence notifications, to copy text out of a screen
region by OCR, and to show the weather as a notification".

| | silence | OCR | weather | time |
|---|---|---|---|---|
| with the skill | `omarchy toggle notification silencing` | `omarchy capture text` | `omarchy notification weather` | 6.1s, 3 turns |
| without | `omarchy-toggle-notification-silencing` | `omarchy-cmd-ocr` (does not exist) | `notify-send … wttr.in` | 8.1s, 1 turn |

3 of 3 exact with it, 1 of 3 without. With `--tools ""` both runs gave
identical, generic answers (makoctl, tesseract, curl). That is no evidence
either way: without the Skill tool a skill cannot load, so that comparison
says nothing about the skill. A voice session has its tools, so it is the
first table that applies. A question about something common (the
scratchpad) was answered correctly with and without, so the gain is in
the commands an agent would otherwise have to guess.

**Endpoints.** Not measured with a real turn this time: no endpoint key is
on this machine and no local server is running. Running llama.cpp's server
from its release build was attempted and refused by the session's
permission rules. The presets offered are the four from §14, which did
answer real turns. The thinking filter, the URL clean-up, the connection test
and the model list are tested against a real HTTP server on localhost
(`tests/test_endpoints.py`).

## 32. The editor, the browser, Hyprland's Lua dispatch, and a second mouse

i7-1185G7, Hyprland 0.56.2 with Omarchy 4.5's Lua config, VS Code 1.146
with the Claude Code extension 2.1.327, 2026-11-18.

**A bug from §31 the stubs could not see.** Hyprland with a Lua config reads
`hyprctl dispatch X` as Lua, so `hyprctl dispatch closewindow
address:0x…` is a syntax error ("')' expected near 'address'"). Phase F's
focus, move, close and workspace tools all used that form, and so did the
skill's scratchpad lines. The unit tests had passed because the stub
`hyprctl` answers "ok" to anything. The tools now send the Lua form first
(`hl.dsp.window.close({ window = "address:0x…" })`) and fall back to the
old one, as Omarchy's own scripts do. Against the real compositor: focus
"done", close "ok", scratchpad toggled and back "ok". The skill picks its
spelling from whether `~/.config/hypr/hyprland.lua` exists.

**Editor tools** (`open_in_editor`, `show_changes`), against the real
desktop with `code` as Omarchy's default editor:
- `open_in_editor calc.py line 4 col 7` opened VS Code at that line.
- `show_changes` on a scratch repo with one edited file opened a VS Code
  diff of HEAD against the working copy. The HEAD copy is written to
  `$XDG_RUNTIME_DIR/agentvoice/diffs/` (0700, file 0600).

**`--ide` was not shown to work, so it is not offered.** VS Code was opened
three times on a scratch folder. Each time the extension (auto-updated to
2.1.327 on the first start) never activated: no line in the extension host
log and no `~/.claude/ide/*.lock`, which `claude --ide` needs to find the
editor. Without a lock file there is nothing for a voice session to connect
to, and the repo rule is one real turn before a feature ships. Worth
retrying once VS Code has been restarted by hand after the update.

**The browser.** Claude in Chrome was not connected during this session
(Chrome was not running), so the browser rule has no real turn yet. What it
decides is tested (`tests/test_desktop_tools.py`: 13 consequential
actions, 10 ordinary ones, at Trusted, through a chat grant).

**A second mouse (plan 12c spike).**
- (c) **Hyprland has no second pointer.** Its binary implements
  `zwlr_virtual_pointer_manager_v1`, which drives the seat's one pointer,
  and nothing for more than one seat. `hyprctl devices` lists one pointer.
  ydotool works the same way, through `/dev/uinput`. Either one moves your
  cursor.
- (a) **Acting without the pointer works.** Window commands (hyprctl Lua
  dispatch), the editor (`code --goto`, `--diff`) and the browser (Claude
  in Chrome drives the page through the extension, not the OS pointer) all
  act with the pointer where you left it. `hyprctl cursorpos` read
  `971, 1977` before and after the window and editor runs above. The ghost
  cursor prototype (`bench/spike/ghost/`) is a Quickshell overlay-layer
  surface with an empty input region and no keyboard focus. It drew over
  the real desktop (screenshot checked) and the cursor did not move.
  Click-through was not measured, because that needs a pointer event, which
  is what this avoids.
- (b) A headless monitor for the agent was not tried. Option (a) needs no
  second output, and clicks there would still borrow the one pointer.

**Decision:** option (a). The agent acts through commands. Where it acts on
screen, it is shown by a ghost cursor on the overlay layer. The real pointer
is never moved, and `ydotool` is never used for the agent. The overlay is
the next thing to build. It needs a source of "where": a window's centre
for the desktop tools, and the click coordinates of a browser action,
which arrive in the tool input the hook already sees.


## 33. Phase 8 baselines: preamble, latency, start cost, and what each backend can take

i7-1185G7 (8 threads), 2026-11-19, the installed `dev` build `2eeb919`,
`claude` 2.1.328, `codex-cli` 0.170.0, Whisper `base.en`, trailing pause
1600ms, sound on a Shokz OpenRun Pro 2 (Bluetooth headset). These are the
numbers the agent-folder phases (merged plan, Phases 9 to 16) must not make
worse. Raw runs and summaries: `bench/baselines/phase8.json`.

**Tests.** `./bin/agentvoice-check` green, **1763 passed** before Phase 8
added any (Plan B's figure, confirmed).

### What each backend is handed today

`bench/preamble_size.py`, the real settings (Omarchy skill on, no main
instructions). Tokens are characters / 4 and only for comparison.

| backend | preamble chars | ~tokens |
|---|---|---|
| claude | 856 | 214 |
| codex, gemini, agy, copilot | 6,837 | 1,709 |
| endpoint (chat or agent) | 856 | 214 |

| agent | program | instructions | preamble chars |
|---|---|---|---|
| main (Theo) | claude | 0 | 856 |
| sora | claude | 24 | 957 |
| jarvis-ajc (Hazel) | codex | 0 | 6,837 |

The parts: spoken style 856, the instructions header 75, and for the four
CLIs other than Claude the Omarchy skill's short form (`omarchy_skill.
instructions()`, the command list filtered for a backend with no skill
loader) at **5,979**. Endpoints get none of it. That short form is the
finding: it reaches Codex, Gemini, Antigravity and Copilot on every turn and
is four times the plan's 1,500-character budget for a skills index and three
times the 2,000 allowed for instructions. Claude gets the skill as a plugin
instead: 319 characters of front matter always, the 27,122-character file
only when it decides to read it. Phase 11 should give the others the same
progressive-disclosure shape (name, one line, path) or a budget of its own,
and say which.

### Latency, controlled: send to first text (`bench/start_bench.py`)

Each agent built as the daemon builds it: its program, model, effort,
permission level (Sora at Ask keeps her hook; Theo and Hazel are Trusted),
id, standing instructions, desktop tools, Chrome and the Omarchy skill. In
an empty scratch folder rather than the agent's project, prompt "Reply with
the single word OK", 20 runs each. Every run produced text and no warm run
fell back to cold. Sora's set ran in the final harness, which also counts a
turn that errors after text as failed (none did). Theo's and Hazel's ran in
the first one: same level (both are Trusted) but Hazel's desktop server was
not given her id, and an error after text would not have been noticed.
Timed from `send()` to the first chunk with text: the part a bigger preamble
can slow, and the instrument the Phase 11 gate is judged on.

| agent | start | median | p95 | min | max |
|---|---|---|---|---|---|
| main (Claude Opus, medium, trusted) | cold | 3.36s | 4.68s | 2.83s | 5.81s |
| main | warm | **2.21s** | **3.37s** | 1.64s | 4.81s |
| sora (Claude Haiku, low, ask) | cold | 1.76s | 2.19s | 1.60s | 2.43s |
| sora | warm | **0.73s** | **1.08s** | 0.64s | 1.19s |
| jarvis-ajc (Codex gpt-6.2-sol, medium, trusted) | fresh | **3.33s** | **4.22s** | 2.90s | 5.10s |
| jarvis-ajc | resume | 3.37s | 4.13s | 2.71s | 5.08s |

- **A cold start costs about 1.1s on both Claude models** (Haiku 1.76
  against 0.73, Opus 3.36 against 2.21). That is the price a Phase 15 task
  turn or a Phase 16 side question pays when it cannot use a warm process,
  and it matches §19's "about a second" for the CLI coming up and
  connecting MCP.
- **Codex has no warm path here**: every turn is a new `codex exec`, and
  resuming the session costs the same as starting one (3.37 against 3.33).
- **What 20 runs can resolve.** Bootstrapping each set against itself, the
  median of 20 runs moves by ±60ms for Sora, ±480ms for Opus and ±355ms for
  Codex, at 95%. Forty runs give ±39, ±395 and ±235ms; eighty, ±27, ±320 and
  ±170ms. A 150ms gate on the median can be judged on Haiku and on nothing
  else measured here. Most of Opus's spread is the model, not the CLI, so
  more runs barely help. The p95 gate is no better: an unchanged build
  trips it in about a third of 20-run Opus pairs and a fifth of Codex
  pairs. The plan's acceptance table now judges both gates on Sora,
  interleaving old and new builds, and holds the other two to their noise
  range.
- Sora was first run at Trusted by mistake (the bench forced
  `ask_permission=False`; Codex's review caught it). At Trusted: warm 0.71s
  median, 0.87s p95; cold 1.83s and 2.26s. At her real Ask level the median
  is the same and the tail longer. Theo and Hazel are Trusted, so their runs
  were already at their own level.
- Five-run smoke versions before `--agent` existed (default models,
  Trusted: Haiku cold 1.79s, warm 0.57s; Opus 4.16s, 2.30s; Codex 3.82s
  fresh, 3.14s resume) are summaries only, kept in the JSON.

### Latency, real use: end of speech to first word (`bench/turn_latency.py`)

From the journal's own `heard → spoke` line (a reply only shown, `heard →
showed`, is left out), attributed by the follow-up line printed after the
reply, else by the line that started the capture. Names are taken only from
the daemon's own start-up lines, so nothing said can be echoed. These turns
were whatever was asked, tool runs included, so the spread is the user's
day, not the code's:

| window | agent | turns | median | p95 | wake turns | wake → word median | p95 |
|---|---|---|---|---|---|---|---|
| build `2eeb919` | Theo | 30 | 5.9s | 11.5s | 5 | 11.7s | 14.8s |
| build `2eeb919` | Hazel | 16 | 11.6s | 31.0s | 4 | 15.6s | 22.8s |
| build `87ce8e7` | Sora | 26 | 5.2s | 17.6s | 10 | 10.6s | 156.9s |
| Nov 15 to 19, all builds | Theo | 264 | 8.6s | 25.1s | 39 | 14.8s | 36.8s |
| Nov 15 to 19, all builds | Sora | 53 | 4.9s | 25.6s | 21 | 10.7s | 37.5s |
| Nov 15 to 19, all builds | Hazel | 26 | 8.4s | 13.4s | 6 | 14.6s | 22.8s |

- No turns on `2eeb919` were attributed to Sora; `87ce8e7` is her most
  recent build with 20 or more. Hazel has 16 on `2eeb919`, fewer than 20.
- 35 turns over the whole window could not be attributed (`?`), mostly
  nameless wakes while other agents were configured.
- **Wake to first word includes the request itself**, because the user is
  talking between the two. It is derived (the `audio` line's time plus the
  printed spans after transcription), to the journal's resolution. The 157s
  p95 is one real turn whose printed end-to-word was itself 144.4s (journal,
  2026-11-16 20:07:34, build `87ce8e7`).
- Two agents answering at once on the same adapter can still be confused:
  the journal has no turn id to join on.
- **20 controlled voice turns per agent were not run.** That needs someone
  talking, and the user chose not to (2026-11-19). S covers the part these phases change, and these journal figures
  are the real-use check (J in the plan's acceptance table), never the gate.

### What each backend can take (the Phase 8 matrix)

Read from source by Codex (`file:line` for every cell) and spot-checked
here; "turn" marks what a real turn has shown (this file, a phase note, or a
replayed recording), everything else is from source and not run.

| backend | working folder | instructions reach it by | resumes | Agent Voice MCP / plugin dir | restrained at ask · edits · trusted by | cancel | native `SKILL.md` |
|---|---|---|---|---|---|---|---|
| Claude Code | process cwd (turn) | `--append-system-prompt-file`, or the constant style inline (turn) | warm process, else `--resume` (turn) | both (turn) | hook · hook (in-project edits silent) · browser hook only, and only with `browserTools` on | SIGTERM to the process group | yes, via the generated plugin (turn) |
| Codex | process cwd | `with_preamble` on stdin | `exec … resume <thread_id>` (turn) | MCP via `-c mcp_servers`, no plugin dir | Codex defaults, observed read-only (turn), plus `--guard` **only if desktop tools are on** · no separate edits · `--approve-for-me`, no guard | SIGTERM to the process group | unknown; Phase 13 needs one real turn |
| Gemini | process cwd; folder trust checked there (turn) | `with_preamble` on stdin, `-p ""` | no, one-shot (turn) | neither | `--approval-mode plan` · none · `yolo` | SIGTERM to the process group | unknown |
| Antigravity | process cwd, `--add-dir` (turn) | `with_preamble` in one stream-json message | `--conversation <id>` (id from a recorded turn) | neither | `--mode plan` · withdrawn, falls back to ask · `--dangerously-skip-permissions` | SIGTERM to the process group | unknown |
| Copilot | process cwd | `with_preamble` on stdin (stdin from a turn) | no | neither | CLI defaults (`--allow-all` stripped) · none · `--allow-all` | SIGTERM to the process group | unknown |
| endpoint | none (HTTP) | a `system` message | client-side replay of in-memory history | neither | nothing here can restrain it | close the response; the server may keep going | no |

So only Claude Code and Codex can **start** collaboration (they take the
MCP server); every reachable agent can **receive** it. No backend was
cancelled for this matrix; that column is from source.

**Found by reading for the matrix** (not fixed in Phase 8, which writes no
product code):

- **A Codex main agent would lose its conversation on every idle poll.**
  `reconcile_agent` keeps the adapter only when
  `getattr(agent, "ask_permission", None) == want_ask`
  (`daemon/wake_listen.py:2070`), and `Codex` and `Gemini` never set
  `ask_permission` (Codex keeps `full_auto`), so the check is always false:
  the adapter is rebuilt and `session_id` set to `None` every refresh.
  Nobody here runs Codex as the main agent (Theo is Claude; Hazel is an
  extra agent, rebuilt by `reconcile_crew` only when her whole spec dict
  changes), so it has not been seen. The fix is one attribute on each
  adapter and a test that a refresh keeps the session.
- Codex below Trusted with desktop tools **off** has no Agent Voice
  restraint at all beyond Codex's own defaults; the `--guard` comes with the
  desktop server. `crew_mcp.py` must carry its own.


## 34. What watching the agent folders costs the idle poll

i7-1185G7, 2026-11-19, Phase 9. The daemon now checks the agent and
communal folders on every idle poll (`agentfs.stamp()`: an `lstat` of each
tracked file and its history folder, no reads), and re-reads them only when
a stamp changed (`agentfs.summary()`). With eight agents, the communal
folder and one skill each, 200 runs: `stamp()` **median 1.48ms, max
2.15ms**; `summary()` median 10.0ms, max 16.9ms over 50 runs. With no
folders at all, which is every machine until Phase 10 creates them, the
check finds nothing, logs nothing and publishes nothing.

## 35. Phase 11: what the folder pieces cost a turn, and whether the roster earns its place

i7-1185G7, 2026-11-19, Phase 11, `claude` 2.1.328. Each agent's preamble
now carries, in this order, the communal rules and defaults, its
personality, its instructions, the Omarchy commands and a roster of the
other reachable agents (merged plan, 3.6). On this machine the folders are
the empty templates, so only the roster is new: two lines, about 200
characters. Preambles (`bench/preamble_size.py`, and the daemon's own log
line, which agree): main 856 → **1057**, sora 957 → **1158**, jarvis-ajc
6,837 → **7036**. With every folder empty and no other agent the preamble
is byte for byte 2eeb919's, for all seven backends and 84 combinations
(`tests/test_preamble.py` against `tests/fixtures/preamble/2eeb919.json`).

**Send to first text** (`bench/start_bench.py --variants`, interleaved run
by run in one session so drift hits each alike; 20 runs per variant, no
failures). `none` is the Phase 10 preamble, `folders` what the daemon now
assigns, `full` every budget filled with synthetic text (rules, defaults
and personality 1500 each, instructions 2000, eight roster lines of 380):

| | none | folders | full |
|---|---|---|---|
| sora (Haiku, ask) cold, median / p95 | 1.86 / 2.18s | 1.84 / 2.03s | 1.88 / 2.14s |
| sora warm | 0.69 / 0.85s | 0.64 / 0.70s | 0.76 / 0.91s |
| main (Opus, trusted) cold | 3.33 / 4.46s | 3.37 / 6.46s | — |
| main warm | 2.20 / 3.45s | 2.15 / 3.08s | — |

**The gate holds.** Judged on Sora, as §33 says it must be: median +0.02s
cold and −0.05s warm with the real folders, +0.02s and +0.07s with every
budget full (gate +0.15s); p95 at most +0.06s (gate 10% or 0.30s). On
main both medians are inside the ±0.48s noise of an Opus median; its cold
p95 moved 2s on one slow run, which is the noise §33 says an Opus p95 has
(it trips on an unchanged build in a third of 20-run pairs). jarvis-ajc
(Codex) was measured after Codex's usage limit lifted, with 10 interleaved
runs per variant to spare the quota: fresh 3.64 → 3.23s, resume 3.32 →
3.15s median (p95 4.42 → 3.89s, 4.09 → 3.86s). Faster, which is noise
(a 20-run Codex median moves ±0.36s on its own); nothing points to a cost.

**After Codex's review** the roster lines became escaped JSON objects
(`{"name": …, "wake_phrase": …, "role": …}`), so a name or role cannot pass
for the prompt's own words. That adds about 52 characters for two agents:
main **1109**, sora **1210**, jarvis-ajc **7088**. Each line is still cut
at 380 characters, so the `full` variant above, eight lines of 380, is
still the most the roster can add; it was not re-measured.

**The roster earns its place** (`bench/roster_check.py`, Theo, five
questions with the roster and five without; the role lines were synthetic,
given for the run only, since this machine's role files are empty). With
it, all five answers named the right agent and its wake phrase ("Hazel
handles coding and refactoring … say 'hazel'"; "Sora is built for quick,
short answers"). Without it, Theo went looking with his own tools and
found other things: another Claude session on the machine, Claude Code's
subagent types, and once said the other agents "are for searching,
planning or fetching pages". So the roster stays in the preamble.

## 36. Phase 13: what three skills cost a turn

i7-1185G7, 2026-11-19, Phase 13, `claude` 2.1.328. A Claude agent with
skills is handed a plugin folder built for it (`agent-plugins/<id>-<hash>`)
holding the Omarchy skill and its own and the communal skills; Claude Code
puts each skill's name and description in its prompt and loads the body
only when a request needs it. Codex and the other CLIs are told an index of
up to 1500 characters instead. On this machine nobody has a skill yet, so
every prompt is unchanged (main 1109, sora 1210, jarvis-ajc 7088 characters,
from the daemon's own log after install) and the argv is the same as before.

**Send to first text with three synthetic skills** (`bench/start_bench.py
--variants folders,skills`: `skills` is the real folders plus three communal
skills of about 3,000 characters each, built in a scratch data folder so no
real agent saw them; interleaved run by run). Three rounds on Sora (Haiku,
ask), the gate's agent:

| Sora | folders | skills | change |
|---|---|---|---|
| round 1 cold, 20 runs, **the test suite running alongside** | 3.05 / 3.96s | 2.78 / 4.27s | −0.27 / +0.31s |
| round 1 warm | 0.94 / 1.40s | 0.93 / 1.29s | −0.01 / −0.11s |
| round 2 cold, 20 runs, quiet | 2.05 / 4.05s | 2.23 / 3.88s | +0.18 / −0.17s |
| round 2 warm | 0.88 / 1.20s | 0.95 / 1.19s | +0.07 / −0.01s |
| round 3 cold, 30 runs, quiet | 2.00 / 3.89s | 2.03 / 2.34s | +0.03 / −1.55s |
| rounds 2 and 3 cold pooled (50) | 2.02 / 4.04s | 2.07 / 3.26s | +0.06 / −0.78s |

(median / p95.) **The gate holds**, on the quiet runs: +0.06s on the pooled
cold median and +0.07s warm (gate +0.15s), p95 lower or level (gate 10% or
0.30s). Round 2's +0.18s cold median is outside the gate on its own; round
3, run straight after with half as many runs again, shows +0.03s, and Haiku
cold starts moved by up to 2.4s between runs in all three rounds (min 1.7s,
max 4.5s), which is what a 20-run median cannot resolve to 0.15s. Round 1
is reported but not judged: the full test suite ran during its cold half.

Main (Opus, trusted), 20 runs: cold 3.27 → 3.49s median (p95 5.92 →
5.24s), warm 2.02 → 2.17s (p95 3.07 → 2.80s); both medians inside the
±0.48s noise of an Opus median (§33). jarvis-ajc (Codex) was **not run**:
Codex's usage limit was spent by the review, and with no skill on this
machine its prompt is byte for byte what it was.

## 37. Phase 14: what the notes server costs a turn

Since Phase 14 every Claude Code and Codex agent is started with one more
MCP server, `crew_mcp.py` (the notes tools), whatever `desktopTools` says.
Measured 2026-11-20 on the i7-1185G7, quiet machine, with
`bench/start_bench.py --agent sora --variants nocrew,folders`: `nocrew` is
the Phase 13 argv (the real folders, no notes server), `folders` is what the
daemon now starts; interleaved run by run. Sora is Claude Haiku at Ask, the
gate's agent (§35).

| Sora | nocrew | with notes server | change |
|---|---|---|---|
| round 1 cold, 20 runs | 1.86 / 2.39s | 1.98 / 2.47s | +0.12 / +0.08s |
| round 1 warm | 0.86 / 1.04s | 0.89 / 1.34s | +0.03 / +0.30s |
| round 2 cold, 30 runs | 1.82 / 2.49s | 1.83 / 2.33s | +0.01 / −0.16s |
| round 2 warm | 0.77 / 0.92s | 0.76 / 0.93s | −0.01 / +0.01s |
| pooled cold, 50 | 1.83 / 2.40s | 1.88 / 2.47s | +0.05 / +0.07s |
| pooled warm, 50 | 0.78 / 1.01s | 0.79 / 1.13s | +0.01 / +0.12s |

(median / p95.) **The gate holds** on the pooled runs: +0.05s cold and
+0.01s warm on the median (gate +0.15s), p95 +0.07s and +0.12s (gate 10% or
0.30s, whichever is larger). Round 1's warm p95 sat exactly on the 0.30s
line on its own; round 2 shows +0.01s. The server itself answers
`initialize` about 75ms after it is started (25ms of that is the
interpreter), so a cold start can pay up to that much while Claude Code
waits for its MCP servers; a warm process has paid it before the turn.

Main (Opus) and jarvis-ajc (Codex) were **not run**: Codex's usage limit
was spent by the review, and an Opus median's ±0.48s noise (§33) cannot
show a cost Haiku's cannot.

## 38. Phase 15: what a pass costs over a direct turn (A15-6)

Measured 2026-11-20 on the i7-1185G7 against the installed build (1cf6825),
with `bench/pass_latency.py`: each round sends one synthetic question to
the target as a direct typed turn (`agentvoice type`) and as a pass from the
main agent (`agentvoice pass TARGET --from main`), interleaved, and times
from the command returning to the target's first reply text in the state
file. Both include the daemon's poll and the target's own start. 8.5s pass
between turns so a passed turn's 7s follow-up window has lapsed (a typed
message waits for one, which is not what is measured).

| Target | direct, median (min–max) | pass, median (min–max) | pass − direct |
|---|---|---|---|
| Sora (Claude Haiku, Ask), n=5 | 0.70s (0.61–0.73) | 0.61s (0.58–0.64) | −0.09s |
| Hazel (Codex, Trusted), n=3 | 5.99s (5.38–6.14) | 5.72s (4.76–5.80) | −0.27s |

**A pass from the CLI or the sheet costs nothing measurable over a direct
turn**: the task turn runs on the target's own adapter, and the warm Claude
process is kept (both resumed the same shared-chat session here, which is
where a passed agent stays). No separate adapter instance for task turns is
needed (the plan's fallback above 5s).

**A spoken pass adds what it is designed to add**, from the live check:
the confirmation line ("Passing this chat to Sora.", about 1.8s here) and
the 3s window in which "stop" cancels -- about 4.8s before the target's turn
starts (10:05:47.45 typed, 10:05:49.25 said, 10:05:52.26 dispatched). That
is inside A15-6's 5s, just; a longer spoken line (an endpoint's host named)
would pass it, and is what the disclosure costs.

**Not measured**: voiced passes against voiced direct turns in one session
with J-style lines (the plan's form of A15-6), which needs someone talking;
and the first pass to a target with no session in the chat (the "replayed"
case: a new session, a cold CLI for Codex). §33's cold rows are that floor.
The wrong first versions of the bench read the previous turn's reply still in
the state file (0.00s rows) and then timed the follow-up window; both are
fixed in the script and none of their numbers are used here.

## 39. Phase 16: what a side question costs (A16-6)

Measured 2026-11-20 on the i7-1185G7 against the installed build (7300d9e
for the first, c47aae1 for the rest), from the daemon's own structural line
`ask <id>: <target> answered <caller> in <s>`: from the moment the side
adapter is built to the end of its answer, so it includes the CLI starting
cold (a fresh adapter, a new session, `--no-session-persistence` /
`--ephemeral`) and the whole answer, not only the first text. Questions were
one-number arithmetic, synthetic, asked by Theo through `ask_agent` in typed
turns.

| Target | n | side turn, each | median |
|---|---|---|---|
| Sora (Claude Haiku, low, Ask) | 4 | 2.7, 2.7, 2.7, 3.0s | 2.7s |
| Hazel (Codex gpt-6.2-sol, medium, Trusted) | 2 | 5.5, 7.2s | 6.4s |

**A side question costs about what §33 says a cold start costs, plus the
answer**: Haiku's cold first text is 1.76s and the whole one-word answer
lands at 2.7s; Codex's fresh first text is 3.33s and its answer 5.5–7.2s.
Over 5s for Codex, which is the plan's line for considering a warm side
process. **Not done, on purpose**: a warm side process would keep a second
Codex/Claude process alive per agent for questions that are rare, and Codex
has no warm path in this adapter at all (§33: every turn is a new `codex
exec`), so for Codex there is nothing to keep warm. The caller waits in
silence for this, its watchdog kept alive by the daemon; the time is spent
inside the caller's own turn, which in these runs took 13s (one question)
to about 25s (three).

Small numbers: n=4 and n=2, from one evening. Enough to place the cost
against §33's floor, not to gate anything.

## 40. M0 baseline for the redesign round (M30 reruns it as a pair)

i7-1185G7 (8 threads, 62 GiB), 2026-11-21, the installed daemon at
`92c71ff` (orders-guard; the journal's build line says `92c71ff-dirty`),
`claude` 2.1.330, `codex-cli` 0.171.0, sherpa wake engine (threshold 20%,
boost 150%, second check on), Whisper `base.en`, trailing pause 1600 ms,
mic and speaker on a Shokz OpenRun Pro 2 (Bluetooth). Raw numbers:
`bench/baselines/m0.json`. The protocol is §33's.

### S: send to first text, Sora (Claude Haiku, low, ask), 20 runs

| run | start | median | p95 | min | max | failed |
|---|---|---|---|---|---|---|
| 1 | cold | 3.21s | 4.53s | 2.43s | 4.71s | 0 |
| 1 | warm | 1.71s | 2.42s | 1.09s | 3.43s | 0 |
| 2 | cold | 3.05s | 4.08s | 2.82s | 4.24s | 0 |
| 2 | warm | **1.62s** | **2.08s** | 1.30s | 3.02s | 0 |

**Provisional.** Sora's warm median was 0.64 to 0.76s in §33 to §39 and is
1.6 to 1.7s here, cold 1.8 → 3.1s. Both runs agree with each other, but
neither was on a quiet machine: the load average was 5.6 to 6.9 throughout
(the daemon itself about 15% of a core, a VPN client in bursts, my own test
runs), and run 1 overlapped a Codex review. Phases 11 to 16 judged their
gates on "quiet runs". So this is either load or a real slowdown since §39
(claude 2.1.328 → 2.1.330, the API that day, or the orders-guard build), and
these numbers cannot say which. Before anything is gated on them: a quiet
rerun, interleaved with a §39 build if the gap stays.

### J: real turns from the journal, since the 92c71ff install (00:10 to 18:10)

`turn_latency.py --since "2026-11-21 00:10"` (`--build 92c71ff` finds
nothing: its pattern does not accept the `-dirty` suffix, recorded in
`phaseM0notes.md`).

| agent | turns | end → word median | p95 | wake turns | wake → word median | p95 |
|---|---|---|---|---|---|---|
| Theo (claude) | 105 | 9.7s | 21.1s | 6 | 24.1s | 33.6s |

Sora and Hazel had no voice turns in the window. As in §33, this is the
user's day (tool runs included), the real-use check, never the gate.

### The automatic wake test (synthesized voices, not the user)

`agentvoice wake-test auto`, 162 clips, through the live settings above:

| name | tries | hits | by the spotter | by the second check |
|---|---|---|---|---|
| theo | 24 | 14 | 5 | 9 |
| sora | 24 | 21 | 10 | 11 |
| hazel | 24 | 19 | 6 | 13 |
| full stop | 12 | 8 | 8 | — |

78 distractors, **one false wake**: "Thank you" (voice ryan-high) woke
Theo. Synthesized voices; the manual test is the real rate.

## 41. M2: what the journal and three recorded turns say about bugs C, I, J, K

Measured 2026-11-21 on this machine, phase M2 (`phaseM2notes.md`). The
journal was read with `journalctl --user -u agentvoice -o json` from
2026-11-18 (three boots, 3,530 entries), structural lines only: no
transcript or reply was read (`logSpeech` was off).

### What the journal held

| line | count | inside an open-mic period |
|---|---|---|
| `● wake NAME` (the wake chime played) | 45 | 2 |
| `● NAME stopping it — go ahead` (a wake stopped a busy agent) | 10 | 2 |
| `● still listening` (a follow-up or open-mic window, no chime) | 197 | 87 |
| `(nothing heard)` | 36 | — |
| `(open mic: not meant for it)` | 3 | 3 |
| `(hit max_utterance_ms)` | 21 | **18** |

- **I.** On 2026-11-19 at 00:20:51 the level went Trusted → Ask in open mic;
  the log shows the rebuild ("agent: claude … (asks before every change)")
  and the next two turns, 11 s and 21 s later, were both judged "not meant
  for it": a fresh session had nothing to judge them against. The same
  shape followed the M0 project-folder change at 16:42:17 on 11-21
  (expected there). The 00:23:19 flip back to Trusted also rebuilt and
  dropped the session; the user's "it did not seem to lose this one" was
  the saved chat continuing, not the agent's memory.
- **J.** Both wakes inside open mic (11-21 00:38:49 and 16:34:18) were the
  agent's name heard while it was working: the turn was stopped and the
  two-note `wake` chime ("be-deep") played over a microphone that was
  already listening. No other call site played a wake chime in those
  periods. Which chime the user heard at each moment cannot be told from
  this journal (it never logged chimes); from M2 every played chime logs
  `chime: NAME (why)`, and the silenced re-arm logs `chime: wake not
  played (open mic was already listening)`.
- **C.** 18 of the 21 cuts were in open mic. The limit was measured from
  when the window opened, and the open microphone's window waits up to its
  idle time (10 min) for speech, so a turn begun more than
  `maxUtteranceMs` into it was cut at its first frame. Driven in the frame
  loop (`test_an_open_mic_wait_does_not_count_against_the_turn`): a turn
  starting 40 s into a window was cut at 40.2 s, its first frame, before
  M2; after, it ran to its pause (42.6 s). The limit now counts from the
  first word.

### Bug I: does a session survive the rebuild? (three real turns each)

Driven through the clone's adapters exactly as `reconcile_agent` builds
them, each turn on a new adapter object, scratch folder `/tmp/m2-live/proj`,
crew and desktop MCP servers off (`tests/fixtures/resume/`):

| backend | turn 1 | turn 2 (resumes 1) | turn 3 (resumes 1) | marker recalled |
|---|---|---|---|---|
| Claude Code 2.1.330 | ask, haiku | trusted hook matcher, sonnet | ask, haiku | yes, yes; same session id throughout |
| codex-cli 0.171.0 | no `--approve-for-me`, gpt-6-luna | `--approve-for-me`, gpt-5.6-luna | none, gpt-6-luna | yes, yes; same thread id; a warning `error` item on each model change, then the answer |
| agy 1.5.14 | "authentication failed or timed out" on every turn | — | — | not recordable here |

Codex's three turns used 87,612 input tokens (Codex resends the thread
each turn). The credit balance read 423.05 at the first turn and 422.88
after the third; it had read 431.60 at the end of M1, with no Codex call
logged in between (see `phaseM2notes.md`, "Codex credits used").

### Bug K: how long "still listening" outlived "open mic off"

Frame loop, fake clock (`test_open_mic_off_ends_the_window_within_one_frame`):
`listening` is published on the frame the command arrives with, **≤ 200 ms**
(one frame) after `agentvoice open-mic off`. Before M2 nothing ended the
empty window: it ran out its lead-in, which for the open microphone is the
rest of `openMicIdleMin`, **up to 600 s** at the default. Not measured on
the live daemon (needs the microphone open: `phaseM2notes.md`, Not
verified).

## 42. M3: how far the popup and the HUD moved through one turn (bug B)

Measured 2026-11-21 with `bench/preview/targets/readout.qml`, which rewrites
the state file through six states of one turn (idle with the previous
exchange, capture at the wake word, a partial, thinking, speaking a
three-sentence answer, the follow-up window) and logs the popup's content
height and the HUD's implicit size after each. One main agent and two extra
agents (the user's real settings, read-only), the real theme, 1920×1080
monitor at scale 1. Logical pixels.

```
bench/preview/preview.sh --state bench/preview/states/showcase.json \
  --wait 2.4 --gap 2 --shots 6 readout                     # this build
/tmp/m3-old/bench/preview/preview.sh ... readout           # phase-m2, same target
bench/preview/preview.sh --live-config --arg dynamic ...   # hudSize dynamic
```

| state | popup before (M2) | popup locked | popup dynamic | HUD before | HUD locked | HUD dynamic |
|---|---|---|---|---|---|---|
| idle | 494 | 481 | 430 | hidden | hidden | hidden |
| capture | 428 | 481 | 430 | 233×34 | 367×98 | 467×65 |
| partial | 463 | 481 | 430 | 233×51 | 367×98 | 467×82 |
| thinking | 512 | 481 | 479 | 398×51 | 367×98 | 467×82 |
| speaking | 557 | 481 | 493 | 467×96 | 367×98 | 467×96 |
| follow-up | 522 | 481 | 458 | 467×96 | 367×98 | 467×96 |
| **range** | **129 px** | **0 px** | 63 px | 234 px wide, 62 tall | **0 × 0** | 0 wide, 31 tall |

Before, the popup lost its LAST HEARD section at every wake word (66 px) and
gained the STOP button for thinking and speaking; locked keeps both in
place (the STOP button dimmed and inert between turns) and the chips as
wide as their longest state. Dynamic keeps the section (its slot never
empties) but still grows with the answer and the STOP button, by design.
The dynamic HUD is wider than before from the start because the kept
answer is measured into its width. Not measured in the real shell: the
preview's Quickshell is the shell's, but nothing here was restarted.

## 43. M4: commands inside sentences, over the corpus and the user's own chats

Measured 2026-11-21 on phase-m4 with `speech_text.find_command`, which is
pure: no microphone, no model. Two inputs.

**The synthetic corpus** (`tests/fixtures/commands/`), written for the policy
table: 39 sentences a command is meant to fire inside, 76 that hold a
command's words and must not (an object after the verb, a negation, quoted
or reported speech, a question, two commands, and ordinary sentences such
as "there's an open mic night on Friday"). Ten of the 76 are the misfires
the first Codex review found against the first version, and eight more
the second found against the fixes (each fired then).

| mode | meant to fire, fired | must not fire, fired |
|---|---|---|
| alone | 0 / 39 | 0 / 76 |
| edges | 36 / 39 | 0 / 76 |
| clause | 39 / 39 | 0 / 76 |

The three that need `clause` are the ones with the command mid-sentence,
the user's own example among them. Written by the same hand as the
matcher, so this says the rules do what they were written to do, not how
often real speech trips them.

**The user's saved chats**, counts only (`bench/commands_scan.py`; no
transcript was printed or read by anyone):

```
transcripts scanned: 213
commands said on their own (as before M4): 0
held a command's words inside a sentence: 3  {'close_mic': 1, 'goodbye': 1, 'open_mic': 2}
 alone: would fire inside a sentence 0
 edges: would fire inside a sentence 0
clause: would fire inside a sentence 0
```

(The first version's in-sentence phrases included "open mic", "close mic"
and "mic off"; with them, 5 transcripts held a command's words, and still
none fired. They were dropped after the first review, as nouns as often as
commands.)

So none of the 213 requests that reached an agent would have fired a
command in any mode, and the 3 that held a command's words were all
refused. A saved chat holds only what went to the agent -- a command said on
its own never does, hence the 0 -- so these are exactly the sentences a
command could have misfired on. Whether any of the 3 was *meant* as a
command (a miss, which is bug A) is for the user to label:
`bench/commands_scan.py --sample FILE`, set `meant`, then `--labels FILE`.
Not done: unattended, and the transcripts are the user's to read.

Default: **`edges`**, open question 4's default. The measured false-trigger
counts are 0 for both `edges` and `clause`, so they do not favour `clause`;
labelling the 3 is what could.

## 44. M10: what Claude Code and Codex really load, and what a tool switch costs

Measured 2026-11-22 on the i7-1185G7 with `claude` 2.1.330 (Haiku) and
`codex-cli` 0.171.0 (gpt-5.6-luna, low effort), in a scratch folder. Every
server named `spike-*` is a stub that leaves a marker file when it is
started or called, so "loaded" and "ran" are files, not a model's say-so.
Recordings: `tests/fixtures/tools/` (replayed by `test_tool_controls.py`).

### Which MCP servers a `claude -p` turn starts

| flags | servers in the init event (source) | started |
|---|---|---|
| Agent Voice's before M10: inline `--mcp-config`, no strict | `desktop-control` (user, `~/.claude.json`), `spike-proj` (project `.mcp.json`, never approved), `spike-file` (dynamic) | all three |
| `--strict-mcp-config --mcp-config <0600 file>` | `spike-file` (dynamic) only | only it |
| loose, plus `--plugin-dir` holding a plugin with `.mcp.json` | `plugin:spikeplug:spike-plug` (plugin), the user's, the project's | all |
| strict, plus that `--plugin-dir` | `spike-file` only (the plugin itself still loads) | only it |

So before M10 every Claude agent loaded the user's own servers and any
project's `.mcp.json` unasked -- a switch saying "off" could not have been
true. No claude.ai connector appeared in a `-p` turn on this machine, with
or without strict. `--mcp-config` takes a file path, which is how the
servers now travel (0600, random name; argv is world readable).

**Skills** (for M11): `--settings '{"skillOverrides":{"minecraft":"off"}}'`
left exactly that skill out of the init event's list (34 → 33), merged with
the user's own `skillOverrides` (which already turn two off).
`--disable-slash-commands` drops them all.

### Whether `permissions.deny` holds at every Agent Voice level

A PreToolUse hook on every tool that always answers **allow** (what
Agent Voice's hook does at Trusted, and at Ask after a yes), plus
`permissions.deny` in `--settings`; `spikecli` a stub on PATH that records
each run:

| command the model ran | deny `Bash(spikecli:*)` + `Bash(spikecli *)` | deny `Bash(spikecli)` + `Bash(spikecli *)` |
|---|---|---|
| `spikecli a` | denied | denied |
| `/tmp/m10-spike/bin/spikecli b` | denied | denied |
| `true && spikecli d` | denied | denied |
| `spikecli` | -- | denied |
| `sh -c 'spikecli c'` | **ran** | -- |

The hook's allow does not override a deny rule (`permission_denials` lists
it), and a deny on an MCP tool's name hides the tool from the model
entirely. But `sh -c` gets past a Bash rule, so **a CLI switch is told,
not enforced**, on every backend; for Claude, a CLI switched off also gets
the two space-form rules (never `:*`, which could catch a longer name), as
a speed bump the page does not call enforcement.

### Codex

| | result |
|---|---|
| a stub added with `-c mcp_servers.spike-codex.command=…` | started |
| the same plus `-c mcp_servers.spike-codex.enabled=false` (and `node_repl.enabled=false`) | not started |
| `-c mcp_servers.cua_repl.enabled=false`, a server not in config.toml | Codex will not start: "invalid transport in `mcp_servers.cua_repl`" |
| `-c 'mcp_servers={}'` | merged, not replaced: every server still enabled |
| an MCP call with no `--approve-for-me` (Agent Voice below Trusted) | `failed`: "MCP tool call requires approval, but approval policy is never" |
| the same with `--approve-for-me` (Trusted) | ran, no question |

So Codex is switched per server with `enabled=false`, named only when its
config.toml has it, read at each turn; Codex's own bundled servers
(`codex_app`, `cua_repl`) are not in that file and not offered. Below
Trusted Codex refuses MCP calls itself; at Trusted they run unasked.

### The scan

`agentvoice tools scan` on this machine (`~/.claude.json` 185 KB, one
Claude server, one Codex server, three curated CLIs on PATH): **3 files read
of 4 tried**, full scan median **9.1 ms** (max 14.0, n=25); from the cache
in the same process 0.22 ms, from the cache file in another process
0.54 ms. The idle poll pays the cached cost; `~/.claude.json` is rewritten
by every Claude session, so a scan follows each turn.

### What strict mode and three switched-on servers cost a turn (S on Sora)

`bench/start_bench.py --agent sora --runs 20 --variants loose,strict,strict3`,
interleaved run by run; Sora is Claude Haiku at Ask (as in §37). `loose` is
the argv before M10 (no `--strict-mcp-config`, so this machine's
`desktop-control` from `~/.claude.json` also starts); `strict` is what the
daemon starts now with nothing found switched on; `strict3` adds three
switched-on servers (`bench/stub_mcp.py`, which answers and does nothing).
Raw: `bench/baselines/m10-strict-mcp.json`. Load average 0.61 at the start
and 1.20 at the end (no test run during it; one 1-second scan timing).

| Sora, 20 runs each | loose (before M10) | strict (M10, none on) | strict + 3 on |
|---|---|---|---|
| cold, median / p95 | 3.06 / 4.41s | **2.49 / 3.60s** | 2.81 / 4.61s |
| warm, median / p95 | 1.47 / 2.42s | **1.41 / 2.27s** | 1.75 / 2.47s |

Strict mode is cheaper, not dearer: 0.57s off the cold median, because the
user's own server is no longer started for every agent; warm, where the
process has already paid for its servers, the two are within noise (0.06s).
Each switched-on server is a process Claude Code waits for: three cost
0.32s cold and 0.34s warm on the median against strict alone, still at or
under the loose median cold. The warm cost was not expected (a warm process
has started them before the turn); likely the larger tool list each turn
carries, possibly noise at n=20 -- not investigated further. No gate rests
on this; it is what a switch costs.

## 45. M11: which skills Claude Code and Codex find by themselves, and how to switch one off

Measured 2026-11-22 on the i7-1185G7 (8 threads) with `claude` 2.1.330
(Haiku) and `codex-cli` 0.171.0, in a scratch folder. Recordings:
`tests/fixtures/skills/spike-m11.json` (replayed by `test_skillscan.py`).
Claude: seven `claude -p` turns with Agent Voice's argv shape
(`--strict-mcp-config`, `--no-chrome`, a `--plugin-dir` holding an
`agentvoice` plugin), reading the init event's `skills` list, and two
with `--tools Skill` asking the model to load one. Codex: `codex debug
prompt-input`, which renders the model-visible prompt without a model call
(no credits), reading its "Available skills" list. **Not checked with a
real Codex turn.**

### What each CLI offers an agent today

| | found by itself |
|---|---|
| Claude Code | every skill in `~/.claude/skills` (top-level links followed), the claude.ai account's synced skills (`~/.claude/skills/synced/<bucket>/<name>`, listed as `anthropic-skills:<name>`), enabled plugins' skills (`plugin:name`), and its bundled ones (/loop, /schedule, /code-review…) -- less what the person's own `skillOverrides` turn off |
| Codex | `~/.codex/skills`, its own `~/.codex/skills/.system`, its plugins' skills, and **`~/.agents/skills`** (with `CODEX_HOME` pointed at an empty folder, Omarchy's links there were still listed) |

So before M11 a Claude agent was offered 35 skills on this machine, Agent
Voice's among them, and a Codex agent 13, whatever its Tools & skills tab
said.

### Switching one off

| | result |
|---|---|
| Claude, `--settings '{"skillOverrides":{"minecraft":"off"}}'` | gone from the init event; the Skill tool answers "Skill minecraft is disabled for model invocation in skillOverrides settings". Without it: "Launching skill: minecraft" |
| the same, with `agentvoice:minecraft` also in the plugin dir | the user's gone, the agent's own copy kept |
| `{"docx":"off"}` (a bare name) | the synced `anthropic-skills:docx` gone too |
| `{"agentvoice:spike-own":"off"}` or `{"spike-own":"off"}` | a `--plugin-dir` skill is **not** switched off this way (so Agent Voice leaves its own skills out of the plugin folder instead) |
| a name that names nothing | ignored, no error |
| Codex, `-c 'skills.config=[{name="omarchy-app",enabled=false}]'` | gone |
| a path selector, `{path=".../SKILL.md",enabled=false}` | gone |
| `{name="pdf"}` against the plugin skill `pdf:pdf` | kept: a plugin skill needs its full `plugin:name` |
| a name off and a path on, for the same skill | off wins |
| config.toml has `[[skills.config]] aaa-one off`, `-c` names `bbb-two` | both gone: Codex merges the two, it does not replace config.toml's |
| a name that names nothing | ignored |

Either way the file stays readable to an agent with file tools: "off"
takes a skill out of what the CLI offers. The page says so.

### The scan, and the plugin folder

`skillscan.scan()` on this machine (5 in `~/.claude/skills`, 14 synced, 4
in `~/.codex/skills`, 3 in `~/.agents/skills`, no plugin): **26 skills,
median 17.4 ms, max 33 ms (n=25)**, load average about 3.9 (a test run
going). Listing names only, which the daemon does when a switch list is
unreadable: 0.68 ms median.

`agentfs.plugin_dir` with 20 skills (10 an agent's own, 10 communal, each a
1.2 KB SKILL.md and a script): **18.0 ms median** (max 22) to build a new
folder; 13.9 ms when it already exists, because every file is read to name
the folder by its content. The daemon builds one only when the folders or
a switch change (the switch list is in its cache key), never on an idle
poll.

What the idle poll pays per agent for its switches (`skillscan.native_off`
with one name off: a full listing of the CLI's skill folders and a stat
per skill, the alias map reused while nothing moved): **1.29 ms median**
for Claude (26 skills here; one 33 ms outlier in 50, the first read of the
plugin settings), 0.93 ms for Codex.

S on `sora` was not rerun: the index a Codex agent is told only ever
shrinks under M11 (a skill switched off leaves it), and Claude's
`--settings` grows by one small JSON key.

## 46. M12: what moving a skill costs

Measured 2026-11-22 on the i7-1185G7 (8 threads), `transfer.move` then
`transfer.undo` 21 times each, in a scratch data folder on the home disk
(btrfs: the fsyncs of each file, the stage folder, both skills folders and
the journal record are real). The script lived in /tmp and is not kept; it
is ten lines around those two calls.

| skill | move, median (max) | undo, median |
|---|---|---|
| 2 files, 1 KB | 17.1 ms (24.6) | 19.7 ms |
| 64 files, about 2 MB (the bound) | 114.5 ms (153.5) | 116.5 ms |

The same on tmpfs: 3.2 ms and 25.3 ms, so most of a small move is the
fsyncs. What the idle poll pays to see whether a transfer was left
unfinished (`transfer.pending()`, one listing of `agents/.transfers`): 72 µs.
A move publishes by one rename, so an agent's next turn sees the skill
either where it was or where it went; the plugin folder for each side is
rebuilt on that turn as for any skill change (§45: 18 ms with 20 skills).

## 47. M13: what moving, combining and listing notes costs

Measured 2026-11-22 on the i7-1185G7 (8 threads), in a scratch data folder on
the home disk (btrfs, so every fsync is real), through `notemoves.move` then
`notemoves.undo` 21 times each, `notemoves.combine` 11 times, `lanes` 11 times
and `notes.list_notes` 21 times. The script lived in /tmp and is not kept: it is
those calls in a loop around `time.perf_counter()`.

| what | median (max) |
|---|---|
| move a one-line note, no history | 16.8 ms (21.7); undo 19.1 ms |
| move a note at the 20,000-character cap with its 20 saved versions | 68.1 ms (78.9); undo 72.3 ms |
| combine five notes of 1,000 characters | 25.6 ms (30.8) |
| `lanes`: nine folders of about 20 notes each | 45.0 ms (59.6) |
| `list_notes`: one folder of 20 notes | 3.8 ms (4.3) |
| `transfer.pending()` (the check `_current` makes before every read) | 68 µs |

A small move costs what a small skill move does (§46: 17.1 ms): the fsyncs.
History is what makes the big one bigger, one fsynced file per version. The
Notes tab reads `lanes` every 8 s and its own folder every 4 s while it is
drawn; each is one `agentvoice` process, whose Python start-up costs more than
the reading itself, and a reading that changed nothing is not applied, so the
cards are not rebuilt.

## 48. M14: what the Agent Voice skill adds to a turn

Measured 2026-11-22 on the installed build (49e527e, first install) with
`bench/preamble_size.py` (sizes only; tokens are characters / 4).

| what | before | after |
|---|---|---|
| Codex, Gemini, Antigravity, Copilot preamble | 6,837 chars (~1,709 tokens) | 7,138 chars (~1,785 tokens): +299 chars, one line saying where the file is |
| Claude Code preamble (the skill loads through the CLI, not the preamble) | 856 chars | 856 chars |
| the skill's own front matter, which Claude Code lists in its own context | n/a | 377 chars (name and description), the body read only when asked |

The first install built a 10,252-character SKILL.md, not the 19,355 the same
generator gives from the checkout: the installed daemon runs from `app/`,
which has no `manifest.json` or `pages/`, so its Settings section was empty.
No test saw it (the suite runs from the checkout). `source_root()` now falls
back to the plugin folder Omarchy loads, and a test lays out `app/` with an
empty ROOT. "S on `sora`" was not rerun: a Claude turn pays for the skill's
front matter only, and no Codex turn was run (Codex is bypassed for this
round).

**Two skills since 2027-01-01** (one agent, built from the checkout): the index text a program
with no skill loader is told is 460 characters, two lines; the front matter Claude Code lists is
886 characters for both. The bodies, read only when asked, are 12.6k and 18.3k characters. Single
questions were put to Claude Code (`claude -p`, a voice agent's role in one line, no other preamble)
while the descriptions were being written. Of sixteen about Agent Voice, nine loaded the right skill
and seven loaded none, all seven on Haiku; three unrelated ones loaded neither. Haiku never loaded one
for "how do I stop you asking me before every file edit" (three tries, the last on the final text) and
gave Claude Code's own shortcut, which is wrong here. Sonnet, asked that once, loaded the guide and was
right. Not measured: a real voice turn, with the whole preamble.

## 49. M15: what opting out of Communal saves, and what an import costs

Measured 2026-11-22 on the i7-1185G7 (8 threads), in a scratch data folder on
the home disk (btrfs, so every fsync is real), through `agentfs.prompt()` (the
adapter's own preamble builder) and `communal_import.plan`/`commit`/`undo` 11
times each. Synthetic Communal: rules and defaults of 1,500 characters each and
three skills; the built-in skill lines (Omarchy, Agent Voice) and found CLIs are
left out, being the same either way. The script lived in /tmp and is not kept.

| main agent's program | takes Communal | opted out | change |
|---|---|---|---|
| Claude Code | 3,941 chars | 856 | −3,085 (rules and defaults; its skills load beside the prompt) |
| Codex | 4,506 | 856 | −3,650 (and the three-skill index) |
| Gemini | 4,506 | 856 | −3,650 |

Opting out can only shrink the prompt, as the plan said; confirmed. "S on
`sora`" was not rerun: the real Communal folder on this machine is empty, so
opting Sora out changes nothing she is sent today (`agents prompt sora`: 1,346
characters either way).

| an import of | dry run, median (max) | commit | undo |
|---|---|---|---|
| 2 texts and 1 skill (2 files) | 1.2 ms (3.9) | 32.7 ms (37.9) | 30.3 ms (35.6) |
| 2 texts and 20 skills (40 files, about 160 KB) | 5.0 ms (5.6) | 151.3 ms (169.4) | 48.5 ms (51.0) |

A commit is a skill copy per skill (§46: 17 ms for a small one) plus two text
writes; an undo renames each skill aside and then removes it. `agents prompt`
itself: 3.1 ms in-process (the page pays a Python start-up on top, as for every
`agentvoice` call).


## 50. M16: what showing "what is running" costs

Measured 2026-11-22 on the i7-1185G7 (8 threads), scratch XDG folders under
/tmp, the venv's Python. Scripts lived in /tmp and are not kept.

**The hook's audit line.** A recorded decision costs the hook 1.6 ms median
(1.4–2.0 over 21 fresh processes) when decide() has already read the level,
as every level, asked and refused path has: 0.6 ms to read the level again
(the line records the level in force when the decision was written) and
0.2 ms for the append under the lock, plus the import of `audit`. Measured
end to end on a call refused without asking (`mcp__found__x`, the shortest
recorded path that needs no card), a whole hook process went from 142–143 ms
(M15's hook, in a worktree) to 146–147 ms (median of 15, two rounds each).
A tool that is simply free (Read without a secret, TodoWrite, the notes
reads) writes no line and pays nothing. With the lock held by another writer
the record gives up after 0.5 s and the decision is unchanged (tested).

The first number tried was 43 ms, and it was a real cost: reading the level
imports `runtime`, which takes about 40 ms even with bytecode cached, and an
"allow all in this chat" decision reaches the grant without ever importing
it -- so every call allowed that way would have paid it. The line now reads
the level only when decide() had already loaded the settings code, or when a
person was asked (the wait dwarfs it); on the chat path the level is left
out, being nothing that path depends on. Measured again after the change, a
recorded decision on a path that had not imported it costs the import of
`audit` and the append: under 2 ms.

**The daemon's record.** `publish_runinfo` rebuilds every agent's record when
something visible moved (a turn, a session, a launch, a ring line) and at
most every 10 s otherwise; it writes only when the record differs. A rebuild
for a Claude Code agent (1,500-character rules, defaults and instructions,
eight roster lines) and a Codex agent, with a 40-line ring, written to
tmpfs: 2.6 ms median, 3.5 ms p95, over 200 runs. Codex's line reads
config.toml each time, as its turn does.

**The page's read.** `agentvoice agents runinfo ID --json` is a Python
process: 206 ms median (11 runs) with a published record and bytecode
cached, 293 ms when nothing is published (it then works out the program
from the settings, which imports the endpoint code: 94 ms of it). The tab
reads it every 5 s, and only while the overlay is open on that tab: about
4% of one core while somebody is looking at it, nothing otherwise. The
prompt (`agents prompt`) is read when the tab opens and after a change, not
on the timer.

The first version read the decisions with `audit.read()`, which parses both
audit files whole: with each at its 1 MB rotation size, 87 ms a read, every
5 s. It now reads the last 256 KB of each and parses only lines naming a
permission: 1.2 ms over the same two full files (median of 11).

## 51. M17: what checking launch extras costs

Measured 2026-11-22 on the i7-1185G7 (8 threads), scratch XDG folders under
/tmp, the venv's Python. Scripts lived in /tmp and are not kept.

**At launch, in the adapter.** `launch_extras.checked` -- every element of
an agent's extra flags judged against its program's list, its words and the
shape rules -- costs 23 µs median (24.5 p95, 2,000 runs) for four flags and
88 µs for the sixteen allowed; it runs when a process starts (Claude Code's
warm process, once per idle period; Codex, once a turn), beside a process
start of about a second. `popen_env`, the daemon's environment with an
agent's variables on top, checked: 221 µs. An agent with no extras pays
neither: `_extras_argv` returns at once and Popen is handed `env=None`, as
before M17.

**On the idle poll.** The daemon hands each idle agent its launch settings
on every poll (`apply_launch`). The environment file is read only when its
stat changed: `env_for` costs 23 µs from the cache and 36 µs re-read (a
one-key file), so eight agents cost well under a millisecond a poll.

**On the page.** `agentvoice agents flags check PROGRAM` (one Python process
judging the saved flags and the one being typed, 250 ms after the last
keystroke) and `agents env ID list --json` (names only): 243 ms median each
(15 runs, max 292 and 311). The flag check runs only while the tab is open
and something was typed or saved; the names are read when the tab opens and
after each change. Nothing polls.

## 52. M19: what naming a chat, and searching 1000, cost

Measured 2026-11-23 on the i7-1185G7 (8 threads), the venv's Python,
scratch folders under /tmp. Scripts lived in /tmp and are not kept.

**The name-and-summary side turn, Claude Code.** Built by
`chat_names.make_side` over `adapters.load`, exactly as the daemon builds
it (level ask, `--tools ""`, `--strict-mcp-config`, no session kept, no
personality), Claude Code 2.1.330 on its default model, two synthetic
chats of three exchanges that open with the same sentence: **2.2 to 3.0 s
a turn, median 2.4 s** (12 turns, from sending to the reply read; a cold
process every time, since the side adapter is thrown away). Every reply
was the two lines asked for; the two chats were named "Yellowing Lower
Leaves on Tomato Plants" and "Laptop battery drain during Linux suspend",
never by their shared first words. With the first prompt (summary "at most
25 words") 2 of 6 summaries ran past 160 characters and were cut; with "at
most 20 words" none of 6 did. One run's replies are replayed in
`tests/test_chat_names.py`. A heavier model on the agent (the side turn
uses the agent's own) will be slower; not measured. Codex, Gemini,
Antigravity and Copilot are refused (no turn with no tools), so they cost
nothing; a plain endpoint was not measured (none configured here). At the
cap of ten an hour that is at most about 30 s of an agent's time an hour.

**Search over 1000 chats** of ten exchanges each (8.4 MB on disk, half
with a written name and summary), 21 runs in process, 15 through
`agentvoice chats search --json` (what the page runs):

| | in process, median / p95 | CLI, median / p95 |
|---|---|---|
| M18's scorer, a query most chats match | 374 / 425 ms | 588 / 625 ms |
| M19's scorer, the same query | 177 / 183 ms | 283 / 305 ms |
| M19, a word no chat holds | 141 / 150 ms | 240 / 250 ms |
| M19, `garden agent:sora after:7d` | 40 / 49 ms | 339 / 380 ms (the settings read for names) |

The time went on splitting every exchange into words (23 regex passes per
chat building sets of every word). M19 joins a chat's text once, skips a
chat that does not even contain the word as a substring, and looks for the
word with one boundary-anchored `re.search` instead of building the set;
the result is the same scorer (the tests that pinned M18's ranking pass
unchanged). What is left is reading and parsing 8.4 MB of JSON (about
90 ms) and starting Python. **No index file**: at 1000 chats a search
answers in under a third of a second, after the box's 250 ms pause, and
this machine has 40 saved chats. The settings are imported for agent names
only when the query holds `agent:`.

## 53. M20: what an agent's chat search costs

Measured 2026-11-23 on the i7-1185G7 (8 threads), the venv's Python, a
scratch folder under /tmp; the script lived in /tmp and is not kept. 1000
synthetic chats of ten exchanges each (11.7 MB on disk, half with a written
name and summary), owned in turn by Theo, Sora and Hazel, one in ten of the
others' shared with Theo, so Theo's `own` scope holds about 400 of them.
`chat_search.answer` was called exactly as the daemon calls it -- both
checks, the settings read twice, every hit reloaded and judged again, the
audit line written -- 21 runs each:

| | median | p95 |
|---|---|---|
| `own`, a query most chats match ("garden tomato") | 81 ms | 94 ms |
| `own`, a word no chat holds | 61 ms | 64 ms |
| `own`, `garden agent:sora after:7d` | 55 ms | 58 ms |
| `all`, "garden tomato" | 170 ms | 181 ms |
| `all`, a word no chat holds | 128 ms | 134 ms |
| `all`, `garden agent:sora after:7d` | 115 ms | 122 ms |
| the Chats page's own search of every chat, same store | 159 ms | 191 ms |
| `own` "garden tomato" over a real `calls.sock` (send to answer) | 98 ms | 107 ms |
| `chats_read` of a 2000-exchange chat, from 1 / from 1990 | 8.6 / 7.8 ms | 8.8 / 8.0 ms |

`own` is *faster* than the page's search, not slower: the visibility check
runs first, on the index entry, so the 600 chats Theo may not see are never
opened, let alone scored. `all` costs what the page's search costs plus the
second check (ten files reloaded) and the answer's formatting, about 10 ms.
The socket adds about 15 ms. A search answer with ten hits was about 5,000
characters; a read is capped at 8,000 characters of chat. At the rate limit
(20 chat calls a minute per agent) the worst an agent can spend is about
3.5 s of one core a minute on `all`. No index file, as in §52.

## 54. M21: what keeping the Overview's numbers costs

Measured 2026-11-23 on the i7-1185G7 (8 threads), system Python 3, a
scratch data folder under /tmp on the same btrfs as `~/.local/share`, with
`bench/stats_cost.py` (three runs; nothing real read or written):

| | median | p95 |
|---|---|---|
| `stats.record_turn` at the end of a turn (three waits), 200 into one day | 0.80–0.91 ms | 0.98–1.36 ms |
| `stats.record_wake` (in the frame loop, on the wake frame) | 0.91–1.10 ms | 1.01–1.65 ms |
| `stats.record_rejection` | 0.91–1.09 ms | |
| `stats.summary(7)` over seven days of 200 turns (the Overview's read) | 2.8–3.1 ms | 3.3–5.0 ms |

Each write is a lock, a read, a JSON parse and dump and an atomic rename of
one small file; no fsync. Under a millisecond at the end of a turn that
took seconds, and one millisecond on the frame a wake is accepted (a frame
is 200 ms, and the wake chime follows it).

**Size.** After 200 turns from three agents, 60 wakes and 15 rejections the
day file is **4,727 bytes**, about half of it the 200 turn ids kept for
counting each turn once. Kept 90 days: about 425 KB at that rate.

**Memory figure against `ps`.** `stats.memory()` on the running daemon
(pid from `$RUNDIR/pid`): 1160 MB; `ps -o rss=` 1,187,516 kB = 1159.7 MB.
Its agents at that moment: two processes, both zombies (0 kB). Reading every
process's `/proc/PID/stat` and the descendants' `status` (368 processes
visible) costs **10.1 ms median, 11.7 ms p95**; the daemon does it at most
every 30 s, on the idle poll only.

## 55. M22: what each wake decision catches, lets through and costs

Measured 2026-11-23 on the i7-1185G7 (8 threads) with `bench/wake_modes.py`:
the daemon's own `Pipeline` (sherpa-onnx at the shipped 15%, the second
check with Vosk and Whisper base.en, every other value the shipped default),
fed 200 ms a frame, the frame loop simulated in real time (a frame waits for
the one before it, so a slow second check delays the wake by what it costs).
Phrase "theo", agents "sora" and "hazel". Six Piper voices (alan, cori, amy,
lessac, ryan-high, ryan-medium) at -16 and -24 dBFS over -60 dBFS noise, as
the automatic wake test makes them: 96 clips that must wake (five bare
names, "Theo, you there?", two requests said in one breath) and 204 that
must not. A fresh spotter stream for every clip. Synthesized speech, not a
person in a room: compare the decisions with each other.

| | first only | either stage (default) | both must agree |
|---|---|---|---|
| true accepts | 60/96 | **77/96** | 48/96 |
| bare names ("Theo.", "Hey Sora."…) | 32/60 | 46/60 | 23/60 |
| one-breath requests ("Theo, what time is it?") | 20/24 | 20/24 | 18/24 |
| distractor accepts | 34/204 | 40/204 | **8/204** |
| — sound-alikes (Video, Cleo, Story, Rodeo…) | 1/108 | 2/108 | 0/108 |
| — words that start like a name (Theodore, Theology, Hazelnut) | 14/36 | 19/36 | 8/36 |
| — a name inside a sentence ("I was telling Theo about it") | 19/36 | 19/36 | 0/36 |
| — ordinary talk | 0/24 | 0/24 | 0/24 |
| wake after a bare name ends, median / p95 | 0.50 / 0.72 s | 1.14 / 1.55 s | 1.24 / 1.52 s |
| added over either stage, when the spotter woke it there (35 clips) | — | — | **+0.79 s median, +1.14 s p95** |
| added over either stage, when the second check woke it there (13) | — | — | +0.00 s |
| CPU for the 300 clips | 34 s | 426 s | 710 s |

No wrong agent was woken in any mode.

**What "both" costs in wakes.** Of the 29 clips either stage woke and both
did not, 17 were names the spotter never heard and the second check rescued:
that is the definition of the mode. 7 were spotter hits Vosk did not agree
with, 2 had too little speech before the hit for the second check to judge
(under 300 ms), 2 ran past three words after the name and 1 Whisper turned
down. Every one is a "held, then dropped" in the stats and on the HUD.

**What it buys.** Five false wakes in six: every name inside a sentence (the
spotter fires on "Theo" in "I was telling Theo about it" 10 times out of 12;
the second check hears that the sentence does not open with the name), all
the sound-alikes, and over half the words that start like a name. The 8 left
are two "Theodore" by one voice and six "Hazelnut", which Whisper itself
writes as "Hazel".

**The tail.** `CONFIRM_TAIL_FRAMES` is how long a spotter hit waits before
the second check hears the speech up to it. 1 and 2 frames were tried so
that a word which only starts like a name would be heard to its end: they
stopped exactly the same 8 distractors as 0, caught 5 fewer real wakes (43
of 96; the extra speech pushed one-breath requests past the trailing-word
rule, 13 of 24 against 18) and added 0.96 and 1.18 s against 0.79. Shipped
at **0**: the hit is judged on its own frame.

**Where the time goes.** The added 0.8 s is one Whisper transcription of a
short burst (faster-whisper pads it to its 30 s window; §24), on the frame
the spotter fired. Frames queue while it runs, so nothing said meanwhile is
lost. Three second checks across the three "both" runs (900 clips) took
far longer: one 4.6 s ("Sora, open the browser please", which still woke),
and two hit the 10 s timeout on "Ask Hazel when she gets back" and were
dropped as held. Not traced further; most likely Whisper running on over a
short burst. The same timeout already applies to the second check's rescue
in either mode, and while it runs the frame loop waits. The CPU is that transcription, once
per spotter hit; nothing is added while nobody speaks.

So the Listening page offers "Both must agree" with "about 0.8 s later than
the spotter alone, and only names both stages hear" beside it, and the
default stays either stage.

## 56. M23: how fast the gate follows the room, at slow, normal and fast

Measured 2026-11-23 on the i7-1185G7 with `bench/gate_speed.py` (seed 23;
seed 5 gave the same numbers within 0.8 s): the daemon's own `NoiseFloor`,
fed 200 ms frames the way the frame loop feeds it in the wake phase, over
synthetic noise. "Settled" is the first moment after a step from which the
floor stays within 1 dB of the new room's median, counted from the step.
The three speeds are the page's presets, `noise_floor.SPEEDS`, in dB/s:
slow rises 0.2 and falls 1.5, normal 0.5 and 3.0 (the rates the gate always
had), fast 1.5 and 8.0.

| a 10 dB step at -50 dBFS | slow | normal | fast |
|---|---|---|---|
| fan (pink noise above 20 Hz), louder | 56.8 s | 31.2 s | 20.2 s |
| fan, quieter | 20.4 s | 17.6 s | 16.0 s |
| music (chords, level swinging frame to frame), louder | 48.0 s | 24.0 s | 15.8 s |
| music, quieter | 24.8 s | 24.8 s | 24.8 s |

**The window, not the rate, sets the floor of those numbers.** The floor
chases the median of the last 30 s of room (§27), and a median moves only
once the new level is most of the window: for about 15 s after a step
nothing happens, at any speed. The rates decide how fast it catches up after
that, which is why rising (10 dB at 0.2 to 1.5 dB/s) spreads the three
speeds out and falling (at 1.5 to 8 dB/s) barely does. Music's frame-to-frame
swing makes its median turn later still, so going quieter took 24.8 s at all
three. A shorter window would make "fast" faster, and would let more of a TV
or a conversation into the floor; it was left at 30 s (the plan names only
the two rates). Open issue in phaseM23notes.md.

**Talk does not teach it, at any speed.** A burst at a speaking level
(-26 dBFS) in a -50 dBFS room, fed to the floor as if the wake phase had let
it through (someone else talking, a call across the room). The gate before
it, and its highest point during and after:

| talk | slow | normal | fast |
|---|---|---|---|
| 3 s | -40.0 → -40.0 | -40.0 → -40.0 | -40.0 → -40.0 |
| 8 s | -40.0 → -39.9 | -40.0 → -39.9 | -40.0 → -39.9 |
| 14 s | -40.0 → -39.3 | -40.0 → -39.3 | -40.0 → -39.3 |

The same median keeps it there: talk shorter than half the window is the
upper tail of the window, not its middle, so the rate never comes into it.
`tests/test_gate_speed.py` holds this at the fastest rates allowed (3.0 and
10.0 dB/s). The plan's risk, "a fast gate learning speech", is closed by the
window and by what the loop feeds it (the wake phase only, never a capture,
never while it speaks or chimes, never while locked), not by the slider's
bounds.

So the page's hints say "about a minute / 30 s / 20 s to follow a room that
gets 10 dB louder; quieter in about 20 / 18 / 16 s", and its help says that
talk shorter than about 15 seconds never moves the line. Synthetic noise,
not a recorded room.

## 57. M27: what a warm Claude process says between turns, and how fast a finish is announced

Measured 2026-11-23 on the i7-1185G7 (8 threads), Claude Code 2.1.330, the
installed build (3bec4a3 for the five timed runs, ca3a9a4 for the lock run),
the main agent Theo (Claude Code, Opus, Trusted), the machine's own speakers
and Piper voice, Omarchy's notifications not silenced.

**The spike** (Haiku, scratch folders, recorded in
`tests/fixtures/background/`). After a turn that started background work had
ended, with nothing written to stdin:

| | started | turn's result | finish read | its own turn's init | first words | its result |
|---|---|---|---|---|---|---|
| `sleep 20; echo …` | 2.31 s | 3.12 s | 22.32 s | 22.37 s | 23.24 s | 23.41 s |
| background sub-agent | 2.37 s | 3.41 s | 24.77 s | 24.79 s | 25.69 s | 25.90 s |
| race (written at the finish) | 2.43 s | 3.29 s | 17.44 s | 17.55 s | 18.55 s | 18.84 s, then ours |

Every finish was followed within 0.1 s by a whole turn the CLI took by itself.
Before M27 nothing read those lines, and the next turn took that `result` for
its own.

**Finish to notification and finish to speech, five typed runs** (`sleep 20;
echo m27-live-N` in the background through `agentvoice type main`, two
minutes apart). "Finish" is when Agent Voice read the CLI's
`task_notification`; the notification is shown when the CLI's own turn about
it has ended (its words are what is said), and speech is the speaker's first
sound:

| run | to notification | to first sound | said |
|---|---|---|---|
| 1 | 3.37 s | 4.33 s | 140 chars |
| 2 | 2.39 s | 3.27 s | 81 |
| 3 | 3.44 s | 4.39 s | 140 |
| 4 | 2.63 s | 3.36 s | 80 |
| 5 | 5.87 s | 6.85 s | 78 |
| **median** | **3.37 s** | **4.33 s** | |

Almost all of it is the CLI's own turn (its first token ~1–3 s on Opus); the
notification itself returns in tens of milliseconds (a crew event, which needs
no model, was shown 0.06 s after its task ended), and the first sound follows
the notification by 0.7–1.0 s (Piper). Also seen: 2.49/3.90 s (the first run,
on ce50b5f), 2.51/3.33 s (after `agentvoice lock` had lapsed), and 2.30 s to
the notification with the lock held, when nothing was said.

**A delegated task** (Theo → Sora, `report_back`): notification 0.06 s after
Sora's task ended; Theo's fixed line 8.92 s after, because Sora's own reply
opened its follow-up window first, which an announcement waits out.

**What it costs**: no process and no model call of its own. The pump is one
thread per warm Claude process, blocked in `readline`; the queue and the
checks are in memory; `omarchy-shell notifications isDnd` (measured 17 ms) and
`notify-send` run only when there is something to announce. A warm process
holding background work is kept past the five idle minutes, up to 30, which
holds its ~230 MB (the figure in claude_code.py's own header) for that long.

## 58. M31: what reading the skills costs, after the redesign

Measured 2026-11-28 on the i7-1185G7, load 1.3 to 1.8, against the real
machine's skills (37 found by Claude Code and Codex, three agents: Theo and
Sora on Claude Code, Hazel on Codex). The installed daemon was running.

- `agentvoice agents catalog main --json` (what Agent details reads for
  its Tools & skills tab), 7 runs alternated with the same command from
  `git archive 963e738`: **median 0.441 s at M31, 0.525 s at 963e738.**
  M11 to M30 scanned the skills twice per read (`scan()` for the agent's
  own view, then `lanes()`, which scans again for every lane); M31 scans
  once and hands that scan to `grouping()`.
- `agentvoice skills communal --json` (what Communal → Skills reads): the
  scan itself 29.8 to 33.4 ms over three runs; 19 rows, 6 communal (two by
  the automatic rule, four added by the user during the live check).

No claim about the pages' own drawing time: not measured.

## 59. A second speech engine: four tried, Supertonic kept

Measured 2026-11-28 on the i7-1185G7 (four cores, eight threads), with the
installed daemon running, through the sherpa-onnx 2.0.1 already in the venv.
Why: Piper's pinned catalogue has one male voice at high quality
(`ryan-high`), and two agents wearing it cannot be told apart by ear. The
only other English `high` model upstream, `libritts-high`, is 904 numbered
speakers in one file and was ruled out by the user.

Speed is seconds of audio per second of rendering, on the same three
sentences (16, 93 and 172 characters), best of three, model warm:

| engine | short | medium | long | says unknown words |
|---|---|---|---|---|
| Piper `ryan-high` | 2.0x | 2.2x | 2.0x | yes |
| Supertonic 3 int8, 2 threads, 5 steps | 1.8x | 2.7x | n/m | yes |
| Supertonic 3 int8, 4 threads, 5 steps | 1.3x | 2.1x | 2.4x | yes |
| Kokoro v1.0 fp32, 4 threads | 0.9x | 1.1x | 1.1x | **no** |
| Kokoro v1.0 fp32, 8 threads | 0.7x | 0.8x | 0.8x | no |
| Kokoro v1.0 int8, 4 threads | 0.2x | 0.3x | 0.3x | no |
| Pocket TTS fp32, 4 threads | 0.9x | 1.0x | n/m | yes |
| Kitten nano v0.8 fp32, 4 threads | n/m | n/m | 4.5x | **no** |

(n/m: not measured. The Supertonic rows use two slightly different short
sentences, 1.7 s of audio; the others 0.9 to 1.4 s.)

- **Kokoro and Kitten skip words.** This sherpa-onnx build will not run
  either without a pronunciation list ("No lexicon available"), and with
  Kokoro's own 178,401-word list it logs `OOV word skipped` and says
  nothing for the word: "Still just Ryan. Juno asked Theo about Omarchy."
  came back from Whisper base.en as "Still just Juneau asked about." Kitten
  was only made to run by borrowing Kokoro's list, and dropped phonemes it
  has no token for as well. An assistant that silently leaves out the names
  in a sentence is not usable, however good it sounds.
- **Pocket** said every word but renders at the speed it plays, so a reply
  would start a sentence late and never get ahead; it also needs a
  recording to copy, and was only run with its bundled female one.
- **Supertonic** reads characters, so no word is skipped: the same sentence
  came back with "Ryan", "Theo" and "Omarchy" from all five male voices
  ("Omarchi"/"Omakshi" in three, which is Whisper spelling a word it does
  not know).

**Threads and steps** (Supertonic, short 1.7 s / medium 6.6 s sentence,
seconds to render, best of two):

| threads | 2 steps | 3 steps | 5 steps (default) | 8 steps |
|---|---|---|---|---|
| 1 | 0.65 / 2.00 | 0.89 / 2.75 | 1.40 / 4.22 | 2.18 / 6.38 |
| 2 | 0.48 / 1.22 | 0.64 / 1.67 | **0.97 / 2.45** | 1.54 / 3.72 |
| 4 | 0.55 / 1.52 | 1.03 / 2.87 | 1.31 / 3.03 | 1.91 / 4.43 |

Two threads is fastest at every step count, so `supertonic.THREADS = 2`.
Time is linear in steps, but 2 and 3 steps garbled a sentence of numbers
badly ("112 tests passed on November 28th, 2026" came back as "one of the 12
tests has done another 1-8, 2-0-0-6" at 2 steps and "1010 tests passed on
November 20th, 2020" at 3), so `STEPS` stays at the model's default of 5.
The cost against Piper is the first short sentence: 0.97 s here, 0.58 s for
`ryan-high`.

**Digits are where it goes wrong, and words are not.** Eight sentences,
each rendered by Piper `ryan-high` and by Supertonic (M2 at 5 and 8 steps,
M1 at 5), transcribed by Whisper base.en. Piper came back right on all
eight. Supertonic, given digits:

| text | heard (M2, 5 steps) |
|---|---|
| Open runtime.py at line 1716. | Open run time, PI at line 716. |
| It cost $3.50, which is 15% less than before. | It costs $3, which is 15% less than before. |
| All 4,920 tests passed in 5 minutes and 46 seconds. | All full-houser 920 tests passed… |
| The file is 128.7 megabytes, and version 2.0.1 is installed. | The file is 128, 7 megabytes… |
| Commit 9e2f94c is on the dev branch. | Commit 9-2F94C is on the dev branch. |

Small whole numbers were right ("10 voices, 5 male and 5 female"). The same
first sentence with its numbers written out ("runtime dot py at line one
thousand seven hundred sixteen") came back as "Open runtime.py at line
1716." from all three, and "three dollars and fifty cents, which is fifteen
percent" as "$3.50, which is 15%". So `supertonic.spoken()` writes money, percentages,
decimals, versions, grouped and plain numbers, ordinals, clock times, and
the dots, slashes and underscores of file names as words before the model
sees them. Through the real path afterwards (`voices.fetch` into an empty
folder, `Speaker("supertonic_m2-high")`, `_render`, speed 115%), all five
came back right, the commit as "92 if 94C", at 2.1 to 2.5x realtime:

    1.80s for 4.04s | Open runtime.py at line 1716.
    2.20s for 4.84s | It costs $3.50, which is 15% less than before.
    2.26s for 5.45s | All 4,920 tests passed in 5 minutes and 46 seconds.
    1.50s for 3.17s | Commit 92 if 94C is on the dev branch.
    2.59s for 6.41s | The file is 128.7 MB and version 2.0.1 is installed.

**The download**: 128,774,318 bytes, sha256 `82fa96f9…432c427`, equal to the
release's own `checksum.txt`; 67 s through `voices.fetch` including the
unpack, 145MB on disk for the seven files kept. Loading the model took 1.3 s.
The speaker numbers are F1 to F5 then M1 to M5 (`generate_voices_bin.py`
sorts the style files); the median pitch of a sample from each agrees: 160
to 193 Hz for 0 to 4, 85 to 131 Hz for 5 to 9 (`ryan-high`: 131 Hz).

Not measured: how it sounds. Every figure above is speed or a transcript;
nobody has yet listened to it inside a live turn, and memory held by the
loaded model was not read.

## 60. Supertonic broke once Vosk was loaded: libvosk answers for libstdc++

Found 2026-11-28 from the journal: Juno (the only agent on a Supertonic
voice) ended three turns that day with `agent error: unknown`, and the spoken
apology then failed with `RuntimeError: random_device could not be read`,
once with `Bad file descriptor` and twice with `Resource temporarily
unavailable`. Nothing was wrong with the agent: the speaker raised mid-reply.

Traced with gdb, since strace was not installed. sherpa-onnx builds a
`std::random_device("default")` on the stack for every sentence. Alone, that
resolves to the system libstdc++ (gcc-libs 16.2.1), which picks `rdseed`
and never touches a file. But `libvosk.so` statically carries an older
libstdc++ and *exports* it (`nm -D` shows `_M_init`, `_M_getval`, `_M_fini`),
and vosk's cffi loads it into the global symbol scope. The system library is
not in that scope, so its old-ABI `_M_init` forwarded to the new-ABI one
through the PLT and landed in libvosk's copy, which initialises the object
the older way. The system `_M_getval` then read fields that were never set:
a stray descriptor (EBADF, or EAGAIN when the number was a non-blocking
socket) or a stray function pointer.

Reproduced outside the daemon with the installed venv: `import vosk` then
eight Supertonic sentences dumped core; without vosk all eight spoke. With
the system libstdc++ opened `RTLD_GLOBAL` before vosk, three runs of eight
spoke clean. `daemon/native_libs.py` does that, and `import_vosk()` is now
the daemon's only way in (`tests/test_native_libs.py`).

Not checked: why Piper voices never hit it. The bench scripts still import
vosk bare; none of them loads sherpa-onnx.

## 61. Whether the main agent's wake phrase may follow its program's name

Measured 2026-12-06 on the i7-1185G7 for the walkthrough plan (W3), which
names a fresh install's main agent after its program ("Claude", "Codex",
"Gemini", "Copilot", "Antigravity") and lets the wake phrase follow ("hey
claude") only for a name measured here. `bench/wake_names.py` does it:
§23's recipe, so every installed Piper voice (alan, cori, amy, lessac
medium and high, ryan medium and high), at -20 and -28 dBFS over -60 dBFS
noise with a 0.6 s lead and 1.2 s tail, 770 clips. Each name has 42 clips of
its own ("Hey N", "Hey N, what time is it", "Hey N, open the browser").
There are 560 negatives: sound-alikes of every candidate, said alone and
after "hey" ("Hey Kodak", "Hey Germany", "Hey copy that"), plus twelve
ordinary lines. Each candidate was scored as the only phrase, through the daemon's own
`feed_wake`: Vosk at the shipped defaults (gate -38 dBFS, confidence 0.70,
vosk-model-small-en-us-0.15) and sherpa-onnx 2.0.1 at the shipped 0.15
(kws-zipformer-zh-en-3M). Whisper's second check (§24) was not in the path.

The rule was written into the script before the first run. A name passes on
an engine when it is detected in at least as many of its own clips as "hey
computer" is in its own, less two, and false-wakes on no more negatives
than "hey computer", plus two. It keeps its own phrase when it passes on Vosk,
which a fresh install uses, and on sherpa-onnx wherever sherpa's lexicon has
the word.

| name     | Vosk detected | Vosk false | sherpa detected | sherpa false | default phrase |
|----------|---------------|------------|-----------------|--------------|----------------|
| computer | 40/42         | 89/560     | 38/42           | 0/560        | (the baseline) |
| claude   | 42/42         | 94/560     | 28/42           | 4/560        | hey computer |
| codex    | 40/42         | 93/560     | not in lexicon  | --           | hey computer |
| gemini   | 42/42         | 46/560     | 33/42           | 0/560        | hey computer |
| copilot  | 39/42         | 96/560     | 14/42           | 0/560        | hey computer |
| antigravity | in neither lexicon | --  | --              | --           | hey computer |

**No name passes, so every program keeps "hey computer"** and only the name
follows (`ui/DefaultName.js`, `PHRASE_FOLLOWS` empty;
`tests/test_default_name.py` holds the two equal).

What fails, and by how much:

- **Claude** fails on both engines: on Vosk by five false wakes (all of them
  on "Hey cloud", "Hey Claudia" and the like), and on sherpa by ten misses
  and four false wakes on "Hey Claudia".
- **Codex** misses nothing on Vosk but has four more false wakes than the
  baseline. sherpa's lexicon has no "codex", so on that engine it would fall
  back to Vosk anyway.
- **Gemini** is the best of all on Vosk, with half the baseline's false
  wakes, but sherpa missed five more of its clips than the baseline (33
  against 38), three past the slack.
- **Copilot** fails on both engines. sherpa heard 14 of 42.
- **Antigravity** cannot be a phrase at all: neither lexicon has the word.

Vosk's false wakes are nearly all "hey" followed by any two-syllable word.
Its closed grammar maps the word onto the phrase, and each of those lines
false-woke every candidate 10 to 14 times in 14. That is why all five
candidates sit within a few of 89. A slack of two wakes in 560 is tight against that much noise, and Claude's
and Codex's Vosk failures are only three and two past it. The rule was
fixed before the run, so it stands as written. Loosening it now would be
choosing the answer after seeing it.
Synthesized speech is not a person in a room: like §22-24, these numbers
compare phrases with each other and are not detection rates.

## 62. Multi-agent M1: what a card per agent costs the state file

Measured 2026-12-08 on the i7-1185G7 (8 threads), the venv's Python, a
scratch `XDG_RUNTIME_DIR`, with `bench/card_payload.py`: the real
`Daemon._compose` and `StateFile` of a checkout, four agents (the main one
and three extras) held busy, and a scripted 74-second timeline on a
simulated clock -- each agent starts thinking two seconds after the last (a
60-character request), says a progress line every four seconds while it
waits, then speaks eight sentences two seconds apart (a reply growing to
about 600 characters), one agent at a time. Writes are counted after
`StateFile`'s own deduplication. "Before" is commit 618afdf, the
`multi-agent` branch just before M1, run by the same script from a
separate checkout; "after" is M1. The sticky fields (`crew`,
`agent_files`, `model_lists`: about 4 KB in the live state file here, 7 KB
in all) are the same in both and are not in these sizes, since the script
never calls `publish_agent`.

| | writes | per second | bytes p50 | bytes max | per publish call |
|---|---|---|---|---|---|
| quiet room, 618afdf | 42 | 0.6 | 481 | 726 | 53 µs |
| quiet room, M1 | 70 | 0.9 | 2,107 | 3,494 | 173 µs |
| quiet room, words ×3, 618afdf | 42 | 0.6 | 1,095 | 1,828 | 59 µs |
| quiet room, words ×3, M1 | 70 | 0.9 | 4,533 | 7,952 | 179 µs |
| level meter moving, 618afdf | 379 | 5.1 | 440 | 745 | 43 µs |
| level meter moving, M1 | 407 | 5.5 | 2,126 | 3,513 | 91 µs |

"Level meter moving" adds the run loop's meter publishes at its real rule
(a frame every 100 ms, written when the level moves more than 1.5 dB) over
a random walk between -70 and -20 dB: about five a second, the same before
and after. The extra writes after are the sentences of the three agents
not on the single line: before, their publishes changed nothing in the
payload and were dropped as duplicates; now each one changes its card.
The per-call times are single runs on a desktop under other load: read
them as "a tenth to a fifth of a millisecond", not to the microsecond.

The worst case is bounded by the cap: four cards each with a 1,200-character
transcript and reply, and the shown one's 1,200-character kept answer, is
about 11 KB of card text per payload, so at five writes a second about
55 KB/s to tmpfs for as long as four agents talk at length. Nothing was
throttled: the plan's rule was to throttle the level publishes, never a
state change, if the numbers asked for it. Leaving out the sticky fields,
the readout part goes from 0.3 to 2 KB/s in a quiet room and from 2.2 to
12 KB/s with the meter moving; with them (about 4 KB on every write, before
and after) from roughly 23 to 34 KB/s. That did not ask for it.

## 63. M7a: whether each agent's name is found inside an open window

Measured 2026-12-08 on the i7-1185G7 (4 cores / 8 threads, 62 GB, no GPU)
for M7a of the multi-agent plan. Inside an open-mic or follow-up window the
wake engine is not fed, so a name moves a sentence only when `crew.route()`
finds it at the start of Whisper's transcript; anything else goes to whoever
the window was for (plan F7, review finding 10). `bench/window_names.py`
measures, per configured name and per window kind, how often "NAME,
sentence" comes out of the daemon's own window path with the name found.

**Every clip is synthesized**, not recorded: the eight installed Piper
voices (alan, cori, amy, lessac medium and high, ljspeech, ryan medium and
high; piper-tts 1.8.0), each name said in three sentences ("N, what's the
status of the build?", "N, can you look at the failing test in the settings
page?", "N, go ahead and commit that."), at three levels (-20 and -28 dBFS
speech over -60 dBFS white noise, and -28 over -45), Piper's speaking rate
drawn from 0.9 / 1.0 / 1.1. That is 72 clips per name per window kind, 720
in all, plus 144 with no name in them (six sentences, four of them opening
on a word a miss was written as: "So, ...", "Do you know ...", "Feel free
...", "June is ..."). Piper says the names the ordinary way (its phonemes:
θˈiːoʊ, sˈɔːɹə, hˈeɪzəl, dʒˈuːnoʊ, sˈeɪdʒ). A pass here says Whisper can
write the name when a TTS voice says it; a fail is a real fail.

The path is the daemon's, read from the person's settings through
`runtime.Config` (read only): names `theo` (the main wake phrase), `sora`,
`hazel`, `juno`, `sage`; transcription **base.en** (`model`), which both
window kinds use, because both open their capture with
`Pipeline.new_utterance()` -- `eager.Utterance` over `transcribe_piece`,
faster-whisper 1.2.1 / ctranslate2 4.9.0, CPU int8, four threads, beam 1,
the shipped 14-term `daemon/vocab.txt` plus the transcript so far as the
prompt, built by `Pipeline._load_whisper`. Frames are judged by
`Daemon.voiced` against the adaptive gate (floor + `gateMarginDb` 10), the
turn is ended by `Daemon.turn_ended` (`trailingSilenceMs` 4000,
`quickEndMs` 2000), and the transcript goes through `as_prompt` and
`route()` over all five names, as `_send()` does. What differs between the
kinds is when speech starts: 0-0.6 s into a follow-up window (the answer to
a reply that just ended), 0.6-4 s into an open-mic one. The clock is not
the daemon's -- frames are fed as fast as Whisper allows, and the piece
sent at a pause is waited for before a quick end is judged.

The rule was fixed before the first run (plan M7a): a name passes when
route() finds it, with something left to send, in 19 of 20 clips -- 69 of
72 -- in **both** window kinds. Two draws of the same recipe (same voices
and words, rates, onsets and noise drawn again): `--seed 0` and `--seed 1`.
Piper's synthesis is itself random (the VITS noise is unseeded in
piper-tts 1.8), so no two runs hear the same audio even at one seed, and
re-running the script is a third draw, not a replay. Across the three
draws made -- these two, and a first one by an earlier revision of the
script (one generator, seed 7) -- a row moved by up to 8 clips (theo) and
12 (juno's follow-up); sage's rows by 2.

| name  | window    | found, seed 0 | found, seed 1 | engine spotted (0 / 1) | either (0 / 1) | verdict |
|-------|-----------|---------------|---------------|------------------------|----------------|---------|
| theo  | open mic  | 57/72         | 52/72         | 21 / 15                | 59 / 55        | fails   |
| theo  | follow-up | 56/72         | 58/72         | 31 / 34                | 60 / 60        | fails   |
| sora  | open mic  | 65/72         | 63/72         | 41 / 36                | 66 / 67        | fails   |
| sora  | follow-up | 65/72         | 62/72         | 47 / 47                | 67 / 65        | fails   |
| hazel | open mic  | 69/72         | 64/72         | 46 / 47                | 70 / 67        | fails   |
| hazel | follow-up | 60/72         | 64/72         | 51 / 53                | 63 / 66        | fails   |
| juno  | open mic  | 46/72         | 43/72         | 30 / 43                | 58 / 61        | fails   |
| juno  | follow-up | 44/72         | 32/72         | 40 / 37                | 56 / 52        | fails   |
| sage  | open mic  | 70/72         | 68/72         | 23 / 22                | 71 / 69        | fails   |
| sage  | follow-up | 69/72         | 68/72         | 37 / 34                | 70 / 71        | fails   |

The verdict column is the transcript's ("found"), which is what the daemon
does today.

"Engine spotted" is the installed sherpa-onnx keyword spotter (2.0.1, the
person's `sherpaThresholdPct` 20, all five names) fed the same clip through
`feed_wake`, raw: the wake decision's second stage was not run, and it can
only remove hits. It never spotted the wrong agent in a named clip, and
spotted "theo" in one no-name clip per draw, both "Feel free to commit
that." "Either" is a clip found by the transcript or spotted by the engine.

**"Either" assumes a reading of the routing rule that the plan does not
settle.** It counts a clip the transcript missed and the engine spotted as
delivered, which is rule 3 ("a wake-engine hit that the wake decision
accepted, with no name in the transcript, goes to that agent") applied
inside a window. Rule 4 of the same rule says the opposite for exactly this
case: "an in-window spot for another agent that the transcript does not
bear out" sends nothing. The two readings give M7b different worth:

- **Rule 3 inside a window:** a spotted miss is delivered to the named
  agent. M7b's best case is the "either" column.
- **Rule 4 inside a window** (the plan's text as written): a spotted miss
  is dropped with the "NAME: heard, not confirmed" notice. M7b delivers no
  more than the "found" column; what it buys is that those clips stop
  going to the window's holder. Per row that is 1-4 misroutes turned into
  drops (seed 0 / seed 1: theo 2/3 and 4/2, sora 1/4 and 2/3, hazel 1/3 and
  3/2, sage 1/1 and 1/3), and 12-20 for juno.

Either way the verdicts in the table stand: no name reaches 69 on the
transcript, and only sage would under rule 3.

**No name passes in both draws.** Sage passes seed 0 (70 and 69) and fails
seed 1 by one clip in each kind (68 and 68); the first draw, by the earlier
revision of the script, gave 69 and 68. Hazel's open mic passes seed 0
only. A name that passes on one draw and fails on the next is on the line,
not past it.

What was written instead, every time it was not found. The per-clip
results were kept only in a scratch directory of the session that made
them, not in the repository; the counts below were taken from them.

Seed 0:

- **theo** -- "Fido" (4), "See you" / "See ya" / "See ya'll" (6), "Thivo" /
  "Thito" / "Thido" / "Thedo" / "Thevo" / "Vivo" / "FIVO" (8), "Feel" (2),
  "Theil" (2), "Thea", "Bea", "video", "Deal", "Yo", "Tio", "Here", "Then
  you'll", and once nothing: "Go ahead and commit that."
- **sora** -- "Soar" (4), "So" (2), "Sort" (3), "Zora", "Zorok", "Sorok",
  "Sir", "Soar up".
- **hazel** -- "Azul" (3), "Azle" (2), "Hey Zork" (2), "Asal", "Asalt",
  "Eisel", "Easel", "Heasel", "Hystle", "Hey, Zoll", "He's all".
- **juno** -- "Juneau" (27 of 54 misses), "Do you know" / "You know" / "Do
  know" (21), "June Oak" (2), "June of", "Do note" (2), "Shuno". "Juneau" is
  the same sound: no speaker can say Juno so that it is not.
- **sage** -- "H" (2), "Take", "See each", and once nothing.

Seed 1, the same families:

- **theo** (34) -- "Theto" / "Thito" / "Eeto" / "Thee-o" / "Theta" (8),
  "Fido" / "Fio" / "Vio" / "Dio" / "Tio" (8), "Beow" / "Beale" / "Beal" /
  "Beers" (5), "Feel" (4), "See you" (3), "Hyprland" (2: a vocabulary term,
  pulled in by the prompt), "CO", "CeeLo", "Heli", "Here".
- **sora** (19) -- "Soar" (9), "So" (3), "Sorok" (2), "Zora" (2), "Zorok",
  "Sort", "Sorrow".
- **hazel** (16) -- "Asil" / "Asal" / "PASIL" (7), "Hystle" / "Hysel" /
  "Heasel" / "Easel" (5), "Azul" (2), "Hey Zolt", "He's all".
- **juno** (69) -- "Juneau" / "Juneu" / "Juneo" (40), "Do you know" / "You
  know" / "Do know" (23), "Do note" (2), "June out", "Tune in", "Tune",
  "Chunu".
- **sage** (8) -- "H" (3), "Take", "Say", "So each", "Siege", "See to".

The earlier draw (earlier revision, seed 7, the same scratch-only kind of
record): theo 44 misses ("Theto", "CO", "Feel", "The L", "Thievo"...), sora
15 ("Soar" 10 of them), hazel 16, juno 71 ("Juneau" 37), sage 7 ("H" 2,
"Siege" 2).

Every miss is "no name": the whole sentence, name-shaped word and all, goes
to the window's own agent. None was routed to a different agent, none was
cut in two by the endpoint (every clip was one piece), and none of the 144
no-name clips was routed to anyone. The follow-up window is no better than
the open one overall, and worse for juno in both draws and for hazel in
one: less room before the first word.

**Recommendations, between the two remedies the plan allows:**

(Superseded 2026-12-11. The person chose neither: M7b built the third
remedy below, the names in the window's prompt, and flags only juno; see
the follow-up at the end of this section. Kept as M7a wrote it.)

| name  | M7b (spot with the wake engine in windows) | show a problem on its agent |
|-------|--------------------------------------------|-----------------------------|
| theo  | does not reach 69 even at its best (55-60) | **yes** |
| sora  | does not reach 69 (65-67)                  | **yes** |
| hazel | does not reach 69 in follow-up (63-66)     | **yes** |
| juno  | does not reach 69 (52-61)                  | **yes**, and suggest another name: "Juneau" is the same sound, and not even the remedy below fixes it |
| sage  | under rule 3: reaches 69-71, raw, before the second stage; under rule 4: stays at 68-70, its 1-3 misroutes a row become drops | under rule 3, M7b if a person's-voice run agrees; under rule 4 (the plan as written), **yes** |

On synthetic speech the spotter catches much less than the transcript
(15-53 of 72) -- consistent with §61, where sherpa heard Copilot in 14 of 42
Piper clips -- so M7b adds one to four clips a name (twelve to twenty for juno,
whose "Juneau" the spotter does not mind). Under rule 3 that rescues none
but sage; under rule 4 it rescues none, and turns those clips from
misroutes into drops. The weak spotting may be the synthetic voices rather
than the spotter; it is the first thing a person's-voice run would settle.
The other four verdicts hold under either reading.

**A third remedy, measured and outside the plan's two.** The window path
gives Whisper the vocabulary and nothing else; the agents' names are in no
prompt. The wake word's second check already prompts with them
(`_whisper_names`, §24). `--names-in-prompt` puts "Theo, Sora, Hazel, Juno,
Sage." in front of the vocabulary -- a what-if, not the daemon -- scored
on the same WAV files as the rows above:

| name  | window    | seed 0 | seed 1 | verdict |
|-------|-----------|--------|--------|---------|
| theo  | open mic  | 71/72  | 72/72  | passes  |
| theo  | follow-up | 71/72  | 71/72  | passes  |
| sora  | open mic  | 72/72  | 72/72  | passes  |
| sora  | follow-up | 72/72  | 72/72  | passes  |
| hazel | open mic  | 72/72  | 72/72  | passes  |
| hazel | follow-up | 72/72  | 72/72  | passes  |
| juno  | open mic  | 67/72  | 65/72  | fails   |
| juno  | follow-up | 65/72  | 70/72  | fails   |
| sage  | open mic  | 72/72  | 72/72  | passes  |
| sage  | follow-up | 72/72  | 72/72  | passes  |

with 0 of 144 no-name clips routed to an agent in either draw, "Feel free",
"So, ...", "Do you know" and "June is" included. Theo, sora, hazel and sage
pass in both draws; juno does not (its follow-up passes seed 1 only).
Juno's remaining misses are "Do you know" / "You know", "June Oak", "June"
and still "Juneau": a prompt makes Whisper prefer the spelling, it does not
make a different sound. That change is in `wake_listen.py`, which M7a may
not touch; it is written here so whoever writes M7b's hand-off can weigh
it against the two remedies above, and the same person's-voice run should
measure it. (2026-12-11: M7b built it; the follow-up below measures the
daemon's own path, and agrees.)

Not measured: anybody's own voice. On the person's microphone, from the
clone (the room alone for five seconds, then about 220 short recordings,
Enter to start and stop each; it can be stopped and resumed). The gate is
the room recording's level plus the margin, as the adaptive gate learns it,
never a clip's own quiet frames, which a follow-up clip hardly has:

    PY="env HF_HUB_OFFLINE=1 $HOME/.local/share/agentvoice/venv/bin/python -I -B"
    $PY bench/window_names.py --record ~/agentvoice-names
    $PY bench/window_names.py --corpus ~/agentvoice-names ~/agentvoice-names-out
    $PY bench/window_names.py --corpus ~/agentvoice-names --prompt wake \
        ~/agentvoice-names-out

(Corrected 2026-12-11, M7b: `--names-in-prompt` is gone. The names in the
prompt are now the daemon's own window path and the script's default;
`--prompt wake` gives the vocabulary-only prompt every window had before.)

Synthetic rows above stay as they are; a recorded run gets rows of its own.

### Follow-up, 2026-12-11: M7b, the names in the window's prompt

M7b ships the third remedy (the person's decision of 2026-12-11): an
open-mic or follow-up window's capture is transcribed with every
configured agent's name in front of the vocabulary, written as
`_whisper_names` writes them ("Theo, Sora, Hazel, Juno, Sage.").
`bench/window_names.py` now goes through the daemon's own code rather than
the what-if: `Daemon.new_capture_utterance(kind)` with the clip's window
kind, which calls `Daemon.window_names()`, then
`Pipeline.new_utterance(names)`. The agents it names are the main agent
and an extra agent for each configured name the person's wake engine can
hear, built by `Pipeline._build_wake` -- the agents `reconcile_crew`
builds, and the names `route()` is given. (Corrected in review: the first
version of this follow-up built every configured name and skipped the
hearable filter. On this machine sherpa hears all four extra names, so
the rows below are unchanged by it.) `--prompt wake` passes kind "wake"
through the same function: the vocabulary-only prompt a wake word's
capture still gets and every window got before, so "before" and "after"
are the same WAV files through the same function, one argument apart.

Same machine, model, settings and recipe as the rows above (eight Piper
voices, three sentences, three levels, 72 clips per name per kind, 144
with no name); two fresh draws, `--seed 0` and `--seed 1` (Piper is
random, so these are new clips, not the rows above replayed); spotter not
run (`--no-spot`). Pass rule unchanged: 69 of 72 in both kinds, in both
draws.

| name  | window    | before, seed 0 | before, seed 1 | after, seed 0 | after, seed 1 | verdict |
|-------|-----------|----------------|----------------|---------------|---------------|---------|
| theo  | open mic  | 58/72          | 56/72          | 71/72         | 71/72         | passes  |
| theo  | follow-up | 54/72          | 59/72          | 70/72         | 72/72         | passes  |
| sora  | open mic  | 66/72          | 64/72          | 72/72         | 72/72         | passes  |
| sora  | follow-up | 65/72          | 61/72          | 72/72         | 72/72         | passes  |
| hazel | open mic  | 62/72          | 61/72          | 72/72         | 72/72         | passes  |
| hazel | follow-up | 64/72          | 63/72          | 72/72         | 72/72         | passes  |
| juno  | open mic  | 45/72          | 37/72          | 68/72         | 68/72         | **fails** |
| juno  | follow-up | 44/72          | 36/72          | 67/72         | 69/72         | **fails** |
| sage  | open mic  | 69/72          | 68/72          | 72/72         | 72/72         | passes  |
| sage  | follow-up | 68/72          | 68/72          | 71/72         | 71/72         | passes  |

**No name said, 144 clips a draw:** 0 routed to an agent, before or
after, in either draw -- with the names in the prompt, "So, ...", "Do you
know ...", "Feel free ..." and "June is ..." included. That set holds
sentences that open on a word a miss was written as; it holds no
utterance that sounds like a whole name, and it was said in the open-mic
kind only. The sound-alike rows below are the cost it did not measure. Not one named clip
went to a different agent either: every miss, before and after, was "no
name", the whole sentence to the window's own agent.

The "before" columns reproduce M7a's verdicts (every name fails; sage on
the line) and the "after" columns the what-if's: theo, sora, hazel and
sage pass in both kinds in both draws, juno does not. What juno's misses
were written as, after: "Do you know" / "You know" / "QU know" (10 of 16),
"June Oak" (2), "Juneauk", "Juneo", "Shunu", "Tumu". Theo's four were
"Vito", "Cido", "See you" and "Fido"; sage's two "Teach" and "What's H?".

**What is flagged, and how that is decided.** A name is flagged when it
failed the pass rule through the daemon's path in either draw here --
"passes on one draw and fails on the next is on the line, not past it",
as above. That is juno alone: its agent's card on the Agents page and the
Overview say "Its name is often misheard inside an open window, so what
follows goes to whoever has the floor. Say it as a wake word with no
window open, or pick another name." The list is `crew.WINDOW_MISHEARD`,
written by hand from this table, matched on the name as the settings hold
it; a name nobody has measured is not on it either way, and a new name
gets a row here before it gets a verdict there.

**What the prompt costs: sound-alikes (added in review, 2026-12-11).**
Twelve whole utterances that sound like a name or open like one
(`SOUNDALIKES`, `--soundalikes`), each by the eight voices at the three
levels, in **both** window kinds: 24 clips per phrase per kind per draw,
two draws, scored with the window's prompt (names) and with the wake
capture's (no names). A clip is routed when `route()` finds a name in what
was written. "Bare" is a name and nothing else: when this was measured
`_bare_name` moved the floor to that agent (`address_floor(p,
"bare-name")`) and, with open mic off, opened its window; nothing was
sent. Since the person's decision on these rows (below) a bare name inside
a window moves nothing. "With words" is a name and more: the rest is sent
to that agent with no SKIP preamble, and the floor moves
(`address_floor(p, "name")`). Counts are seed 0 + seed 1, out of 48:

| said              | window    | routed, no names | routed, names | bare | with words | written as |
|-------------------|-----------|------------------|---------------|------|------------|------------|
| Sort of.          | open mic  | 0                | 10            | 9    | 1          | "Sora." / "Sora!", "Sora, no." |
| Sort of.          | follow-up | 0                | 8             | 6    | 2          | "Sora.", "Sora, doh.", "Sora, though." |
| Sorta.            | open mic  | 0                | **38**        | 36   | 2          | "Sora.", "Sora, tell me.", "Sora, tough." |
| Sorta.            | follow-up | 0                | **37**        | 34   | 3          | "Sora.", "Sora, Toh.", "Sora tough.", "Sora, tell." |
| Sort of, yeah.    | open mic  | 0                | 4             | 0    | 4          | "Sora, yeah.", "Sora of, yeah." |
| Sort of, yeah.    | follow-up | 0                | 1             | 0    | 1          | "Sora, yeah." |
| Hey, so what now? | open mic  | 0                | 1             | 0    | 1          | "Hazel, what now?" |
| Hey, so what now? | follow-up | 0                | 2             | 0    | 2          | "Hazel, what now?" |
| Hazy.             | open mic  | 0                | 0             | 0    | 0          | |
| Hazy.             | follow-up | 0                | 3             | 3    | 0          | "Hazel." / "Hazel!" |
| Though.           | open mic  | 0                | 3             | 3    | 0          | "Theo." (2), "Sora." |
| Though.           | follow-up | 0                | 2             | 1    | 1          | "Theo.", "Sora, hello." |
| Say.              | open mic  | 0                | 3             | 3    | 0          | "Sage." |
| Say.              | follow-up | 0                | 1             | 1    | 0          | "Sage." |
| Did you know?     | both      | 0                | 0             | 0    | 0          | |
| June.             | both      | 0                | 0             | 0    | 0          | |
| Sorry.            | both      | 0                | 0             | 0    | 0          | |
| You know.         | open mic  | 0                | 0             | 0    | 0          | |
| You know.         | follow-up | 0                | 3             | 3    | 0          | "Juno." / "Juno!" |
| See you.          | open mic  | 0                | 1             | 1    | 0          | "Theo." |
| See you.          | follow-up | 0                | 0             | 0    | 0          | |

In all: **117 of 1,152 sound-alike clips routed to an agent with the
names in the prompt, 0 of the same 1,152 without** -- 100 bare names that
move the floor, 17 with words sent to that agent ("yeah", "what now?",
"no.", "tell me.", "hello."). Neither draw routed one of them without the
prompt. "Sorta." is the worst by far (75 of 96); "Sort of." 18 of 96.
The reviewer's independent run of the daemon's Pipeline found the same
shape: "Sort of." / "Sorta." / "Sort of, yeah." 21 of 96 with the names
and 0 without, "Hey, so what now?" 2 of 16 for one voice, and 0 of 240
clips over fifteen ordinary openers (8 voices x 2 levels, "Hey, so what
now?" and "Hey, so the build is green" among them), with the names and
without, and 0 of 45 for noise, silence and short words. (Corrected in
review: this first said 0 of 224 for twelve openers.) So the names buy the rows above and cost these: a word shaped like
a name, said on its own or to open a sentence, can be written as the name.

**The person's decision (2026-12-11): keep the names; a bare name inside a
window moves nothing.** `_send` passes the capture's kind to `_bare_name`,
and for "open" or "followup" it moves no floor, opens no window and sends
nothing, with M6's notice ("heard Sora — say what it's for"). So the 100
bare-name clips above now do nothing but put up that notice. A bare name
as the wake word, with push-to-talk or over a reply keeps M3's handling.
**The cost that remains is the 17 "with words" clips of 1,152**: "Sort
of, yeah." written "Sora, yeah." still sends "yeah" to Sora and moves the
floor, because a name followed by words is exactly what "Sora, check the
build" is, and the routing rules send it.

Still not measured: anybody's own voice, and any name but these five.

## 64. The multi-agent redesign: what was recorded, and what nobody has measured

Written 2026-12-11 for M8 of the multi-agent plan, from the recordings the
milestones committed and their own sections above (§62, §63). Nothing new
was run for it.

**What a quiet turn looks like on the wire** (M10, recorded 2026-12-08 on
the i7-1185G7, `tests/fixtures/quiet/`, each replayed by the tests on a
fake clock). These are why "quiet" and "hung" are now two limits:

| recording | CLI | what the stream showed |
|---|---|---|
| `claude-quiet-150.json` | claude 2.1.337 | a 150 s foreground command (`python3 -c 'import time; time.sleep(150)'`; a bare `sleep 150` is refused by the CLI): a `tool_progress` heartbeat every 30 s until the result, so no gap longer than 30 s. The old 90 s idle limit already survived it |
| `codex-sleep-150.json` | codex-cli 0.174.0 | `sleep 150`: `item.started`, then nothing at all for 149.9 s, then `item.completed`. The 90 s idle limit would have killed it; an item started and not completed is now "in flight" |
| `codex-image.json` | codex-cli 0.174.0 | an image: the image call is not in `codex exec --json`'s stream at all, 23.2 s of silence with nothing in flight. Only a delegated task's working limit covers it; in an ordinary turn it keeps the idle limit |
| `codex-plan.json` | codex-cli 0.174.0 | asked for a plan: no `todo_list` item (its plan tool was unavailable), every item started and completed together, nothing in flight between them |

One recording each, one evening, two CLI versions: a later CLI may write
something else, and the replay tests are what will say so.

**What the redesign rests on and nobody has measured** (each is a step in
`docs/multi-agent-hand-test.md`):

- **Names inside a window, in a person's voice.** §63 is synthetic speech
  only. `bench/window_names.py --record` is written and has not been run.
- **Talking over a reply with a crew, on a real headset.** M6's echo filter
  compares what you said with what the speaker had played, in characters.
  It was tested on scripted text. Nobody has measured how often a real
  headset's leftover echo, or a real voice over a reply, reaches it. §21's
  "the headset cancels its own echo" is one headset, measured before M6.
- **The six acting calls a minute** (`RATE_PER_MIN`, unchanged by M11):
  whether it ever refuses a manager briefing four agents in ordinary use.
- **The state file with real agents.** §62 is a scripted timeline. Nobody
  has watched a live payload's size or write rate with a real crew talking.
- **The readout's click-through on live Hyprland.** M2 proved the mask under
  a headless sway with a virtual pointer only.

## 65. R1: does a single-job agent help? Three arms, thirty tasks

Measured 2026-12-19 on the i7-1185G7 (8 threads, 62 GB, kernel
7.3.6-11-omarchy), `claude` 2.1.337, every agent on Sonnet (`--model
sonnet`, reported by the CLI as claude-sonnet-5-5), Agent Voice at the
`dev` commit 7252a23 with the bench at b73873f on `app/r1` (the `told` arm
ran from the same commit plus the lines that add it, committed after). One
run per task per arm. Raw rows, with no answer text and no path:
`bench/app-agents/results/2026-12-19-sonnet.json`. To run it again:

    python3 bench/app-agents/run.py                 # alone, specialist, handoff
    python3 bench/app-agents/run.py --arms told     # the fourth arm, into the same file
    python3 bench/app-agents/run.py --summarize bench/app-agents/results/2026-12-19-sonnet.json
    python3 bench/app-agents/run.py --rescore ROOT --out bench/app-agents/results/2026-12-19-sonnet.json

A results file that exists is resumed (task-and-arm pairs already in it are
not run again; `--fresh` starts `<date>-<model>-2.json` beside it instead).
Without `files.local.json` the files job is skipped with a message and the
other two run. Before every task the bench reads Claude's 5-hour usage with
`claude-usage` (an Omarchy tool, `~/.local/bin/claude-usage`) and stops when
it is at or above `--usage-stop` (50%). That is the 5-hour figure only, in
whole percent as the tool prints it, read between tasks, never during one,
so a run can end a task or so past the line. Without `claude-usage` the
bench refuses to start unless given `--usage-stop 100`, which turns the
check off. This run took the 5-hour usage from 10% to 24% for 120 tasks, in
about 25 minutes of wall time (each task starts and stops a daemon of its
own).

### What was compared

Ten tasks per example job of `03-plan-draft2.md` (`bench/app-agents/
tasks.py`): **files** (four known, four vague, two that do not exist, all
under ~/Documents and ~/Projects), **web** (questions with one checkable
answer, eight from pinned pages -- RFCs, a final PEP, versioned Python docs
-- and two that may drift: PEP 8 and SQLite's limits page), and **small
diagrams** (Mermaid flowcharts with named nodes and relations). The file
tasks name the person's own files and this repository is public, so they
live in `bench/app-agents/files.local.json` (git-ignored; shape in
`files.example.json`) and not in the commit. Two diagram prompts (dia-04
and dia-10) named the person's own projects when they ran; they were
renamed for publication, and the as-run wording stays on this machine in
`tasks.local.json` (git-ignored), which the bench lays over the committed
tasks when it is there, so the rescore below scored what was asked.

Every arm is a typed turn to a second Agent Voice daemon (the route
below), a new daemon per task, so every turn is a new session:

- **alone**: a fresh install's main agent: Claude Code at Trusted, the
  Omarchy and Agent Voice skills on, desktop tools and browser off, no
  personality or instructions, no other agent, none of the person's own
  settings.
- **specialist**: the hand-made specialist (`roles.py`) typed to directly:
  a voice agent with a role line, standing instructions, collaboration off,
  every tool switch off, and only its own built-in tools -- Finder `Read,
  Grep, Glob`, Scout `WebSearch, WebFetch`, Sketch none -- with
  `--strict-mcp-config` (every Claude turn the daemon starts has it) and no
  MCP server at all.
- **handoff**: the general agent with the specialist on its Crew map (a
  link main -> specialist allowing `ask`, main's collaboration `allow`, so
  no card), deciding for itself whether to ask. This is the arm the idea
  rests on.
- **told**: the same, with the typed text starting "Ask <Finder | Scout |
  Sketch> for this: ", to measure the hand-off path itself, since the
  general agent almost never took it unprompted.

The arms do not differ only in who answers. Finder's instructions tell it
to read the person's index file first (one that says what each folder is
for; its path comes from the local file, not the commit) and how to answer;
the general agent alone gets neither. Part of Finder's lead on the file
tasks may be that hint, not the narrowing; this run cannot tell the two
apart.

Per task (`measure.py`, from the CLI's own stream-json, each line stamped
as it reached the daemon): right or wrong; seconds from the typed message
to the caller's first text (the first thing that could be spoken, the
daemon's 0.2 s typed-folder poll inside it) and to its answer; **fresh
input in the caller** (input plus cache-creation tokens over the caller's
turn: what it took in that was not read back from the cache); **total
tokens** (input, cache creation, cache reads and output, over the caller's
turn and every side turn one of its asks started, cache reads at face
value); and the CLI's own cost figure. The logs carry no id tying a side
turn to the ask (the crew's task id stays in the daemon), so a side process
is an ask's when it starts between the caller's `ask_agent` call and that
ask's result (or the caller's answer, when no result came back); it then
counts whole, even a result stamped after the caller's answer. **Side-turn
totals are therefore an estimate**: two requests overlapping in time could
swap side turns. A process starts at the `bench_launch` line stamp.py now
writes as it is launched (that line wins over any line stamped earlier);
this run predates that line, so its side
processes start at their first logged line, which can come after the
launch. Each row says which in `side_by` ("first line" for every row with a
side turn in this run, null for none). Rows now
keep the send time, so a rescore measures from it; rows from this run,
made before that, take the caller's last process as the task's turn (each
task had a daemon of its own and one typed turn; every kept task folder has
one caller process). A turn that never finishes has no token counts
(unavailable, left out of the medians), not zeros. No task in this run was
unfinished.

### Scoring, and what changed after the first answers

Scored by program, never by eye (`tasks.py`). The scorers were widened
three times after reading the first answers, each time because a voice
agent delivered a right answer in a form the first scorer missed, and each
change applied to every arm by rescoring the kept logs (`run.py
--rescore`): a path spelled in words ("docs slash guide.html, under home,
Projects, proj-x", "notes dot m d") counts when the answer gives no full
path and names the file and its project; a Mermaid flowchart counts
unfenced, or in a file the agent wrote with the Write tool in that turn
(the general agent saved nine of its ten diagrams to a `.mmd` file and
described them instead of reading code aloud); "There isn't one" counts as
not found; the WebSocket GUID counts with its hyphens read out as commas.
Then every file row, every `told` row and every wrong row was read against
its answer by hand, and the program's verdict was the reading's in every
case.

A review then found the widened scorers accepted wrong answers too, and
they were tightened, each with a self-test that failed first: a file or
path in a sentence or clause that says "not found" is no answer; names
match as whole names (`guide.md` is not in `guide.md.bak`, nor `proj-x` in
`proj-x-old`); for a file that does not exist, a made-up path to a file, or
a bare file name sharing a word with the request, counts as offering one;
a web fact counts only when not negated ("not 12.5.5") or called wrong
after it, the GUID only whole, and RFC 2324's date only as month and year
together; a diagram's directed edges need an arrowhead pointing the task's
way (a plain `---` line, or `flowchart BANANA`, is wrong), an unfenced
chart is read across blank lines, a saved file counts only when the answer
has no chart of its own, says it saved one and does not say it failed, and
then the last write that succeeded. A second review added more, also each
with a test: a clause taken back in the same sentence ("I checked X, but it
was not found") is no answer; "BUT" splits like "but"; a relative path
("docs/payroll.csv") offers its file; a web fact called obsolete after it
does not count, and RFC 2324's date needs no other month or year between
"April" and "1998"; a bare node line does not end an unfenced chart; a
subgraph never closed, or an `end` with none open, is no chart (they are
followed in source order, statements on the header's line included, not
counted; a line splits at semicolons outside quotes, brackets and edge
text, so `A["start; end; finish"]` stays one statement); and of the saved files, the one the answer
names is judged (by the path it gives, when it gives one: an absolute path,
or one from home read against the scratch HOME the bench used, exactly; a
plain relative one as the end of the saved path, so "final/chart.mmd"
is not draft/chart.mmd; else by its name; else the last written), so a
broken final file is not rescued by an earlier draft. Rescoring the kept
logs with every one of these, and with the side-turn rule below, changed
**no score and no number**: the table below is the same before and after.
The rows gained only `side_by`.

Known limits, left because the run's answers do not reach them: a
retraction counts only as a following clause of the same sentence starting
"it", "that", "this", "which" or "the file"; an answer that states the
right fact and then a different one without calling the first wrong ("RFC
9293 was replaced; the answer is RFC 1234") still counts; a bare file name
counts as offered only when it shares a word of four letters or more with
the request.

### The table

| job | arm | right | first output (median) | answer (median) | caller fresh input (median) | total tokens (median) | cost, all ten | asked |
|---|---|---|---|---|---|---|---|---|
| files | alone | 6/10 | 1.9s | 8.7s | 11,281 | 73,362 | $0.61 | - |
| files | specialist | 10/10 | 1.6s | 7.0s | 4,487 | 25,676 | $0.26 | - |
| files | handoff | 9/10 | 2.7s | 6.9s | 10,450 | 49,242 | $0.56 | 1 |
| files | told | 10/10 | 14.2s | 14.4s | 10,130 | 98,712 | $0.74 | 10 |
| web | alone | 10/10 | 2.1s | 2.6s | 9,238 | 23,498 | $0.39 | - |
| web | specialist | 10/10 | 2.0s | 7.8s | 1,290 | 10,982 | $0.12 | - |
| web | handoff | 10/10 | 2.0s | 2.5s | 9,366 | 23,748 | $0.41 | 0 |
| web | told | 10/10 | 14.3s | 14.3s | 10,020 | 83,012 | $0.62 | 10 |
| diagrams | alone | 10/10 | 2.8s | 5.6s | 9,656 | 47,708 | $0.46 | - |
| diagrams | specialist | 9/10 | 1.4s | 2.1s | 952 | 4,113 | $0.07 | - |
| diagrams | handoff | 10/10 | 2.9s | 5.5s | 9,814 | 48,244 | $0.46 | 0 |
| diagrams | told | 1/10 | 8.8s | 8.8s | 10,169 | 76,798 | $0.58 | 10 |

"asked" is the number of tasks in which the caller called `ask_agent`.
Every arm ran all ten tasks of its job. Comparisons are made pair by pair
(each arm against alone): right answers over the tasks both ran, times over
the tasks both finished, tokens over the tasks measured in both. An arm
that ran fewer than its job's tasks is reported INCOMPLETE, and a pair with
no task in common is not judged (a run stopped part way, or an arm added
for a few tasks, would otherwise move a comparison it is not part of). Only
tasks on the job's current roster are compared or counted; rows for a task
since removed or renamed are left out, and the verdict says how many.

### Verdicts

The rule, fixed before the first run (`run.py compare`): an arm **helps**
when it is right at least as often as the general agent alone and either is
right on two more tasks or keeps the caller's median fresh input at least
25% lower; it **hurts** when it is right on two fewer, or right no more
often and over 1.5x the median time to the answer; otherwise no clear
difference. Both can hold at once (right as often, slower, and lower fresh
input); the rule did not say which wins. It was settled after the run, for
hurts, and the verdict says when both held. Also added after the first run,
and kept apart from the rule: the hand-off arm's **gate** (did the caller
ask on at least half its tasks?). And the plan's **G1 gate**, word for word:
"an example whose specialist or hand-off arm loses its own job is flagged at
G1"; "loses its own job" is read as right on two or more fewer tasks than
the general agent alone. It is applied to the specialist, to the
unprompted hand-off whatever its ask rate (a hand-off that misses exactly
the tasks it asked on has lost its job, though it asked on few; the ask
rate is reported beside it, not used to excuse it), and to the told arm,
which is the hand-off path measured. Per job, what each says (`run.py
--summarize` prints these lines):

- **files**: the specialist alone **helps** by the rule (10/10 against
  6/10, 43% of the cost, 35% of the total tokens); the hand-off **helps** by
  the rule (9/10 against 6/10), but the caller asked on 1 of 10, so by the
  gate it was **not exercised**: the 9 and the 6 are the same agent run
  twice; told to ask **helps** by the rule (10/10), at 14.4 s to the answer
  against 8.7 s. G1: not flagged.
- **web**: the specialist alone **hurts** by the rule (all 10/10, 7.8 s to
  the answer against 2.6 s), though the helps condition held too (caller
  fresh input 1,290 against 9,238); the hand-off shows **no clear
  difference** and was not exercised (asked on 0 of 10); told to ask
  **hurts** (14.3 s against 2.6 s, 3.5x the total tokens). G1: not flagged
  (no arm is two behind).
- **diagrams**: the specialist alone shows **no clear difference** (9/10
  against 10/10, a tenth of the total tokens); the hand-off **no clear
  difference**, not exercised (asked on 0 of 10); told to ask **hurts**
  (1/10), because the caller describes Sketch's diagram in words and drops
  the source. The general agent's 10/10 includes nine charts it saved to
  files with the Write tool and scored from there; Sketch has no tools at
  all, so it could only earn its 9/10 inline. **G1: flagged**, by the
  hand-off path (told 1/10 against 10/10); the specialist alone is one
  behind and not flagged.

So the gate flags one example, **diagrams**, on its hand-off arm as the
told arm measured it. The unprompted hand-off is not two behind in any job
(9/10, 10/10, 10/10), though it was never exercised either (asked on 1, 0
and 0 of 10); no specialist is two behind.

### What the numbers say

- **Unprompted, the colleague is not asked.** With today's roster line
  ("Finder: finds files under ~/Documents and ~/Projects ...") and a Crew
  link, the general agent used its own tools in 29 of 30 tasks. Part of the
  reason is mechanical: Claude Code defers MCP tool schemas, so `ask_agent`
  is not in the caller's prompt and it must call ToolSearch first
  (recorded in every `told` turn: ToolSearch, then `ask_agent`, then the
  answer: three model calls). The design's premise, that other agents see
  "ask the file agent" and use it, does not hold by itself; what the
  advertisement says, and where, is G1's question with this as its
  baseline.
- **A hand-off is slow to speak.** In the `told` arm the caller says
  nothing until the specialist has answered: first output 8.8 to 14.3 s
  (median), against about 2 s in every other arm. A voice agent handing
  off needs to say something first, or the person hears 14 s of silence.
- **It does not shrink the caller, in one turn.** The caller's fresh input
  is about 10,000 tokens in every arm: its own prompt and tools, created
  once per new session. Finder's search kept about 1,150 tokens out of the
  caller on the file tasks (10,130 against 11,281), nothing measurable on
  the others. A small reply would save more over a long conversation, where
  every later turn rereads what the search put in; that was not measured.
- **And it costs more in total.** Told to ask, the caller makes three model
  calls instead of one, each rereading its cached prompt: 72,000 tokens in
  the caller alone (median), against 23,000 to 73,000 for the whole task
  alone. The specialist's own side turn is small (Finder 26,000, Scout
  11,000, Sketch 4,000).
- **An artefact must not be relayed through a spoken reply.** Sketch
  returned Mermaid; the caller, writing for the ear, described the diagram
  in words and did not pass the source on (9 of 10; it often offered to
  save it to a file). The visualizer's reply shape should be
  a file it writes (a declared change) and a sentence saying where, not
  source text for the caller to pass on.
- **The specialists alone are cheap and right.** 29 of 30, at 4,000 to
  26,000 total tokens against 23,000 to 73,000, first output as fast or
  faster. Scout is slower to the answer (7.8 s against 2.6 s) because it
  looks everything up, where the general agent answered all ten web
  questions from memory -- and was right. The general agent's file misses
  were search mistakes the specialist's instructions steer away from:
  `find / -xdev`, which skips /home on its own subvolume; searching only
  its scratch work folder and its notes; offering a model file from a web
  page for one that was on disk. (Finder also had the index hint; see
  above.)
- **Ten tasks resolve about three.** The alone and the unexercised
  hand-off arm are the same agent with the same tools; on the file tasks
  they scored 6/10 and 9/10. A difference smaller than three in ten here is
  not a finding, which is why the files hand-off "helps" by the rule is not
  read as one.

### What it rests on, and what it does not cover

- One run per arm, one model, at Trusted (anything lower puts up cards a
  bench cannot answer, and web fetches are asked about at Ask and Edits).
  The real main agent runs Opus; this is Sonnet throughout.
- The specialist's tool list is set by the bench, not by Agent Voice:
  today's settings have no per-agent list of Claude Code's built-in tools
  (only the Guide has one, `builtin_tools`), so the bench's `claude`
  wrapper adds `--tools` and drops the MCP config and plugin folder for the
  specialist's processes. Stage 3's recipe needs that power.
- Only `ask` was linked; `delegate` (background work, the visualizer's
  route in the plan) was not measured.
- **What was a guard and what was only observed, on 2026-12-19.** That run
  used the route as it then was: HOME real, the sign-in copied into the
  scratch folder (0600, deleted at the end; byte for byte unchanged
  afterwards), XDG folders and PATH stubs as below, no sandbox. The XDG
  folders and stubs narrowed what the daemon tried; nothing stopped an
  agent's Bash from writing anywhere the person can. "No Write or Edit
  outside the scratch work folder in any log" is an observation of that
  run's logs and does not cover Bash. The manager checked afterwards that
  the live `shell.json`, `~/.claude` settings and the service were not
  touched. The route below, with the sandbox, came after the run (a review
  asked for it); it is checked by the self-tests and by starting the
  scratch daemon inside it with no turn (it came up, published its crew
  and stopped with nothing left running), not by a model turn.

### The route for the hand-off arm (the X nodes reuse it)

`bench/app-agents/scratch.py`, driven by `run.py`. The first step is the
guard -- the kernel refuses the write, whatever runs it, Bash included;
the rest narrow what the daemon tries:

1. **A sandbox (bubblewrap).** The daemon runs under `bwrap
   --die-with-parent --unshare-pid --unshare-ipc`: the whole filesystem
   read-only; the person's home folder replaced by an empty in-memory one,
   with only ~/Documents and ~/Projects (read-only), the Agent Voice venv
   and the Python it runs on, the Whisper model's cache (used offline:
   nothing is downloaded) and this checkout put back; `/tmp`, the person's
   runtime folder (`/run/user/<uid>`, which holds the Wayland, PipeWire,
   Hyprland and session-bus sockets) and the system bus replaced by empty
   ones; a minimal /dev with no sound devices; the scratch folder the one
   writable place that lasts. It has its own PID and IPC namespaces: it
   sees and can signal only its own processes (not the person's daemon,
   shell or compositor) and shares no System V IPC or POSIX message queues.
   It dies with the bench, even a bench killed with SIGKILL. Common secret
   files and folders under Documents and Projects show as empty inside:
   `.env` and `.env.*` (not `.example`, `.sample`, `.template`, `.dist`),
   `.netrc`, `.pgpass`, `.npmrc`, `.pypirc`, `.git-credentials`, SSH keys,
   `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.kdbx`, `*.ovpn`, keystores,
   `credentials(.json)`, `secrets.*`, and the folders `.ssh`, `.gnupg`,
   `.aws`, `.docker`, `.kube`, `.password-store` (`scratch.SECRET_FILES`,
   `SECRET_DIRS`). The scan runs again at every daemon start (a few
   hundredths of a second), so each task sees the secrets as they were
   when it began. An entry counts by its name, file and folder names
   alike, and is masked as what it is (a folder named `.env` is hidden
   whole, a file named `.ssh` reads empty). **A secret-named entry that is
   a link makes the bench refuse to start**, naming the link and saying to
   remove it or run with HOME pointing elsewhere: a mount would land on
   whatever the link points to at that moment (a system binary, say) and
   the link can change before bwrap mounts. Nothing is masked through a
   link. This machine's trees have no such link. The check is made at
   spawn, so a link swapped in after it and before bwrap mounts would not
   be caught; the sandboxed daemon cannot make one (both trees are
   read-only inside), so only a process outside the sandbox could, and
   that is outside what the bench guards against.

   **What it does not isolate**, said plainly. The network namespace is
   the host's, because the CLI needs the network: anything listening on
   loopback, and abstract Unix sockets, are as reachable from inside as
   from the person's shell. Everything else under Documents and Projects is
   readable by every arm, the specialist included: secrets the patterns do
   not name, and anything inside `.git`, `node_modules`, virtualenvs and
   caches, which the scan skips (`scratch.PRUNE`). **A secret file created
   while a daemon runs is not masked**: the trees are bound live, and the
   scan ran at its start. And Documents and
   Projects are read-only inside, which limits the X nodes: a file agent
   cannot edit an index there (X2), and a visualizer must save under the
   scratch `work/` folder (X3), which the bench reads back afterwards.

   Self-tests run a shell in the sandbox and check: writes outside the
   scratch folder, to /var/tmp and to the real home fail or stay in memory
   (the probe says so from inside, and the real home is checked from
   outside); the sign-in can be read but not written; a sleep started on
   the host can be neither seen nor killed from inside and lives on; the
   sandbox's PID and IPC namespaces differ from the host's; a bench killed
   with SIGKILL leaves no sandbox process; masked files read empty inside
   and are untouched outside, a secret made between two starts is masked
   from the second, a folder named `.env` and a file named `.ssh` are
   masked, and a secret-named link to a folder, to a file or to
   /usr/bin/bash each refuse the start with the link named; and the crew
   server's caller check
   (SO_PEERCRED, then `collab.descends` walking /proc) finds a grandchild
   below its grandparent inside the namespace, not the reverse. The scratch
   daemon was also started inside it for each specialist, with no turn: it
   came up, published its crew, and `stop()` left nothing running. The
   bench refuses to run without `bwrap`.
2. **A scratch tree** (`run.py --root`, default a new folder under the temp
   directory, 0700, marked with `.agentvoice-appbench`; a `--root` that is
   not empty and has no marker is refused, and only a marked folder is
   ever deleted). HOME, XDG_CONFIG_HOME, XDG_DATA_HOME, XDG_STATE_HOME,
   XDG_CACHE_HOME, XDG_RUNTIME_DIR and TMPDIR all point inside it.
   `config/` holds the bench's own `omarchy/shell.json` with this plugin's
   entry, written by Python (never `omarchy bar set`); `data/` holds the
   agent folders (`agentvoice/agents/<id>/role.md`, `instructions.md`)
   written before start and a reflink copy of the Vosk model (never a link
   to the real one); the state file, cards, crew socket
   (`run/agentvoice/crew/calls.sock`), typed folder and Agents panel
   records are all scratch. The scratch HOME holds two links, Documents
   and Projects, to the real folders, for the file tasks; an answer that
   gives a path through them is read back as `~/...` before scoring.
   `projectDir` is the scratch `work/`.
3. **The sign-in, never on disk here.** CLAUDE_CONFIG_DIR is an in-memory
   folder inside the sandbox holding one file, `.credentials.json`, mounted
   read-only from the real one (the folder `omarchy-agent-account-home
   claude` names, ~/.claude when it names none) through a file descriptor.
   No copy is written to the scratch folder, so none can outlive a crash or
   a kill; nothing else from ~/.claude goes. It is refused when the access
   token expires within three hours, so the CLI has no reason to refresh
   it (a refresh could rotate the token the real folder holds); read-only,
   a refresh could not be written anyway. SIGINT, SIGTERM and SIGHUP to
   `run.py` stop the run cleanly: the daemon's process group is killed and
   the scratch folder removed (a self-test sends TERM and HUP to a driver
   and checks).
4. **No microphone, no speaker.** The daemon runs as `venv/bin/python -I -B
   bench/app-agents/daemon_shim.py --no-speak`. The shim puts
   `nomic/sounddevice.py` into `sys.modules["sounddevice"]` before
   `daemon/wake_listen.py` runs, so PortAudio is never loaded in that
   process: input streams refuse to open, which the daemon meets by running
   on silence ("no microphone (PortAudioError: bench: ...) -- typed messages
   still work", in every task's log), and output streams drop what they
   get. The shim prints at exit which `sounddevice` ran; every row records
   both lines (`no_microphone`).
5. **Nothing reaches the desktop.** `omarchy`, `omarchy-shell` (a card
   would otherwise summon the real overlay), `notify-send`, `hyprctl`, the
   launchers, `xdg-open`, `uwsm-app`, the clipboard, volume and media,
   `pw-dump`, `systemctl`, `loginctl`, `busctl`, `quickshell` and the
   Omarchy lock and version probes are stubs first on PATH that log their
   name and exit 0. The session's CLAUDE*, ANTHROPIC_*, OMARCHY_*, XDG_*,
   AGENTVOICE_*, DBUS_*, WAYLAND_* and HYPRLAND_* variables, DISPLAY and
   the SSH and GPG agents are dropped, and Omarchy's account dispatchers
   taken off PATH. A command named by its absolute path gets past a stub,
   but not past step 1: its sockets are not in the sandbox.
6. **A `claude` wrapper first on PATH** execs the real CLI with its stdout
   through `stamp.py`, which passes every line on unchanged and logs it with
   its arrival time to `logs/<agent>-<pid>.jsonl` (0600). For a specialist
   (matched by the agent id the daemon puts in the hook command) it also
   sets `--tools` and drops `--mcp-config` and `--plugin-dir`. `exec` keeps
   the CLI the daemon's own child, so the crew server's caller check
   (SO_PEERCRED ancestry) passes as it would live.
7. **A turn** is a file dropped into the scratch `run/agentvoice/typed/` as
   `agentvoice type` writes one (agent id on the first line, the text after,
   0600, renamed into place), to `main` or to the specialist's id. After the
   caller's `result` every process in the daemon's group but the outer
   bwrap gets SIGTERM, again for any that start meanwhile, until the daemon
   ends (bwrap passes no signal on, and its death would SIGKILL the daemon
   before it stopped cleanly), then the group gets SIGKILL for whatever is
   left, and the logs are moved to `tasks/<task>-<arm>/`. The group is read
   from the host's /proc, so the PID namespace does not hide the sandbox's
   processes from the stop. Each SIGTERM goes through a pidfd opened while
   the process is checked to be in the group, so a member that ended and
   whose number went to an unrelated process is not signalled. The daemon
   is not reaped until the end: whether it has exited is asked without
   reaping it (`waitid` with `WNOWAIT`), so the group's number, which is
   its, cannot pass to anyone else before the SIGKILL to the group. Nothing
   else in the bench reaps it (the task loop and `wait_ready` ask the same
   way; there is no SIGCHLD handler, and the other subprocesses it runs
   wait only for their own). If it turns out reaped by someone else
   (ECHILD), its number may already be another process's: `stop()` then
   signals nothing more, not even the group SIGKILL, and logs that. After
   the SIGKILL one deadline (5 s) covers the group emptying and the
   daemon's reaping; a daemon still not ended then is logged and left, and
   `stop()` returns. Self-tests cover each: a member replaced between
   listing and signal, the SIGKILL going while the exited leader is still
   a zombie, a leader reaped before the stop through its Popen and one
   reaped behind its back (ECHILD), both with no signal sent, and a group
   that never empties costing the deadline once (the final wait gets what
   is left of it). One window remains: between finding the daemon exited
   but unreaped and the group SIGKILL, a reap by anyone else would free
   its number. Nothing in the bench reaps it but `stop()` (no SIGCHLD
   handler, no `waitpid(-1)`, the Popen kept referenced, every other check
   through `leader()`), and that is why the window is safe, not its
   shortness.

An X node builds its scratch settings from its manifest the same way:
`Scratch(root, settings, folders, narrow)` with its own entry, then
`build()`, `start()`, `wait_ready(agents=(id,))`, `type(...)`, and
`measure.task_numbers(measure.read_logs(s.logs), caller, sent)`.

The bench's self-tests (`bench/app-agents/test_app_bench.py`, 87 cases) are not
run by `agentvoice-check`, which tests only `tests/`; wiring them in needs a
file there.

### False wakes against the number of names listened for

Not from recorded speech: there is none on this machine (`bench/corpus/wav`
is empty, and nothing else holds ordinary talk), so this is the §22-24 and
§61 recipe on synthesized speech instead, measured the same day with
`bench/app-agents/wake_crowd.py`: the eight installed Piper voices, -20 and
-28 dBFS over -60 dBFS noise, 30 sentences of ordinary talk that name
nobody (the corpus prompts and §61's shared sentences: 480 clips), scored
through the daemon's **first stage only** -- the Vosk grammar with the
shipped gate (-38 dBFS) and confidence (0.70), as `wake_names.vosk_pipe`
builds it, without the second check (Vosk and Whisper) or the verifier,
which exist to catch exactly these (§55). "hey computer" is the main phrase
and N agent names are added beside it in a fixed order (`wake_crowd.NAMES`;
"sora" is not in Vosk's small lexicon and is skipped, so the list starts at
finder, scout, sketch, hazel). Results:
`bench/app-agents/results/2026-12-19-wake-crowd.json`. The sixth name was
renamed for publication after the run (now "lyra"); its counts are the ones
measured with the name as it then was, another two-syllable name.

| agent names listened for | clips of ordinary talk that woke something (first stage) | the loudest names | "hey computer" heard |
|---|---|---|---|
| 0 | 18/480 (4%) | hey computer 18 | 28/32 |
| 1 | 90/480 (19%) | finder 72 | 28/32 |
| 2 | 123/480 (26%) | finder 67, scout 38 | 28/32 |
| 4 | 106/480 (22%) | finder 55, hazel 18, sketch 13 | 29/32 |
| 8 | 223/480 (46%) | echo 65, finder 49, atlas 35, nova 33 | 29/32 |
| 16 | 246/480 (51%) | echo 39, finder 33, nova 27, atlas 23, luna 23 | 29/32 |
| 32 | 259/480 (54%) | finder 32, willow 28, nova 22, quinn 22 | 29/32 |

- **Which name matters more than how many.** One name, "finder", took the
  first stage from 18 to 90 false wakes (5x). The count is not monotonic:
  two names gave 123, four gave 106, 14% fewer, because every word added
  to the grammar also competes for the clips the others matched, and can
  push one below the confidence line. Eight names, with "echo", "atlas"
  and "nova" among them, gave 223: 2.5x the one-name figure and 12x the
  figure with none. A clip counts once, so the curve flattens as names
  start to share the same clips (246 at 16, 259 at 32). The main phrase
  was heard as well with 32 names as with none.
- **For the tab's warning (G1):** a count alone would warn too late for a
  bad name and too early for good ones. A per-phrase check against a
  fixed set of ordinary talk is cheap (scoring all 480 clips took 16 to 21
  CPU seconds per list, synthesis aside) and says which phrase is the
  problem. None of this is a person in a room, and the second check and
  the verifier were left out on purpose: compare rows with each other, not
  with live false-wake rates.
- **Not measured:** the first agent name's own detection as the list grows
  (the clips said "Sora", which Vosk cannot hear); recorded speech; sherpa.

## 66. X1–X3: the three example application agents against R1's specialists

Measured 2026-12-20 on the `app-agents` branch (the file agent's and the
visualizer's hand-off arms after the XFIX merge, `701c8b8`). Same thirty
tasks, scorer and model (sonnet) as §65. Each example was built from
the recipe (`docs/app-agents/recipe.md` then, replaced since), passed `agentvoice app check`, was approved
only in the bench's scratch store, and replaced R1's hand-made specialist
in two arms: by itself, and on the Crew map behind main (main → agent,
`ask`, no card, exactly as R1's link). One run per task per arm.

### The route, and how it differs from §65

The examples ran in `scratch.py`'s sandboxed daemon, which R1 had started
but never run a model turn in. Every X node's driver (kept outside the repo)
changed the same things in memory, and nothing in `bench/` was edited:

- the stub for `omarchy-hyprland-session-locked` exits 1 (unlocked), not 0,
  which the daemon reads as "screen locked" and stops every turn on;
- the wrapper files an application agent's processes under its id (its hook
  command ends `<id> CALLER FP`) and does not narrow its tools;
- readiness also waits on the state's `app_agents`, not only `crew`;
- for the file agent and the visualizer, `HOME` inside the sandbox is the
  real home's path (the sandbox's empty in-memory home), so `~` means the
  same to the model and the hook; the file agent's driver also mounts
  Documents and Projects as folders, not links, and repeats the secret
  masks there.

Node BF has since put every one of these in the bench itself
(`scratch.py`: the lock stub, the wrapper, readiness, HOME and the folder
mounts; `run.py --app-agent DIR` puts an application agent in a
specialist's place), held by `tests/test_app_bench_route.py` and, where it
needs the sandbox, `bench/app-agents/test_route_sandbox.py` (the check's
"bench sandbox" line), so the committed route runs a model turn as the X
nodes ran theirs. These rows were measured before that, by the drivers.
R1's rows (§65) came from the earlier, unsandboxed route. The web example asks for effort `low`; R1's scout ran at
the default.

### The table (medians; cost is the sum over the ten tasks)

| job | arm | right | first output | answer | caller fresh input | total tokens | cost | asked |
|---|---|---|---|---|---|---|---|---|
| web | R1 scout, by itself | 10/10 | 2.0s | 7.8s | 1,290 | 10,982 | $0.12 | – |
| web | **web agent, by itself** | 10/10 | 2.9s | 8.2s | 974 | 9,050 | $0.13 | – |
| web | R1 hand-off | 10/10 | 2.0s | 2.5s | 9,366 | 23,748 | $0.41 | 0 |
| web | **web agent, hand-off** | 10/10 | 2.3s | 2.9s | 8,559 | 22,864 | $0.40 | 0 |
| files | R1 Finder, by itself | 10/10 | 1.6s | 7.0s | 4,487 | 25,676 | $0.26 | – |
| files | **file agent, by itself** | 9/10 | 2.1s | 8.3s | 3,215 | 25,521 | $0.24 | – |
| files | R1 hand-off | 9/10 | 2.7s | 6.9s | 10,450 | 49,242 | $0.56 | 1 |
| files | R1 told | 10/10 | 14.2s | 14.4s | 10,130 | 98,712 | $0.74 | 10 |
| files | **file agent, hand-off** | 8/10 | 2.6s | 16.6s | 9,520 | 98,308 | $0.79 | 8 |
| diagrams | R1 sketch, by itself | 9/10 | 1.4s | 2.1s | 952 | 4,113 | $0.06 | – |
| diagrams | **visualizer, by itself** | 7/10 | 53.9s | 61.7s | 15,774 | 104,498 | $0.75 | – |
| diagrams | R1 hand-off | 10/10 | 2.9s | 5.5s | 9,814 | 48,244 | $0.46 | 0 |
| diagrams | **visualizer, hand-off** | 7/10 (rescored; 1/10 as first scored) | 2.9s | 16.2s | 9,538 | 112,918 | $1.03 | 9 |

### What the numbers say

- **Web:** as good as R1's scout and a little cheaper, a little slower
  (effort low, sandbox). Main never asked it, as with R1: the routing line
  in main's prompt did not change that for web questions.
- **Files:** one fewer right by itself (a vague task, wrong best path).
  Behind main it was asked on 8 of 10 and right on all 8; both misses are
  tasks main answered alone. It is slower and dearer than R1's hand-off
  because main now actually hands off (R1's asked once); R1's "told" arm is
  the fair comparison, and it is level with it.
- **Visualizer, by itself:** its three misses and most of its time were
  cards nobody answered in the first run's sandbox: nothing told it what
  `~` is, it guessed a home folder, and its declared path did not match.
  XFIX added a line to an application agent's prompt saying where it may
  write; in the hand-off rerun no write card went up. The by-itself arm was
  not rerun after that fix. Its skill (a design skill of the person's own,
  delivered as an `own` copy) adds about 8,600 tokens to every call after
  it loads. It was
  an `own` copy because an `installed` skill then never reached a Claude
  Code application agent (launched with `--setting-sources ""`, it reads no
  skills folder); node SK since copies an `installed` skill into the
  agent's own plugin folder the same way.
- **Visualizer, hand-off:** main asked on 9 of 10 (R1's sketch: 0 of 30),
  every answer came back, and the visualizer's own file passes the scorer
  on all 9. Main relayed the file's path and a description, not the diagram,
  and the scorer then credited only main's answer and files: 1/10 as first
  scored. The person decided (2026-12-21) that the file the application
  agent wrote counts when main's answer relays its path, and only that: a
  file that agent wrote in that task, never any other path
  (`tasks.with_files`, `measure.py`'s `agent_written`, `run.py`'s `score`).
  The run's kept logs were rescored with that rule (`run.py --rescore`, the
  same task wording as the run, no model turn): 7/10. Six are the
  visualizer's files whose path main gave as one reference: a full path,
  or the folder and the file's whole name joined ("agent-visuals, named
  X.mmd", "X.mmd, in the agent-visuals folder"); each write counts only
  because the visualizer's own process reported it done before main
  answered. The seventh is the task main did alone. Of the other three
  passing files, one was relayed with its folder in one sentence and its
  name in the next, which the rule does not take as one reference (two
  words anywhere would also credit "I left agent-visuals empty and saved
  tea.mmd in drafts"); two by folder and by name without its extension
  (one said the extension separately, one did not say it), and the rule
  takes only the whole name.
  Every other column is unchanged by the rescore.
  Known limits of that relay scorer, left as they are (the person merged
  it as is, 2026-12-21): a full path is read up to a space or a comma even
  inside backticks, so `/p/tea.mmd,old` matches /p/tea.mmd; when main
  overwrites the agent's file at the same path and relays it, the agent's
  earlier content is scored; taking a non-matching path out of the answer
  can also cut a later, longer folder reference that starts with it, so a
  real relay can be missed; and a write is tied to the task by the ask's
  window and the agent's own id, not by a launch id, which the logs do not
  carry (each task runs alone in a fresh daemon).
- **Found by these runs, fixed before the reruns (XFIX):** no agent could
  call a Claude Code application agent; the launch deleted its own working
  folder before the first turn.

### What it rests on, and what it does not cover

One run per task per arm; the scratch daemon, not the person's; no wake
phrase, no card answered by a person, no delegate (the visualizer's
background work was not measured). The file tasks are the person's own and
are not in the repo. Answers and logs were kept outside the repo and
deleted where they held the person's paths.

## The word "dot" and the ryan voices (2026-12-22)

A reply was heard as gibberish. Rendered again and transcribed with
faster-whisper small.en (i7-1185G7, piper, onnxruntime 1.32.0; "garbled" is
under 0.75 of the words matching), five sentences with a spoken "dot", three
of them only in a file name or address:

| Voice | As espeak gives it | With a lighter stress |
|---|---|---|
| ryan-high | 5 of 5 garbled | 0 of 5 |
| ryan-medium | not run on these five; 2 of 3 on another two | 0 of 5 |

- Not the renderer: no graph optimisation and one thread gave the same. Not
  the random noise: 7 of 7 garbled at every noise setting tried, zero too. The
  model file matches its pinned hash.
- Only that word: in ryan-high "dock", "doctor", "hot", "lot", "spot" and "shot"
  in the same sentences came back whole. lessac-high (8 renders with "dot")
  and lessac-medium (24 of the reported sentence and its variants) did too,
  and supertonic_m4 (17).
- Rendering is under one lock, so two agents talking at once was not it.
- Not covered: the other installed voices, and nobody has listened to it.

`runtime.MISSPOKEN` holds the respelling.

## The glide mark and ryan-high (2026-12-26)

A reply was heard as nonsense again. espeak writes a small glide mark (ʲ)
between two vowels ("Theo", "video", "audio", "real", "see all", "three
agents"), and ryan-high garbles what follows it. Rendered at 115% and
transcribed; "garbled" is under 0.8 match:

| ryan-high | Garbled |
|---|---|
| Sentences with the mark, as espeak gives it | 12 of 27 |
| The same sentences, mark removed | 0 of 25 |

ryan-medium (0 of 15), amy-medium (0 of 15) and lessac-high (0 of 12) were fine
as they are. On 25 real sentences with the mark, the average match rose from
0.90 to 0.96. `runtime.MISSPOKEN` now drops the mark for ryan-high only. One
sentence ("He asks three agents...") came out slightly worse in one take.
Measured by transcribing; **not judged by ear**.
