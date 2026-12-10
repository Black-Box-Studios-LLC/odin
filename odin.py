#!/usr/bin/env python3
"""Odin v0.1 — Black Box Studios YouTube transcript tool.

Given a YouTube URL or video ID, fetch the video's captions with yt-dlp
(manual English captions first, auto-generated as fallback), clean the
.vtt into a readable transcript, and write a Markdown file. Optionally
(--mp3) also download the audio and extract an MP3 via ffmpeg.

Design follows TOOLS.md (the Odin tools spec):
  * Captions before downloads.
  * Deno answers YouTube's "prove you're not a bot" check (--js-runtimes).
  * HTTP 429 -> retry once with the Android player client.
  * When YouTube walls the download entirely, exit with a plain-language
    message naming the fallback (the on-site transcript panel) — never a
    raw traceback.

Odin's own code is Python standard library only. yt-dlp, ffmpeg and Deno
are external tools it shells out to.

Exit codes:
  0  success
  2  usage error / required tool missing
  3  YouTube walled the download (rate limit or bot check)
  4  video unavailable, or no English captions exist
"""

import argparse
import datetime
import html
import json
import os
import re
import shutil
import subprocess
import sys

VERSION = "0.1.0"

# Substrings (matched case-insensitively) that mean "YouTube is walling us".
WALL_PATTERNS = (
    "http error 429",
    "too many requests",
    "sign in to confirm you're not a bot",
    "sign in to confirm you’re not a bot",
    "please sign in",
    "bot check",
    "rate limit",
    "rate-limit",
)

UNAVAILABLE_PATTERNS = (
    "video unavailable",
    "video is unavailable",
    "private video",
    "this video is no longer available",
    "has been removed",
    "account associated with this video has been terminated",
)

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
URL_ID_RES = (
    re.compile(r"[?&]v=([A-Za-z0-9_-]{11})"),
    re.compile(r"youtu\.be/([A-Za-z0-9_-]{11})"),
    re.compile(r"/(?:shorts|live|embed)/([A-Za-z0-9_-]{11})"),
)

FALLBACK_MESSAGE = (
    "Fallback (TOOLS.md, Job 3): open the video on youtube.com in a "
    "browser, expand the description under the player, click "
    "\"Show transcript\", and copy the timestamped panel text. It is the "
    "same caption text this download would have fetched."
)


class OdinError(Exception):
    """An error with a plain-language message and an exit code."""

    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


class WalledError(OdinError):
    def __init__(self, detail):
        message = (
            "YouTube refused the download — it is rate-limiting this "
            "machine or demanding a bot check, and the workarounds in "
            "TOOLS.md (Deno JS runtime, Android player client) did not "
            "get through.\n"
            f"yt-dlp said: {detail}\n"
            + FALLBACK_MESSAGE
        )
        super().__init__(message, code=3)


def find_tool(name, extra_paths=()):
    """Locate an executable on PATH or in known extra locations."""
    found = shutil.which(name)
    if found:
        return found
    for path in extra_paths:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def find_ytdlp():
    """yt-dlp: PATH first, then this project's own venv."""
    found = shutil.which("yt-dlp")
    if found:
        return found
    here = os.path.dirname(os.path.abspath(__file__))
    for candidate in (
        os.path.join(here, ".venv", "bin", "yt-dlp"),
        os.path.join(here, ".venv", "Scripts", "yt-dlp.exe"),
    ):
        if os.path.isfile(candidate):
            return candidate
    return None


def find_deno():
    home = os.path.expanduser("~")
    return find_tool("deno", (os.path.join(home, ".deno", "bin", "deno"),))


def parse_video_id(text):
    """Return (video_id, url) from a URL or bare video ID."""
    text = text.strip()
    if VIDEO_ID_RE.match(text):
        return text, f"https://www.youtube.com/watch?v={text}"
    for pattern in URL_ID_RES:
        match = pattern.search(text)
        if match:
            return match.group(1), text
    if "youtube" in text or "youtu.be" in text:
        # A YouTube URL in a shape we don't recognise — hand it to yt-dlp
        # as-is; it understands more shapes than we do.
        return None, text
    raise OdinError(
        f"{text!r} doesn't look like a YouTube URL or an 11-character "
        "video ID. Paste the full watch URL or the bare video ID."
    )


def classify_failure(output):
    """Map yt-dlp output to an OdinError, or None if unrecognised."""
    low = output.lower()
    for pattern in WALL_PATTERNS:
        if pattern in low:
            return WalledError(last_error_line(output))
    for pattern in UNAVAILABLE_PATTERNS:
        if pattern in low:
            return OdinError(
                "YouTube says this video is unavailable (private, "
                "removed, or never existed). Check the link and try "
                "again.\n"
                f"yt-dlp said: {last_error_line(output)}",
                code=4,
            )
    return None


def last_error_line(output):
    for line in reversed(output.strip().splitlines()):
        if "ERROR" in line or "error" in line.lower():
            return line.strip()
    lines = output.strip().splitlines()
    return lines[-1].strip() if lines else "(no output)"


def run(cmd, timeout):
    """Run a command, returning (returncode, combined output)."""
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout or ""
    except subprocess.TimeoutExpired:
        raise OdinError(
            f"Command timed out after {timeout}s: {' '.join(cmd[:2])} …"
        )
    except FileNotFoundError:
        raise OdinError(f"Could not execute {cmd[0]!r} — is it installed?")


def ytdlp_base(ytdlp, deno, android=False):
    cmd = [ytdlp, "--no-playlist", "--no-warnings"]
    if deno:
        # --js-runtimes accepts name or name:path; pass the path when
        # Deno is not on PATH so yt-dlp can still find it.
        if os.path.dirname(deno):
            cmd += ["--js-runtimes", f"deno:{deno}"]
        else:
            cmd += ["--js-runtimes", "deno"]
    if android:
        cmd += ["--extractor-args", "youtube:player_client=android"]
    return cmd


def run_ytdlp(ytdlp, deno, args, timeout=300):
    """Run yt-dlp; on a 429, retry once with the Android player client.

    Raises WalledError / OdinError on classified failures. Returns the
    combined output on success.
    """
    code, out = run(ytdlp_base(ytdlp, deno) + args, timeout)
    if code == 0:
        return out
    error = classify_failure(out)
    if isinstance(error, WalledError) and "429" in out:
        # Spec workaround: the Android player client is usually let
        # through when the web client is rate-limited.
        code, out = run(ytdlp_base(ytdlp, deno, android=True) + args, timeout)
        if code == 0:
            return out
        error = classify_failure(out) or error
    if error is not None:
        raise error
    raise OdinError(
        "yt-dlp failed for a reason Odin doesn't recognise.\n"
        f"yt-dlp said: {last_error_line(out)}"
    )


def fetch_metadata(ytdlp, deno, url):
    """Fetch title/channel via yt-dlp's JSON dump. Degrades to {} if the
    metadata call fails but the failure isn't a wall/unavailable error —
    the caption call that follows is the one that matters."""
    out = run_ytdlp(
        ytdlp, deno, ["--dump-single-json", "--skip-download", url],
        timeout=180,
    )
    try:
        data = json.loads(out)
    except (json.JSONDecodeError, TypeError):
        return {}
    return {
        "title": data.get("title") or "",
        "channel": data.get("channel") or data.get("uploader") or "",
    }


def fetch_captions(ytdlp, deno, url, workdir, video_id):
    """Download caption .vtt files. Returns (vtt_path, source) where
    source is 'manual' or 'auto'. Manual captions are tried first."""
    stem = video_id or "video"
    attempts = (
        ("manual", ["--write-subs"]),
        ("auto", ["--write-auto-subs"]),
    )
    for source, flags in attempts:
        args = flags + [
            "--sub-langs", "en,en-US,en-orig",
            "--sub-format", "vtt",
            "--skip-download",
            "-o", os.path.join(workdir, f"{stem}.%(ext)s"),
            url,
        ]
        run_ytdlp(ytdlp, deno, args, timeout=300)
        vtt = pick_vtt(workdir, stem)
        if vtt:
            return vtt, source
    raise OdinError(
        "This video has no English captions — neither creator-uploaded "
        "nor auto-generated — so there is no transcript to build. "
        + FALLBACK_MESSAGE,
        code=4,
    )


def pick_vtt(workdir, stem):
    """Choose the best .vtt among what yt-dlp wrote: plain .en first."""
    candidates = []
    for name in os.listdir(workdir):
        if name.startswith(stem) and name.endswith(".vtt"):
            candidates.append(os.path.join(workdir, name))
    if not candidates:
        return None

    def rank(path):
        name = os.path.basename(path)
        if name == f"{stem}.en.vtt":
            return 0
        if ".en-orig" in name:
            return 1
        if ".en" in name:
            return 2
        return 3

    candidates.sort(key=rank)
    return candidates[0]


# ---------------------------------------------------------------------------
# VTT cleaning
# ---------------------------------------------------------------------------

TIMESTAMP_RE = re.compile(
    r"(\d+):(\d{2}):(\d{2})\.(\d{3})\s*-->"
)
TAG_RE = re.compile(r"<[^>]+>")


def parse_timestamp(text):
    match = TIMESTAMP_RE.search(text)
    if not match:
        return None
    hours, minutes, seconds, millis = (int(g) for g in match.groups())
    return hours * 3600 + minutes * 60 + seconds + millis / 1000.0


def parse_vtt(text):
    """Parse VTT text into a list of (start_seconds, cue_text)."""
    cues = []
    current_start = None
    current_lines = []

    def flush():
        if current_start is not None and current_lines:
            joined = " ".join(current_lines)
            joined = html.unescape(TAG_RE.sub("", joined))
            joined = re.sub(r"\s+", " ", joined).strip()
            if joined:
                cues.append((current_start, joined))

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if "-->" in line:
            flush()
            current_start = parse_timestamp(line)
            current_lines = []
        elif line == "":
            flush()
            current_start = None
            current_lines = []
        elif line.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")):
            continue
        elif current_start is not None:
            current_lines.append(line)
        # Lines before the first timestamp (headers, cue identifiers)
        # are ignored.
    flush()
    return cues


def dedupe_rolling(cues):
    """Remove rolling-caption duplication.

    Auto-generated captions repeat themselves: each cue re-shows words
    the previous cue already showed. Work word by word — for each cue,
    drop the longest prefix that matches the tail of everything kept so
    far. Returns a list of (start_seconds, new_text) with only the words
    each cue actually adds.
    """
    kept_words = []
    result = []
    for start, text in cues:
        words = text.split()
        overlap = 0
        max_overlap = min(len(kept_words), len(words))
        for size in range(max_overlap, 0, -1):
            if kept_words[-size:] == words[:size]:
                overlap = size
                break
        new_words = words[overlap:]
        kept_words.extend(new_words)
        result.append((start, " ".join(new_words)))
    return result


def join_paragraphs(deduped, gap_seconds=2.5, soft_cap=600):
    """Join per-cue fragments into paragraphs. A new paragraph starts
    when the speaker pauses (gap between cue starts) or when the
    current paragraph is long and reaches a sentence end."""
    paragraphs = []
    current = ""
    prev_start = None
    for start, text in deduped:
        if not text:
            continue
        if current:
            gap = (start - prev_start) if prev_start is not None else 0
            if gap > gap_seconds or (
                len(current) > soft_cap and current.rstrip()[-1:] in ".!?"
            ):
                paragraphs.append(current)
                current = ""
        current = f"{current} {text}".strip()
        prev_start = start
    if current:
        paragraphs.append(current)
    return paragraphs


def clean_vtt(vtt_text):
    """Full cleaning pipeline: VTT text -> list of paragraphs."""
    return join_paragraphs(dedupe_rolling(parse_vtt(vtt_text)))


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def render_markdown(meta, paragraphs):
    today = datetime.date.today().isoformat()
    lines = [
        f"# {meta.get('title') or 'Untitled video'}",
        "",
        f"- **Channel:** {meta.get('channel') or 'unknown'}",
        f"- **Video:** {meta.get('url') or ''}",
        f"- **Video ID:** {meta.get('video_id') or 'unknown'}",
        f"- **Caption source:** {meta.get('source') or 'unknown'}",
        f"- **Retrieved:** {today} (Odin v{VERSION})",
        "",
        "---",
        "",
    ]
    if meta.get("source") == "auto":
        lines += [
            "> These captions were auto-generated by YouTube. Expect "
            "speech-recognition misspellings and missing punctuation "
            "in places.",
            "",
        ]
    for paragraph in paragraphs:
        lines.append(paragraph)
        lines.append("")
    return "\n".join(lines)


def extract_mp3(ytdlp, deno, url, outdir, video_id):
    """Download best audio and extract an MP3 via ffmpeg (through
    yt-dlp's post-processor). Returns the mp3 path."""
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise OdinError(
            "ffmpeg is not installed, and Odin needs it to extract the "
            "MP3. Install ffmpeg (see README.md) and try again."
        )
    stem = video_id or "audio"
    args = [
        "-f", "bestaudio/best",
        "-x", "--audio-format", "mp3", "--audio-quality", "2",
        "--ffmpeg-location", ffmpeg,
        "-o", os.path.join(outdir, f"{stem}.%(ext)s"),
        url,
    ]
    run_ytdlp(ytdlp, deno, args, timeout=900)
    path = os.path.join(outdir, f"{stem}.mp3")
    if not os.path.isfile(path):
        raise OdinError("The audio download finished but no MP3 file "
                        "appeared — the extraction step failed.")
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="odin",
        description="Fetch a YouTube video's captions with yt-dlp and "
                    "write a clean Markdown transcript.",
    )
    parser.add_argument("target", nargs="?",
                        help="YouTube URL or 11-character video ID")
    parser.add_argument("-o", "--out", default=".",
                        help="output directory (default: current dir)")
    parser.add_argument("--mp3", action="store_true",
                        help="also download the audio and extract an MP3")
    parser.add_argument("--clean-vtt", metavar="FILE",
                        help="clean an existing .vtt file into a .md "
                             "transcript instead of downloading")
    parser.add_argument("--debug", action="store_true",
                        help="show a traceback on unexpected errors")
    args = parser.parse_args(argv)

    try:
        return run_main(args)
    except OdinError as error:
        print(f"\nOdin: {error}", file=sys.stderr)
        return error.code
    except Exception:  # never leak a raw traceback by default
        if args.debug:
            raise
        print("\nOdin: something unexpected went wrong. Re-run with "
              "--debug to see the technical detail.", file=sys.stderr)
        return 2


def run_main(args):
    os.makedirs(args.out, exist_ok=True)

    if args.clean_vtt:
        with open(args.clean_vtt, encoding="utf-8", errors="replace") as fh:
            paragraphs = clean_vtt(fh.read())
        if not paragraphs:
            raise OdinError("No caption text found in that .vtt file.",
                            code=4)
        stem = os.path.splitext(os.path.basename(args.clean_vtt))[0]
        meta = {"title": f"Transcript cleaned from {stem}.vtt",
                "source": "local .vtt file", "video_id": stem}
        out_path = os.path.join(args.out, f"{stem}.md")
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(render_markdown(meta, paragraphs))
        print(f"Transcript written: {out_path} "
              f"({len(paragraphs)} paragraphs)")
        return 0

    if not args.target:
        raise OdinError("Give Odin a YouTube URL or video ID. "
                        "Example: odin.py https://www.youtube.com/watch?v=…")

    ytdlp = find_ytdlp()
    if not ytdlp:
        raise OdinError(
            "yt-dlp is not installed. Odin needs it to fetch captions.\n"
            "Install it with:  pip install yt-dlp\n"
            "(On TYRAEL the winget route in TOOLS.md also works.)"
        )
    deno = find_deno()
    if not deno:
        print("Note: Deno not found — continuing without it. If YouTube "
              "demands a bot check, install Deno (see TOOLS.md).",
              file=sys.stderr)

    video_id, url = parse_video_id(args.target)
    if video_id is None:
        # Unrecognised URL shape: ask yt-dlp what the ID is.
        out = run_ytdlp(ytdlp, deno, ["--print", "%(id)s", url],
                        timeout=120)
        video_id = out.strip().splitlines()[-1].strip()

    print(f"Fetching metadata for {video_id} …")
    meta = fetch_metadata(ytdlp, deno, url)
    meta.update({"video_id": video_id, "url": url})

    print("Fetching captions (manual English first, auto as fallback) …")
    vtt_path, source = fetch_captions(ytdlp, deno, url, args.out, video_id)

    with open(vtt_path, encoding="utf-8", errors="replace") as fh:
        paragraphs = clean_vtt(fh.read())
    if not paragraphs:
        raise OdinError("Captions downloaded but no text could be "
                        "extracted from them.", code=4)

    out_path = os.path.join(args.out, f"{video_id}.md")
    header_meta = {
        "title": meta.get("title"),
        "channel": meta.get("channel"),
        "url": url,
        "video_id": video_id,
        "source": ("manual captions" if source == "manual"
                   else "auto"),
    }
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(render_markdown(header_meta, paragraphs))
    print(f"Transcript written: {out_path} "
          f"({len(paragraphs)} paragraphs, source: "
          f"{'manual' if source == 'manual' else 'auto-generated'} "
          f"captions; raw captions kept at {vtt_path})")

    if args.mp3:
        print("Downloading audio and extracting MP3 …")
        mp3_path = extract_mp3(ytdlp, deno, url, args.out, video_id)
        print(f"MP3 written: {mp3_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
