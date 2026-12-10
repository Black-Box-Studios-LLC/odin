# Odin v0.1 — Build Report

Built and tested Dec 9, 2026 (evening, America/Chicago; the build
machine's clock is UTC, so file timestamps and transcript headers read
Dec 10). Builder: background ADA run, pre-authorized by Jeffery.
Scope: local build and honest testing only — no GitHub work.

## What was built

| File | What it is |
| --- | --- |
| `odin.py` | The tool. Single file, 574 lines, Python stdlib only; shells out to yt-dlp / ffmpeg / Deno. |
| `README.md` | What Odin is, install, usage, workarounds, honest limits. |
| `TOOLS.md` | Byte-for-byte copy of the spec (`~/workspace/your_files/black-box-studios/odin-tools.md`). |
| `samples/` | Test inputs and outputs (below). |
| `.venv/` | Project-local virtualenv holding yt-dlp (see Environment). |

`odin.py` behavior, per the tasking: URL or bare ID in → metadata via
yt-dlp → manual English captions tried first, auto-generated as
fallback (`--js-runtimes deno` when Deno is present, `--skip-download`,
`.vtt`) → VTT cleaned (timestamps/tags stripped, rolling duplication
removed word-by-word, paragraphs joined on cue-timing gaps) → `.md`
transcript with header (title, channel, video ID, caption source,
retrieval date), raw `.vtt` kept beside it. `--mp3` downloads best
audio and extracts MP3 via ffmpeg. `--clean-vtt FILE` runs the cleaner
on an existing `.vtt` with no download. Walled or failed downloads exit
with a plain-language message and a named fallback — no tracebacks.

## Environment

| Tool | State on this VM |
| --- | --- |
| Python | 3.12.3 (system) |
| yt-dlp | **Was missing from PATH.** Installed into the project venv: `.venv/bin/yt-dlp`, version **2026.12.06** (`pip install yt-dlp`). Odin finds it there automatically. |
| ffmpeg | Present: 8.1.2 at `/usr/bin/ffmpeg`. |
| Deno | Present: 2.9.8 at `~/.deno/bin/deno` (not on PATH; Odin checks that location and passes `--js-runtimes deno:<path>`). |

## Test results

| # | Input | Result | Evidence |
| --- | --- | --- | --- |
| 1 | Synthetic VTT with rolling duplication (`samples/synthetic-rolling.vtt`, hand-made) via `--clean-vtt` | **PASS** | `samples/synthetic-rolling.md`: every phrase appears exactly once, inline `<c>` timing tags stripped, 2 paragraphs with the break at the 5.5s pause, as designed. |
| 2 | Mo Bitar video `HHfUhakiUfU` (auto-captions), attempt 1 | **WALLED — failure path PASS, transcript not produced** | Metadata fetch succeeded; caption download failed: `ERROR: Unable to download video subtitles for 'en': HTTP Error 429: Too Many Requests`. The Android-client retry also failed. Odin exited **3** with a plain-language message naming the wall and the transcript-panel fallback. No traceback. |
| 3 | Mo Bitar video, attempt 2 (minutes later) | **WALLED — same** | Identical 429 on the subtitle endpoint, exit 3. The wall is persistent for that endpoint from this IP, not a one-off. |
| 4 | Bogus ID `AAAAAAAAAAA`, first run | **Graceful but misclassified** | yt-dlp: `ERROR: [youtube] AAAAAAAAAAA: This video is unavailable`. Odin's pattern list had "video unavailable" but not "**video is** unavailable", so it fell through to the generic message (still plain-language, exit 2, no traceback). |
| 5 | Bogus ID, after fix | **PASS** | Added the missing pattern to `odin.py`; re-run exits **4** with "YouTube says this video is unavailable (private, removed, or never existed)." |
| 6 | Ken Robinson TED talk `iG9CE55wbtY` | **PASS — full pipeline live** | Manual captions fetched. `samples/iG9CE55wbtY.md` (18,022 bytes, 202 paragraphs) + raw `samples/iG9CE55wbtY.en.vtt` kept. Header verified: correct title, channel (TED), ID, source "manual captions". Word-count check: raw cues 3,170 words → cleaned transcript 3,170 words (dedupe removed nothing and ate nothing); first and last spoken lines intact. |
| 7 | Same TED talk with `--mp3` | **PASS live** | `samples/iG9CE55wbtY.mp3`, 19,294,365 bytes; ffprobe duration 1203.4s (20:03), matching the talk's length. |
| 8 | Unit check: Markdown render with source = auto | **PASS (unit level)** | The auto-captions warning note and header line render correctly. This branch was not exercised by any live run (see below). |

## What failed, and why

- **The Mo Bitar transcript was not produced.** YouTube returned
  HTTP 429 on the subtitle download for that video, twice, minutes
  apart, including after the spec's Android player-client retry.
  Notably the wall is not total: the same video's *metadata* request
  succeeded both times, and another video's captions and audio
  downloaded fine in the same session. This matches the spec's warning
  (TOOLS.md, Job 3) that YouTube walls download clients per-endpoint
  and without warning. Odin's failure behavior — exit 3, plain
  language, fallback named — worked exactly as specified, live.
- **One real bug found and fixed during testing:** the
  unavailable-video classifier missed yt-dlp's actual wording
  ("This video is unavailable"). Fixed in `odin.py`
  (`UNAVAILABLE_PATTERNS` gained "video is unavailable") and re-tested
  (test 5).

## Verified live vs verified on synthetic input

- **Verified live, end to end:** metadata fetch; manual-caption fetch;
  URL → cleaned `.md` transcript; `--mp3` audio extraction; the 429
  wall path (twice); the unavailable-video path; exit codes 0, 3, 4.
- **Verified on synthetic input only:** the rolling-duplication
  removal — the cleaner's main job on auto-captions. The hand-made
  VTT reproduced YouTube's rolling style faithfully (overlapping
  two-line cues, inline timing tags) and cleaned perfectly, and the
  same dedupe code ran over the live manual-caption file and provably
  changed zero words there — but no live auto-caption file has been
  through it yet, because the only auto-caption target attempted was
  429-walled.
- **Not verified at all:** a live auto-caption download (fetch +
  fallback ordering on a video with auto but no manual captions — the
  fallback branch never fired live: the TED talk had manual captions,
  the Mo Bitar video walled first); the "Sign in to confirm you're not
  a bot" path (never encountered this session); the auto-source
  transcript header on a real download (unit-checked only, test 8).

## Known roughness (not failures)

- Paragraph breaks follow caption-cue timing, so they sometimes land
  mid-sentence (visible in the TED sample: "…running through the
  conference," / "which are relevant…"). 202 paragraphs for a 20-minute
  talk is choppier than ideal. No words are affected. A sentence-aware
  joiner is the obvious v0.2 improvement.

## Bottom line

Odin v0.1 works: the full pipeline is proven live on manual captions
(transcript + MP3), both failure paths are proven live and graceful,
and the one bug testing surfaced was fixed and re-tested. The single
unproven stage is the live auto-caption path — blocked by YouTube's
429 wall on the test video, not by a defect found in Odin — with its
cleaning stage verified on a faithful synthetic substitute. First live
auto-caption success should be logged here when a run gets through.
