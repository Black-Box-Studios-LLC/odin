#!/usr/bin/env python3
"""Eyes v0.2 — Odin's video module.

v0.2 is built for its real readers: AI agents. Alongside the full
frames it emits a cropped caption band for every caption frame (small,
cheap to read), a `captions.todo.json` sidecar an AI reader fills in
with the text it sees, and a `--merge-with` mode that folds those
readings back into the final transcript. The workflow, for any agent
picking this up cold:

  1. Run eyes.py on the video. You get frames/, frames_manifest.json,
     captions.todo.json, and a first merged_transcript.md (audio only
     where no frame text exists yet).
  2. Read each band image listed in captions.todo.json; replace its
     null with the exact on-screen text ("" if the band is empty).
     Save as captions.json.
  3. Run: python3 eyes.py --merge-with captions.json --out <dir>
     You get final_transcript.md — screen lines deduped, screen wins
     conflicts, conflicts flagged against the audio.

Given a video file, produce one timestamped transcript built from two
senses:

  * EARS — the audio track, transcribed locally by the Muse transcribe
    helper (faster-whisper). Words as heard.
  * EYES — frames grabbed at scene changes AND on a fixed caption
    interval (default every 2s). Both are needed: a caption can change
    inside one unbroken shot, so scene cuts alone miss most caption
    lines — proven on the first Pantheon clip, where only 2 of 10 scene
    frames carried a caption. Frames are read by OCR when tesseract is
    installed, or left as indexed stills for an AI reader when it is not.

The merge doctrine, proven on a Pantheon clip on 2026-12-12: on-screen
text WINS where it conflicts with the audio (the caption said
"industry"; the tiny speech model heard "nd string"). Conflicts are
flagged in the merged output, never smoothed over. Audio fills the
stretches where no caption shows.

Honesty rules, same as the rest of Odin:
  * A frame with no OCR available is listed as unread, never guessed.
  * A failed transcription is reported as failed; the frames still ship.
  * Nothing is summarized or invented. Output is what was seen and heard,
    with timestamps.

Stdlib only. External tools: ffmpeg/ffprobe (required), the transcribe
helper + a faster-whisper environment (for audio), tesseract (optional,
for OCR).

Usage:
  python3 eyes.py <video> [--out DIR] [--scene-threshold 0.4]
                  [--caption-interval 2] [--language en] [--no-audio]
                  [--max-frames 300]

Environment:
  ODIN_STT_PYTHON    python with faster-whisper (default: the local
                     stt-venv if present, else this interpreter)
  ODIN_WHISPER_MODEL faster-whisper model dir (default: the local
                     faster-whisper-tiny if present)
  ODIN_TRANSCRIBE    path to transcribe_chunks.py (default: the Muse
                     bundled helper)

Exit codes:
  0  success (notes may still flag unread frames)
  2  usage / input error
  3  ffmpeg or ffprobe missing or failed
  4  partial: frames delivered, transcription failed
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_HELPER = "/opt/muse/assets/audio/transcribe_chunks.py"


# ---------------------------------------------------------------- probes

def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def probe(path):
    if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
        return None, "ffmpeg/ffprobe not on PATH"
    r = run(["ffprobe", "-v", "quiet", "-print_format", "json",
             "-show_format", "-show_streams", str(path)])
    if r.returncode != 0:
        return None, "ffprobe failed: " + (r.stderr.strip().splitlines() or ["?"])[-1]
    return json.loads(r.stdout), None


def fmt_ts(seconds):
    m, s = divmod(int(seconds), 60)
    return f"{m:02d}:{s:02d}"


# ---------------------------------------------------------------- frames

def _scene_times(video, threshold):
    """Timestamps ffmpeg's scene select picks at this threshold."""
    r = run(["ffmpeg", "-hide_banner", "-i", str(video),
             "-vf", f"select='gt(scene,{threshold})',showinfo",
             "-f", "null", "-"])
    return [float(m) for m in re.findall(r"pts_time:([0-9.]+)", r.stderr)]


def extract_frames(video, frames_dir, threshold, max_frames, duration):
    """Grab frames at scene changes; return ([{t, file}], method).

    Adaptive: a filmed screen (a TV in a room) dilutes scene scores —
    the static room never changes — so if the requested threshold finds
    too few frames, step down through lower thresholds, and finally
    fall back to plain interval sampling. The method used is reported,
    never hidden.
    """
    frames_dir.mkdir(parents=True, exist_ok=True)
    want = max(3, int(duration // 20)) if duration else 3
    chosen, times = None, []
    for th in dict.fromkeys([threshold, 0.3, 0.2, 0.12]):
        times = _scene_times(video, th)
        if len(times) >= want:
            chosen = th
            break
    if chosen is None and times:
        chosen = 0.12
    pattern = str(frames_dir / "frame_%04d.jpg")
    if chosen is not None:
        run(["ffmpeg", "-loglevel", "error", "-i", str(video),
             "-vf", f"select='gt(scene,{chosen})',scale=1280:-2",
             "-vsync", "vfr", "-q:v", "3", "-y", pattern])
        method = f"scene@{chosen}"
    else:
        interval = 4
        run(["ffmpeg", "-loglevel", "error", "-i", str(video),
             "-vf", f"fps=1/{interval},scale=1280:-2",
             "-q:v", "3", "-y", pattern])
        times = [float(i * interval) for i in range(len(
            list(frames_dir.glob('frame_*.jpg'))))]
        method = f"interval-{interval}s"
    files = sorted(frames_dir.glob("frame_*.jpg"))
    frames = []
    seen_hashes = set()
    for i, f in enumerate(files[:max_frames]):
        digest = hashlib.md5(f.read_bytes()).hexdigest()
        if digest in seen_hashes:
            f.unlink()
            continue
        seen_hashes.add(digest)
        t = times[i] if i < len(times) else float(i)
        frames.append({"t": round(t, 2), "file": f.name, "kind": "scene"})
    return frames, method


def extract_caption_frames(video, frames_dir, interval, max_frames):
    """Grab frames on a fixed interval so caption changes are caught.

    Captions turn over inside a shot, where no scene cut fires, so the
    scene pass alone cannot be trusted to hold the words. Interval
    frames are kept whole (not cropped) so an AI reader sees the same
    frame a person would. Exact duplicates are dropped; near-duplicates
    are kept — deciding two captions are "the same" is a reading job,
    not a hashing job.
    """
    if interval <= 0:
        return []
    cap_dir = frames_dir / "caption"
    cap_dir.mkdir(parents=True, exist_ok=True)
    for old in cap_dir.glob("caption_*.jpg"):
        old.unlink()
    pattern = str(cap_dir / "caption_%04d.jpg")
    run(["ffmpeg", "-loglevel", "error", "-i", str(video),
         "-vf", f"fps=1/{interval},scale=1280:-2",
         "-q:v", "3", "-y", pattern])
    frames = []
    seen_hashes = set()
    for i, f in enumerate(sorted(cap_dir.glob("caption_*.jpg"))):
        if len(frames) >= max_frames:
            f.unlink()
            continue
        digest = hashlib.md5(f.read_bytes()).hexdigest()
        if digest in seen_hashes:
            f.unlink()
            continue
        seen_hashes.add(digest)
        # The caption band: bottom 40% of the frame, where captions live.
        # Small and cheap for an AI reader; the full frame stays for
        # context when the band is ambiguous.
        band_name = f"caption/band_{f.stem.split('_')[-1]}.jpg"
        run(["ffmpeg", "-loglevel", "error", "-i", str(f),
             "-vf", "crop=iw:ih*0.40:0:ih*0.60", "-q:v", "3",
             "-y", str(frames_dir / band_name)])
        frames.append({"t": round(i * interval, 2),
                       "file": f"caption/{f.name}", "kind": "caption",
                       "band": band_name})
    return frames


def ocr_frame(frames_dir, frame):
    """Read a frame's caption band with tesseract, if available."""
    if not shutil.which("tesseract"):
        return None
    src = frames_dir / frame["file"]
    band = frames_dir / (frame["file"] + ".band.png")
    # Captions live in the bottom third; OCR only that band.
    r = run(["ffmpeg", "-loglevel", "error", "-i", str(src),
             "-vf", "crop=iw:ih*0.35:0:ih*0.65", "-y", str(band)])
    if r.returncode != 0 or not band.exists():
        return None
    r = run(["tesseract", str(band), "stdout", "--psm", "6"])
    band.unlink(missing_ok=True)
    if r.returncode != 0:
        return None
    text = " ".join(r.stdout.split())
    return text or None


# ---------------------------------------------------------------- audio

def transcribe(video, out_dir, language):
    """Run the bundled transcribe helper; return (segments, error)."""
    helper = os.environ.get("ODIN_TRANSCRIBE", DEFAULT_HELPER)
    if not Path(helper).exists():
        return None, f"transcribe helper not found at {helper}"
    venv_py = Path.home() / "workspace" / "stt-venv" / "bin" / "python"
    python = os.environ.get("ODIN_STT_PYTHON") or (
        str(venv_py) if venv_py.exists() else sys.executable)
    model = os.environ.get("ODIN_WHISPER_MODEL") or str(
        Path.home() / "workspace" / "models" / "faster-whisper-tiny")
    tdir = out_dir / "audio"
    cmd = [python, helper, "--input", str(video), "--model", model,
           "--output-dir", str(tdir), "--chunk-seconds", "30"]
    if language:
        cmd += ["--language", language]
    r = run(cmd)
    tfile = tdir / "transcript.txt"
    if r.returncode != 0 or not tfile.exists():
        tail = (r.stdout + r.stderr).strip().splitlines()
        return None, "transcription failed: " + (tail[-1] if tail else "?")
    segments = []
    for line in tfile.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\[([0-9.]+)\s*-\s*([0-9.]+)\]\s*(.*)", line.strip())
        if m:
            segments.append({"start": float(m.group(1)),
                             "end": float(m.group(2)),
                             "text": m.group(3).strip()})
    return segments, None


# ---------------------------------------------------------------- merge

def word_set(text):
    return set(re.findall(r"[a-z0-9']+", text.lower()))


def jaccard(a, b):
    sa, sb = word_set(a), word_set(b)
    if not sa or not sb:
        return 1.0
    return len(sa & sb) / len(sa | sb)


def merge(frames, segments):
    """Build the merged timeline + conflict list. Screen text wins.

    A conflict is a containment failure, not a similarity failure: a
    screen line conflicts only when most of its words are ABSENT from
    the audio segment that overlaps it in time. (The v0.1 jaccard test
    flagged lines the audio segment contained verbatim, just because
    the segment was long — 24 false flags on the Pantheon clip.) At
    most one conflict per screen line, against its best-overlapping
    segment.
    """
    entries = []
    conflicts = []
    segs = segments or []
    for s in segs:
        entries.append({"t": s["start"], "kind": "audio", "text": s["text"]})
    for fr in frames:
        text = fr.get("ocr")
        if not text:
            continue
        entries.append({"t": fr["t"], "kind": "screen", "text": text})
        if not segs:
            continue
        overlapping = [s for s in segs if s["start"] <= fr["t"] <= s["end"]]
        if not overlapping:
            nearest = min(segs, key=lambda s: min(
                abs(fr["t"] - s["start"]), abs(fr["t"] - s["end"])))
            gap = min(abs(fr["t"] - nearest["start"]),
                      abs(fr["t"] - nearest["end"]))
            overlapping = [nearest] if gap <= 2 else []
        if not overlapping:
            conflicts.append({"t": fr["t"], "screen": text,
                              "audio": "(no audio segment here)"})
            continue
        words = word_set(text)
        best = max(overlapping,
                   key=lambda s: len(words & word_set(s["text"])))
        containment = (len(words & word_set(best["text"])) / len(words)
                       if words else 1.0)
        if containment < 0.6:
            conflicts.append({"t": fr["t"], "screen": text,
                              "audio": best["text"]})
    entries.sort(key=lambda e: e["t"])
    return entries, conflicts


# ---------------------------------------------------------------- main

READER_CONTRACT = (
    "AI reader: for each key (a caption-band image under frames/), "
    "replace the null with the exact on-screen text in that band, or "
    "\"\" if there is no text. Do not summarize or correct wording. "
    "Save the filled object as captions.json, then run: "
    "python3 eyes.py --merge-with captions.json --out <this dir>."
)


def load_audio_segments(out_dir):
    """Re-read segments from a previous run's audio transcript."""
    tfile = out_dir / "audio" / "transcript.txt"
    if not tfile.exists():
        return None
    segments = []
    for line in tfile.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\[([0-9.]+)\s*-\s*([0-9.]+)\]\s*(.*)", line.strip())
        if m:
            segments.append({"start": float(m.group(1)),
                             "end": float(m.group(2)),
                             "text": m.group(3).strip()})
    return segments


def merge_with_captions(out_dir, captions_path):
    """Fold an AI reader's filled captions sidecar into a final transcript."""
    manifest_path = out_dir / "frames_manifest.json"
    if not manifest_path.exists():
        print(f"eyes: no frames_manifest.json in {out_dir}", file=sys.stderr)
        return 2
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    readings = json.loads(Path(captions_path).read_text(encoding="utf-8"))
    frames = []
    read_count = 0
    for fr in manifest.get("frames", []):
        band = fr.get("band")
        if not band:
            continue
        text = readings.get(band)
        if text is None:
            continue
        read_count += 1
        frames.append({"t": fr["t"], "ocr": text.strip()})
    # A caption held across samples is one line: dedupe consecutive
    # identical screen texts, keeping the first timestamp.
    deduped = []
    for fr in sorted(frames, key=lambda f: f["t"]):
        if not fr["ocr"]:
            continue
        if deduped and deduped[-1]["ocr"] == fr["ocr"]:
            continue
        deduped.append(fr)
    segments = load_audio_segments(out_dir)
    entries, conflicts = merge(deduped, segments)
    duration = manifest.get("duration_seconds", 0)
    lines = [f"# Eyes final transcript — {Path(manifest.get('source', '')).name}",
             f"Duration {fmt_ts(duration)} · {len(deduped)} screen lines · "
             f"{len(segments) if segments else 0} audio segments · "
             f"{read_count} bands read",
             ""]
    for e in entries:
        lines.append(f"[{fmt_ts(e['t'])}] ({e['kind']}) {e['text']}")
    if conflicts:
        lines += ["", "## Conflicts (screen text wins)", ""]
        for c in conflicts:
            lines.append(f"- [{fmt_ts(c['t'])}] screen: \"{c['screen']}\" "
                         f"vs audio: \"{c['audio']}\"")
    (out_dir / "final_transcript.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"out": str(out_dir), "bands_read": read_count,
                      "screen_lines": len(deduped),
                      "conflicts": len(conflicts)}))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="eyes.py",
        description="Odin's eyes: frames + audio -> one merged transcript.")
    parser.add_argument("video", nargs="?", help="video file to watch")
    parser.add_argument("--merge-with", default=None, metavar="CAPTIONS_JSON",
                        help="fold a filled captions sidecar into "
                             "final_transcript.md (requires --out)")
    parser.add_argument("--out", default=None,
                        help="output directory (default: <video>_eyes)")
    parser.add_argument("--scene-threshold", type=float, default=0.4,
                        help="ffmpeg scene-change threshold (default 0.4)")
    parser.add_argument("--caption-interval", type=float, default=2.0,
                        help="seconds between caption frames; 0 disables "
                             "(default 2)")
    parser.add_argument("--language", default="en",
                        help="audio language, or 'auto' (default en)")
    parser.add_argument("--no-audio", action="store_true",
                        help="frames only, skip transcription")
    parser.add_argument("--max-frames", type=int, default=300)
    args = parser.parse_args(argv)

    if args.merge_with:
        if not args.out:
            print("eyes: --merge-with requires --out", file=sys.stderr)
            return 2
        return merge_with_captions(Path(args.out).expanduser(),
                                   args.merge_with)
    if not args.video:
        print("eyes: a video file is required (or use --merge-with)",
              file=sys.stderr)
        return 2

    video = Path(args.video).expanduser()
    if not video.is_file():
        print(f"eyes: no such file: {video}", file=sys.stderr)
        return 2
    out_dir = Path(args.out).expanduser() if args.out else (
        video.parent / (video.stem + "_eyes"))
    out_dir.mkdir(parents=True, exist_ok=True)

    info, err = probe(video)
    if err:
        print(f"eyes: {err}", file=sys.stderr)
        return 3
    duration = float(info.get("format", {}).get("duration", 0) or 0)
    streams = info.get("streams", [])
    has_audio = any(s.get("codec_type") == "audio" for s in streams)

    frames_dir = out_dir / "frames"
    frames, frame_method = extract_frames(
        video, frames_dir, args.scene_threshold, args.max_frames, duration)
    caption_frames = extract_caption_frames(
        video, frames_dir, args.caption_interval, args.max_frames)
    if caption_frames:
        frame_method += f"+caption@{args.caption_interval:g}s"
        frames = sorted(frames + caption_frames, key=lambda fr: fr["t"])
    if not frames:
        print("eyes: ffmpeg frame extraction produced no frames",
              file=sys.stderr)
        return 3

    ocr_available = bool(shutil.which("tesseract"))
    for fr in frames:
        fr["ocr"] = ocr_frame(frames_dir, fr)

    segments, terr = None, None
    if has_audio and not args.no_audio:
        lang = None if args.language == "auto" else args.language
        segments, terr = transcribe(video, out_dir, lang)

    entries, conflicts = merge(frames, segments)

    manifest = {
        "source": str(video),
        "duration_seconds": round(duration, 2),
        "frame_method": frame_method,
        "scene_frames": sum(1 for fr in frames if fr.get("kind") == "scene"),
        "caption_frames": len(caption_frames),
        "frames": frames,
        "ocr_available": ocr_available,
        "audio_segments": len(segments) if segments else 0,
        "transcription_error": terr,
        "conflicts": conflicts,
        "reader": READER_CONTRACT,
    }
    (out_dir / "frames_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8")
    if not ocr_available:
        todo = {fr["band"]: None for fr in caption_frames if fr.get("band")}
        (out_dir / "captions.todo.json").write_text(
            json.dumps(todo, indent=2), encoding="utf-8")

    lines = [f"# Eyes transcript — {video.name}",
             f"Duration {fmt_ts(duration)} · {len(frames)} frames · "
             f"{len(segments) if segments else 0} audio segments",
             ""]
    if not ocr_available:
        lines.append("> Frame text: NOT read (no tesseract on this machine). "
                     "Frames are indexed in frames_manifest.json for an AI "
                     "reader.")
        lines.append("")
    if terr:
        lines.append(f"> Audio: transcription FAILED — {terr}")
        lines.append("")
    for e in entries:
        lines.append(f"[{fmt_ts(e['t'])}] ({e['kind']}) {e['text']}")
    if conflicts:
        lines += ["", "## Conflicts (screen text wins)", ""]
        for c in conflicts:
            lines.append(f"- [{fmt_ts(c['t'])}] screen: \"{c['screen']}\" "
                         f"vs audio: \"{c['audio']}\"")
    (out_dir / "merged_transcript.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps({"out": str(out_dir), "frames": len(frames),
                      "caption_frames": len(caption_frames),
                      "frame_method": frame_method,
                      "ocr": ocr_available,
                      "audio_segments": len(segments) if segments else 0,
                      "conflicts": len(conflicts),
                      "transcription_error": terr}))
    return 4 if terr and not args.no_audio else 0


if __name__ == "__main__":
    sys.exit(main())
