# Odin

**Black Box Studios' YouTube transcript tool.** Give Odin a YouTube link
and it brings back the words: a clean, readable Markdown transcript built
from the video's own captions. Named for the god who sent out ravens to
gather what was said in the world — Odin fetches, it does not improvise.
Every word in the output came from the video's caption track.

## What it does

1. Fetches the video's captions with [yt-dlp](https://github.com/yt-dlp/yt-dlp)
   — creator-uploaded (manual) English captions first, YouTube's
   auto-generated captions as fallback. Captions only; the video itself
   is not downloaded for a transcript.
2. Cleans the raw `.vtt`: strips timestamps and markup, removes the
   rolling duplication auto-captions produce (each cue re-showing the
   previous cue's words), and joins the result into paragraphs.
3. Writes a `.md` transcript with a header — title, channel, video ID,
   caption source (manual vs auto-generated), retrieval date — and keeps
   the raw `.vtt` beside it for inspection.
4. With `--mp3`, also downloads the audio and extracts an MP3 via ffmpeg.

## Install

Odin's own code is Python 3 standard library only. It shells out to
three external tools:

| Tool | Why | Install |
| --- | --- | --- |
| yt-dlp | fetches captions and audio | `pip install yt-dlp` |
| ffmpeg | extracts the MP3 (`--mp3` only) | your package manager / [ffmpeg.org](https://ffmpeg.org) |
| Deno | answers YouTube's "prove you're not a bot" check | [deno.com](https://deno.com) |

On Windows (TYRAEL), the winget route in [TOOLS.md](TOOLS.md) covers all
three. Odin finds yt-dlp on your PATH or in a project-local `.venv`,
and Deno on your PATH or in `~/.deno/bin`. If Deno is missing Odin still
runs — it just has no answer if YouTube demands the bot check.

## Usage

```bash
# Transcript from a URL or a bare video ID
python3 odin.py https://www.youtube.com/watch?v=HHfUhakiUfU
python3 odin.py HHfUhakiUfU

# Choose the output directory
python3 odin.py HHfUhakiUfU -o transcripts/

# Transcript plus the audio as MP3
python3 odin.py HHfUhakiUfU --mp3

# Clean a .vtt you already have (no download)
python3 odin.py --clean-vtt path/to/captions.en.vtt -o out/
```

Output: `<video-id>.md` (the transcript), `<video-id>.<lang>.vtt` (the
raw captions, kept for the record), and `<video-id>.mp3` if requested.

Exit codes: `0` success · `2` usage error or missing tool · `3` YouTube
walled the download · `4` video unavailable or no English captions.
Failures print a plain-language explanation — never a raw traceback
(`--debug` shows one, for developers).

## The workarounds (from TOOLS.md, built in)

- **Bot check** — if Deno is present, every yt-dlp call carries
  `--js-runtimes deno`, which lets yt-dlp answer YouTube's
  "prove you're not a bot" challenge.
- **HTTP 429 (rate limit)** — a failed request is retried once with
  `--extractor-args "youtube:player_client=android"`, asking the way
  the YouTube Android app asks. This is a retry, not a guarantee.
- **Still walled** — Odin stops, says so plainly, and names the
  fallback: the video page's own **Show transcript** panel (expand the
  description under the player). Same caption text, fetched by hand.
  See TOOLS.md, Job 3.

## Honest limits (v0.1)

- **YouTube decides.** Caption and audio downloads come from a machine
  YouTube may rate-limit or bot-check at any time, per endpoint and
  without warning. Odin reports the wall; it cannot promise to climb it.
- **Auto-captions are YouTube's speech recognition.** Misspellings and
  missing punctuation in the source survive into the transcript; the
  header says when a transcript came from auto-generated captions.
- **Paragraph breaks are a heuristic** — a pause between caption cues
  (>2.5s) or a long paragraph reaching a sentence end. Breaks can land
  mid-sentence where the caption timing does. No words are added,
  reordered, or (by design of the dedupe check) removed.
- **English captions only** in v0.1 (`en`, `en-US`, `en-orig`).
- **Transcripts only, plus optional audio.** Video download, trimming,
  and contact sheets remain manual jobs — TOOLS.md documents them.

## Files

- `odin.py` — the tool (single file, stdlib only)
- `eyes.py` — Odin's eyes (v0.2, added 2026-12-12): a video file in, one
  timestamped transcript out. Frames grabbed at scene changes
  (adaptive threshold, interval fallback, method reported) **and** on a
  fixed caption interval (`--caption-interval`, default 2s; 0 disables)
  — captions change inside a shot where no scene cut fires, and the
  first Pantheon clip proved scene frames alone miss them (2 of 10
  scene frames carried a caption; 26 of 29 caption frames did). Audio
  transcribed by the local whisper helper. Merge doctrine: on-screen
  text wins; a conflict is a containment failure (most of a screen
  line's words absent from the overlapping audio), flagged, never
  smoothed.
  **For AI readers (the normal case):** every caption frame also gets
  a cropped caption band (`frames/caption/band_*.jpg` — small, cheap
  to read) and the run emits `captions.todo.json`. Read each band,
  replace its null with the exact on-screen text (`""` if empty), save
  as `captions.json`, then run `python3 eyes.py --merge-with
  captions.json --out <dir>` for `final_transcript.md` with deduped
  screen lines. The manifest's `reader` field repeats this contract,
  so an output folder explains itself to any agent that opens it.
  Tesseract, when installed, fills the bands itself.
- `wayback.py` — closest Wayback snapshot's readable text for a URL
- `lang/` — the agent-language kit (v0.1): `codec.py` (freight
  notation), `fipa.py` (FIPA-ACL lifecycle envelopes), `lojban.py`
  (reference glossary) — with the Dec 11, 2026 bake-off verdict and
  the converged stack recorded in `lang/README.md`
- `TOOLS.md` — the Odin tools spec this build follows
- `BUILD-REPORT.md` — what was tested, what passed, what didn't
- `samples/` — outputs from the build's own test runs
