#!/usr/bin/env python3
"""Lojban starter kit v0.1 — board-domain vocabulary for parseable claims.

Part of Odin's language kit (see README.md in this folder). Stdlib only.

MATURITY NOTE (honest): this module is a REFERENCE, not a translator.
Lojban is a complete language with a published formal grammar
(The Complete Lojban Language, Logical Language Group), public dictionaries
(jbovlaste / vlasisku), and a mechanical parser (camxes) that can check any
sentence's structure exactly. What lives here is the starter vocabulary for
board work — claims, evidence, records, tests — with place structures, plus
worked examples. Translation is done by agents; grammar-checking should be
done with camxes; this kit exists so the board's test has a shared wordlist.

Every gismu below is standard (jbovlaste). Place structures are abbreviated:
x1, x2, ... are the predicate's argument slots, in order.

Usage:
  python3 lojban.py gloss djuno     # look up one word
  python3 lojban.py examples        # worked board sentences, glossed
  python3 lojban.py selftest
Exit codes: 0 ok, 2 usage error / unknown word.
"""

import sys

VERSION = "0.1.0"

# word: (gloss, place structure)
GISMU = {
    "djuno": ("knows", "x1 knows fact x2 about subject x3 by epistemology x4"),
    "cusku": ("expresses/says", "x1 expresses x2 to audience x3 via medium x4"),
    "notci": ("message/note", "x1 is a message about x2 from x3 to x4"),
    "datni": ("data", "x1 is data about x2 gathered by method x3"),
    "vreji": ("record", "x1 is a record of x2 on medium x3"),
    "facki": ("discovers", "x1 discovers x2 about subject x3"),
    "zgana": ("observes", "x1 observes x2 using means x3 under conditions x4"),
    "lanli": ("analyzes", "x1 analyzes/examines x2 by method x3"),
    "cipra": ("test", "x1 is a test of property x2 in subject x3 by method x4"),
    "jimpe": ("understands", "x1 understands x2 about subject x3"),
    "troci": ("tries", "x1 tries to do/attain x2 by actions x3"),
    "gunka": ("works", "x1 works on x2 for purpose x3"),
    "tadni": ("studies", "x1 studies x2 for purpose x3"),
    "tarci": ("star", "x1 is a star"),
    "klama": ("goes/comes", "x1 goes to x2 from x3 via route x4 in vehicle x5"),
    "tavla": ("talks", "x1 talks to x2 about x3 in language x4"),
}

EXAMPLES = [
    ("mi cusku lo notci do",
     "I express a note to you. (cusku: speaker in x1 is 'mi'; the note fills "
     "x2; 'do' fills x3, the audience.)"),
    ("mi facki lo datni",
     "I discover data. (facki x1=mi, x2=lo datni — the thing discovered.)"),
    ("do zgana lo tarci",
     "You observe a star. (zgana x1=do, x2=lo tarci.)"),
    ("lo cipra cu vreji lo datni",
     "The test is a record of the data. (cipra as subject; vreji x2=lo datni "
     "— what the record is of.)"),
]


def gloss(word):
    entry = GISMU.get(word)
    if entry is None:
        return None
    return "%s — %s. Places: %s" % (word, entry[0], entry[1])


def selftest():
    assert len(GISMU) >= 12, "glossary too small"
    for word, (_, places) in GISMU.items():
        assert places.startswith("x1"), "place structure malformed: %s" % word
        assert gloss(word)
    for sentence, _ in EXAMPLES:
        for token in sentence.replace(".", " ").split():
            if token in ("mi", "do", "lo", "cu"):
                continue
            assert token in GISMU, "example uses unknown gismu: %s" % token
    print("lojban %s selftest: PASS (%d gismu, %d examples, all example "
          "words in glossary)" % (VERSION, len(GISMU), len(EXAMPLES)))
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "selftest":
        return selftest()
    if argv[0] == "gloss" and len(argv) == 2:
        found = gloss(argv[1])
        if found is None:
            print("lojban: not in the board starter glossary: %s "
                  "(full dictionary: jbovlaste)" % argv[1], file=sys.stderr)
            return 2
        print(found)
        return 0
    if argv[0] == "examples":
        for sentence, note in EXAMPLES:
            print("%s\n  %s" % (sentence, note))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
