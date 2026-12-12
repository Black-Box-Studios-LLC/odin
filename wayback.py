#!/usr/bin/env python3
"""Wayback v0.1 — Odin's Wayback Machine module.

Given a URL, find its closest Wayback Machine snapshot and return the
readable text of the archived page.

The use case: metered or paywalled pages (Medium is the standing example)
where a live fetch comes back truncated at the intro. The archive often
holds the whole article. This module asks the Wayback availability API for
the closest snapshot, fetches the snapshot's RAW archived HTML (the `id_`
form — the page as it was captured, without the Wayback toolbar and
rewritten links injected), and extracts the main readable text.

Honesty rules, same as the rest of Odin:
  * No snapshot -> say "not archived", plainly. Never fall back to the
    live page and present it as the archive.
  * Network trouble -> a plain-language error, never a raw traceback,
    never fabricated content.
  * What comes back is the archived text only — scripts, styles, nav
    and other chrome are stripped, entities unescaped, whitespace
    collapsed. Nothing is summarized or invented.

Stdlib only (urllib, json, re, html.parser). No third-party dependencies.

Usage:
  python3 wayback.py <url>          # snapshot info, then the archived text
  python3 wayback.py --info <url>   # snapshot metadata only

Exit codes:
  0  success
  2  usage error
  3  no snapshot exists (page not archived)
  4  network / fetch error
"""

import argparse
import datetime
import gzip
import io
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zlib
from html.parser import HTMLParser

VERSION = "0.1.0"

AVAILABILITY_API = "https://archive.org/wayback/available"
USER_AGENT = "Odin-Wayback/0.1 (+https://github.com/Black-Box-Studios-LLC/odin)"
FETCH_TIMEOUT = 30  # seconds


class WaybackError(Exception):
    """A plain-language failure: not archived, or the archive unreachable."""


def _get(url):
    """GET a URL and return the body as text. Raises WaybackError."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as resp:
            raw = resp.read()
            encoding = (resp.headers.get("Content-Encoding") or "").lower()
            if encoding == "gzip" or raw[:2] == b"\x1f\x8b":
                raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
            elif encoding == "deflate":
                raw = zlib.decompress(raw)
            charset = resp.headers.get_content_charset() or "utf-8"
            return raw.decode(charset, errors="replace")
    except urllib.error.HTTPError as exc:
        raise WaybackError("HTTP %s fetching %s" % (exc.code, url)) from exc
    except urllib.error.URLError as exc:
        raise WaybackError("network error fetching %s: %s" % (url, exc.reason)) from exc
    except TimeoutError as exc:
        raise WaybackError("timed out fetching %s" % url) from exc


def find_snapshot(url):
    """Ask the Wayback availability API for the closest snapshot of `url`.

    Returns a dict: {available, snapshot_url, timestamp}. When no snapshot
    exists, available is False and the other two are None. Raises
    WaybackError on network trouble or an unreadable API reply.
    """
    api = AVAILABILITY_API + "?url=" + urllib.parse.quote(url, safe="")
    raw = _get(api)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise WaybackError("Wayback availability API returned unreadable JSON") from exc
    closest = (data.get("archived_snapshots") or {}).get("closest") or {}
    if closest.get("available") and closest.get("status") == "200" and closest.get("url"):
        return {
            "available": True,
            "snapshot_url": closest["url"],
            "timestamp": closest.get("timestamp"),
        }
    return {"available": False, "snapshot_url": None, "timestamp": None}


def raw_snapshot_url(snapshot_url):
    """Rewrite a snapshot URL to its `id_` form: the raw archived HTML,
    exactly as captured, without Wayback's injected toolbar/rewrites."""
    out = re.sub(r"(/web/\d+)", r"\1id_", snapshot_url, count=1)
    if out.startswith("http://"):
        out = "https://" + out[len("http://"):]
    return out


# Tags whose contents are never article text.
_SKIP_TAGS = {"script", "style", "noscript", "nav", "header", "footer",
              "svg", "form", "button", "iframe", "object"}
# Tags that end a block of text (a line break in the output).
_BLOCK_TAGS = {"p", "div", "section", "article", "main", "li", "ul", "ol",
               "tr", "table", "blockquote", "pre",
               "h1", "h2", "h3", "h4", "h5", "h6", "br", "hr"}


class _TextExtractor(HTMLParser):
    """Collect readable text: skip chrome/scripts, break lines at blocks."""

    def __init__(self):
        super().__init__(convert_charrefs=True)  # entities arrive unescaped
        self._skip_depth = 0
        self._parts = []

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data):
        if not self._skip_depth:
            self._parts.append(data)


def extract_text(html_text):
    """Extract the main readable text from an HTML document string."""
    parser = _TextExtractor()
    parser.feed(html_text)
    text = "".join(parser._parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def fetch_text(url):
    """Return the readable text of the closest Wayback snapshot of `url`.

    Raises WaybackError if the page is not archived or the snapshot
    cannot be fetched. Never returns live-page text.
    """
    snap = find_snapshot(url)
    if not snap["available"]:
        raise WaybackError("not archived: no Wayback snapshot exists for %s" % url)
    html_text = _get(raw_snapshot_url(snap["snapshot_url"]))
    return extract_text(html_text)


def format_timestamp(timestamp):
    """'20240727123456' -> '2024-07-27 12:34:56 UTC'. Best effort."""
    if not timestamp:
        return "unknown"
    try:
        dt = datetime.datetime.strptime(timestamp[:14], "%Y%m%d%H%M%S")
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        return timestamp


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="wayback.py",
        description="Fetch a page's Wayback Machine snapshot as readable text.")
    ap.add_argument("url", help="the original page URL")
    ap.add_argument("--info", action="store_true",
                    help="print only snapshot metadata, not the text")
    args = ap.parse_args(argv)

    try:
        snap = find_snapshot(args.url)
    except WaybackError as exc:
        print("wayback: %s" % exc, file=sys.stderr)
        return 4

    if not snap["available"]:
        print("not archived: no Wayback snapshot exists for %s" % args.url,
              file=sys.stderr)
        return 3

    print("snapshot: %s" % snap["snapshot_url"])
    print("captured: %s (%s)" % (format_timestamp(snap["timestamp"]),
                                 snap["timestamp"]))
    if args.info:
        return 0

    try:
        html_text = _get(raw_snapshot_url(snap["snapshot_url"]))
    except WaybackError as exc:
        print("wayback: %s" % exc, file=sys.stderr)
        return 4
    print("---")
    print(extract_text(html_text))
    return 0


if __name__ == "__main__":
    sys.exit(main())
