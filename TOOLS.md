# Odin — Tools

The Odin transcription pipeline's front end: getting a video's words (and,
when needed, the video itself) off YouTube reliably. These are the tools
Black Box Studios uses, why each is here, and the exact commands that have
worked in production (first run: December 1, 2026, the Limitless clip and
Richie's "Otherside").

House rules for this list:

- **No vendored binaries.** Tools are installed from their own upstreams and
  pinned by version (below). A repo holds our playbook, not other people's
  executables.
- **Vet before install.** An installed tool is code running on our machines;
  it gets the same read-first treatment as any dependency.
- **Captions before downloads.** If a video has captions, take the caption
  file — it is smaller, faster, and exactly what a transcript needs. Download
  the video itself only when the job needs pictures or sound.

## The tools

| Tool | Job | License | Home |
| --- | --- | --- | --- |
| yt-dlp | Downloads video/audio and caption files from YouTube | Unlicense (public domain) | https://github.com/yt-dlp/yt-dlp — **forked to this org** as insurance against upstream disappearance |
| ffmpeg | Extracts audio, trims clips, builds contact sheets | LGPL 2.1+ (some builds GPL) | https://ffmpeg.org — link and pin; never redistribute binaries from our repos |
| Deno | JavaScript runtime that lets yt-dlp answer YouTube's "prove you're not a bot" challenge | MIT | https://deno.com |

Versions: pin the exact versions in use here on the first Odin build
(`yt-dlp --version`, `ffmpeg -version`, `deno --version` on the build
machine). The Dec 1, 2026 runs predate this file and did not record them.

## Install (Windows, TYRAEL)

```powershell
winget install yt-dlp.yt-dlp
winget install Gyan.FFmpeg
irm https://deno.land/install.ps1 | iex
```

Close and reopen the terminal, then verify: `yt-dlp --version`,
`ffmpeg -version`, `deno --version`.

## Job 1 — Captions (the transcript path)

Ask yt-dlp for the caption file directly; YouTube serves captions as a
separate file (the same one the player downloads when subtitles are on):

```powershell
yt-dlp --js-runtimes deno --write-subs --write-auto-subs --sub-langs "en.*" --skip-download -o "transcript.%(ext)s" "VIDEO_URL"
```

Prefer the creator's manual captions when they exist; the auto-generated
track is the fallback and carries speech-recognition misspellings — a
transcript built from it should say so.

## Job 2 — The video itself (clips and review copies)

```powershell
yt-dlp --js-runtimes deno -f "bestvideo[height<=720]+bestaudio/best" --merge-output-format mp4 -o "clip.%(ext)s" "VIDEO_URL"
```

- `--js-runtimes deno` — answers the bot check. Without it, expect
  `Sign in to confirm you're not a bot`.
- 720p is plenty for review and for X; it keeps files small.

Audio only (what "Otherside" needed):

```powershell
ffmpeg -i otherside.mp4 -vn -c:a libmp3lame -q:a 2 otherside.mp3
```

## Job 3 — The fallback when downloads are walled

YouTube rate-limits and IP-blocks download clients without warning
(HTTP 429; this studio hit it repeatedly Dec 4–7, 2026). When Job 1 and
Job 2 are both walled, the words are still reachable through the site
itself: open the video page, expand the description, click
**Show transcript**, and read the timestamped caption panel. Slower and
manual, but it has never failed us. A transcript pulled this way is the
same auto-caption text Job 1 would have fetched.

## Workarounds that have actually worked

- **Bot check** (`Sign in to confirm you're not a bot`) → Deno installed
  and `--js-runtimes deno` on the command.
- **HTTP 429 / timeouts** → add
  `--extractor-args "youtube:player_client=android"` — asks the way the
  YouTube Android app asks; usually let through.
- **No sound in the download** → the `-f` option is missing its
  `+bestaudio` half.
- **Wrong upload** (many uploads share a title) → build a contact sheet
  and look at the frames before trusting the title:

```powershell
ffmpeg -i clip.mp4 -vf "fps=1/10,scale=320:-1,tile=6x5" -frames:v 1 contact.jpg
```

## Trimming (for X posting)

```powershell
ffmpeg -ss 18 -i clip.mp4 -t 47 -c:v libx264 -preset medium -crf 20 -pix_fmt yuv420p -c:a aac -b:a 128k -movflags +faststart out.mp4
```

`-pix_fmt yuv420p` is the pixel format X expects; `+faststart` lets the
video start playing immediately. Free X accounts cap video at 2:20;
Premium allows up to 10 minutes; the file-size cap is 512 MB either way.

---

Full narrative version of this workflow (written for a human at a
keyboard): `how-to-download-and-edit-clips.md`, Dec 1, 2026, in the
studio library under limitless-pill-clip/.
