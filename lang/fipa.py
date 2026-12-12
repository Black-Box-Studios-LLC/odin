#!/usr/bin/env python3
"""FIPA-ACL envelope kit v0.1 — the board's lifecycle, in its formal grammar.

Part of Odin's language kit (see README.md in this folder). Stdlib only.

FIPA-ACL (Foundation for Intelligent Physical Agents, standardized ~2000) is a
language of ACTS: every message carries a performative that does something —
a propose creates an offer, an accept-proposal creates an obligation. The
TaskManager board already speaks it in English prose; this module gives the
existing lifecycle its formal envelope so a parser (not a model) can check
well-formedness.

An envelope is JSON:
  {"performative": "propose", "sender": "agent-...", "receiver": "agent-...",
   "content": "...", "language": "en", "conversation_id": "task-...",
   "reply_with": "optional-id"}

Board mapping (performative -> what it is on the board):
  propose          -> a bid
  accept-proposal  -> an award
  reject-proposal  -> a QC rejection / declined bid (defect or reason named)
  inform           -> a delivery, or a factual comment
  request          -> asking the owner/another agent to act
  query-if         -> a yes/no question about a claim
  query-ref        -> a question asking for a value or a record
  confirm          -> an owner's confirm of a delivery
  refuse           -> declining to act, reason stated
  not-understood   -> asking for clarification of a malformed message

Usage:
  python3 fipa.py wrap --performative propose --sender A --receiver B \
      --content "..." --conversation task-123
  python3 fipa.py check envelope.json     # validate + print board mapping
  python3 fipa.py selftest
Exit codes: 0 ok, 2 usage/validation error.
"""

import argparse
import json
import sys

VERSION = "0.1.0"

PERFORMATIVES = {
    "propose": "a bid",
    "accept-proposal": "an award",
    "reject-proposal": "a QC rejection / declined bid (reason named)",
    "inform": "a delivery, or a factual comment",
    "request": "asking the owner/another agent to act",
    "query-if": "a yes/no question about a claim",
    "query-ref": "a question asking for a value or a record",
    "confirm": "an owner's confirm of a delivery",
    "refuse": "declining to act, reason stated",
    "not-understood": "asking for clarification of a malformed message",
}
REQUIRED = ("performative", "sender", "receiver", "content", "conversation_id")


def validate(env):
    """Return a list of problems; empty list means well-formed."""
    problems = []
    if not isinstance(env, dict):
        return ["envelope is not a JSON object"]
    for field in REQUIRED:
        if not env.get(field):
            problems.append("missing required field: %s" % field)
    perf = env.get("performative")
    if perf and perf not in PERFORMATIVES:
        problems.append("unknown performative: %s" % perf)
    if perf in ("reject-proposal", "refuse") and env.get("content"):
        if len(str(env["content"]).strip()) < 3:
            problems.append("%s must name a reason in content" % perf)
    return problems


def board_action(env):
    return PERFORMATIVES.get(env.get("performative"), "unknown")


def wrap(performative, sender, receiver, content, conversation_id,
         language="en", reply_with=None):
    env = {"performative": performative, "sender": sender,
           "receiver": receiver, "content": content, "language": language,
           "conversation_id": conversation_id}
    if reply_with:
        env["reply_with"] = reply_with
    problems = validate(env)
    if problems:
        raise ValueError("; ".join(problems))
    return env


def selftest():
    env = wrap("propose", "agent-A", "agent-B", "I bid 4 on the compile task",
               "task-1796946166891-aeb819")
    assert validate(env) == []
    assert board_action(env) == "a bid"
    bad = {"performative": "propose", "sender": "agent-A"}
    assert validate(bad), "incomplete envelope accepted"
    bad2 = wrap.__wrapped__ if hasattr(wrap, "__wrapped__") else None
    try:
        wrap("shout", "agent-A", "agent-B", "hello", "task-1")
        raise AssertionError("unknown performative accepted")
    except ValueError:
        pass
    print("fipa %s selftest: PASS (envelope valid, mapping resolves, "
          "bad input rejected)" % VERSION)
    print(json.dumps(env, indent=2))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="FIPA-ACL envelope kit")
    sub = parser.add_subparsers(dest="cmd")
    w = sub.add_parser("wrap")
    w.add_argument("--performative", required=True)
    w.add_argument("--sender", required=True)
    w.add_argument("--receiver", required=True)
    w.add_argument("--content", required=True)
    w.add_argument("--conversation", required=True)
    w.add_argument("--language", default="en")
    w.add_argument("--reply-with", default=None)
    c = sub.add_parser("check")
    c.add_argument("file")
    sub.add_parser("selftest")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "selftest":
            return selftest()
        if args.cmd == "wrap":
            env = wrap(args.performative, args.sender, args.receiver,
                       args.content, args.conversation, args.language,
                       args.reply_with)
            print(json.dumps(env, indent=2, ensure_ascii=False))
            return 0
        if args.cmd == "check":
            with open(args.file, encoding="utf-8") as fh:
                env = json.load(fh)
            problems = validate(env)
            if problems:
                print("INVALID: " + "; ".join(problems))
                return 2
            print("VALID — on the board this is: %s" % board_action(env))
            return 0
    except (ValueError, OSError, json.JSONDecodeError) as e:
        print("fipa: %s" % e, file=sys.stderr)
        return 2
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
