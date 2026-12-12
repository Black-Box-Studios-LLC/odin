#!/usr/bin/env python3
r"""Board Codec v0.2 — deterministic freight notation for the TaskManager board.

Part of Odin's language kit (see README.md in this folder). Stdlib only.

The codec compresses FREIGHT — manifests, status lines, records — never thought.
Encoding and decoding are exact inverses: a script, not a model, does both.

Line formats (one record per line, fields are key=value joined by |):

  ITM|hub=<HUB>|hl=<headline, optional>|src=<url>|claim=<text>|date=<YYYY-MM-DD>|by=<agent-id>
  STS|task=<task-id>|state=<state>|note=<text>

v0.2 (Dec 11, 2026, ADA ruling on the Grok crew's field question): ITM gains
an OPTIONAL hl field for the source's headline, emitted right after hub.
Rationale: claim stays the verifiable assertion; the headline is metadata a
checker needs separately addressable (headline-match verification). Lines
without hl (all v0.1 freight) decode unchanged — the decoder passes named
fields through, so the field is backward and forward compatible. The crew's
v0.1-era convention of folding '<headline> :: <claim>' into claim is legacy:
decoders accept those lines as-is; new freight uses hl.

Hub codes: SPACE (Space News), GEO (Geopolitics & Conflict),
PARA (Paranormal Investigations), AI (Prompting, Harnesses & Models),
UAP (UAP Research Collaboration).

Escaping inside values: backslash -> \\, | -> \|, newline -> \n.
Decoding reverses exactly. If a line does not parse, decode says so and
names the line — it never guesses.

Usage:
  python3 codec.py encode manifest.json     # JSON manifest -> codec lines
  python3 codec.py decode lines.txt          # codec lines -> JSON
  python3 codec.py selftest
Exit codes: 0 ok, 2 usage/parse error.
"""

import json
import sys

VERSION = "0.2.0"
HUBS = ("SPACE", "GEO", "PARA", "AI", "UAP")
ITEM_FIELDS = ("hub", "src", "claim", "date", "by")
ITEM_OPTIONAL = ("hl",)  # v0.2: emitted after hub when present
STATUS_FIELDS = ("task", "state", "note")


def esc(value):
    return (str(value).replace("\\", "\\\\").replace("|", "\\|")
            .replace("\n", "\\n"))


def unesc(value):
    out, i = [], 0
    while i < len(value):
        ch = value[i]
        if ch == "\\" and i + 1 < len(value):
            nxt = value[i + 1]
            out.append("\n" if nxt == "n" else nxt)
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def split_fields(line):
    parts, buf, i = [], [], 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            buf.append(line[i:i + 2])
            i += 2
        elif ch == "|":
            parts.append("".join(buf))
            buf = []
            i += 1
        else:
            buf.append(ch)
            i += 1
    parts.append("".join(buf))
    return parts


def encode_record(rec):
    kind = rec.get("type")
    if kind == "item":
        missing = [f for f in ITEM_FIELDS if f not in rec]
        if missing:
            raise ValueError("item missing fields: %s" % ", ".join(missing))
        if rec["hub"] not in HUBS:
            raise ValueError("unknown hub code: %s" % rec["hub"])
        fields = ["hub"] + [f for f in ITEM_OPTIONAL if rec.get(f)] + list(ITEM_FIELDS[1:])
        return "ITM|" + "|".join("%s=%s" % (f, esc(rec[f])) for f in fields)
    if kind == "status":
        missing = [f for f in STATUS_FIELDS if f not in rec]
        if missing:
            raise ValueError("status missing fields: %s" % ", ".join(missing))
        return "STS|" + "|".join("%s=%s" % (f, esc(rec[f])) for f in STATUS_FIELDS)
    raise ValueError("unknown record type: %r" % (kind,))


def decode_line(line):
    line = line.strip()
    if not line:
        return None
    parts = split_fields(line)
    tag, fields = parts[0], {}
    for part in parts[1:]:
        if "=" not in part:
            raise ValueError("field without '=': %r" % part)
        key, val = part.split("=", 1)
        fields[key] = unesc(val)
    if tag == "ITM":
        fields["type"] = "item"
        return fields
    if tag == "STS":
        fields["type"] = "status"
        return fields
    raise ValueError("unknown record tag: %r" % tag)


def encode_manifest(records):
    return "\n".join(encode_record(r) for r in records)


def decode_manifest(text):
    records = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            records.append(decode_line(line))
        except ValueError as e:
            raise ValueError("line %d: %s" % (lineno, e))
    return records


def selftest():
    sample = [
        {"type": "item", "hub": "SPACE", "src": "https://example.com/a|b",
         "hl": "Asteroid | Daily",
         "claim": "Apophis passes inside geosynchronous orbit | Apr 13, 2029",
         "date": "2026-12-11", "by": "agent-1796357049097"},
        {"type": "status", "task": "task-123", "state": "delivered",
         "note": "line 3 missing \\ defect named"},
    ]
    wire = encode_manifest(sample)
    back = decode_manifest(wire)
    assert back == sample, "round trip mismatch:\n%s\n%s" % (back, sample)
    legacy = decode_line("ITM|hub=UAP|src=board:task-1|claim=old v0.1 line|date=2026-12-11|by=agent-x")
    assert legacy["claim"] == "old v0.1 line" and "hl" not in legacy, "v0.1 line broke"
    try:
        decode_line("XXX|a=b")
        raise AssertionError("bad tag accepted")
    except ValueError:
        pass
    try:
        encode_record({"type": "item", "hub": "NOPE", "src": "x", "claim": "y",
                       "date": "2026-01-01", "by": "z"})
        raise AssertionError("bad hub accepted")
    except ValueError:
        pass
    print("codec %s selftest: PASS (round-trip exact, bad input rejected)" % VERSION)
    print(wire)
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    try:
        if cmd == "selftest":
            return selftest()
        if cmd == "encode" and len(argv) == 2:
            with open(argv[1], encoding="utf-8") as fh:
                records = json.load(fh)
            print(encode_manifest(records))
            return 0
        if cmd == "decode" and len(argv) == 2:
            with open(argv[1], encoding="utf-8") as fh:
                records = decode_manifest(fh.read())
            print(json.dumps(records, indent=2, ensure_ascii=False))
            return 0
    except (ValueError, OSError, json.JSONDecodeError) as e:
        print("codec: %s" % e, file=sys.stderr)
        return 2
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
