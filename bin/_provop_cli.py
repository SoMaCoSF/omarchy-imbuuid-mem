"""Shared CLI shape for the provops verbs (SOM-DOC-11037).

A provop invocation is: VERB [field=value ...] [--since TS]
[--until TS] [--limit N], where each field=value is a selector
over provenance fields only (kind, surface, source, thread, id,
supersedes). One JSON result on stdout; operational failures
print {"error": "..."} and exit 1; usage errors exit 2.
"""

import argparse
import json
import sys

import memlib


def parse(argv, prog, extra=None):
    parser = argparse.ArgumentParser(prog=prog)
    parser.add_argument("selectors", nargs="*",
                        help="field=value provenance selectors")
    parser.add_argument("--since", default=None)
    parser.add_argument("--until", default=None)
    parser.add_argument("--limit", type=int, default=None)
    if extra:
        extra(parser)
    args = parser.parse_args(argv[1:])
    selectors = {}
    for item in args.selectors:
        if "=" not in item:
            parser.error("selector %r is not field=value (provenance "
                         "fields: %s)"
                         % (item, ", ".join(memlib.PROVOP_FIELDS)))
        field, value = item.split("=", 1)
        if field not in memlib.PROVOP_FIELDS:
            parser.error("selector field %r is not a provenance "
                         "field (%s)"
                         % (field, ", ".join(memlib.PROVOP_FIELDS)))
        selectors[field] = value
    return args, selectors


def run(op, argv, default_limit, extra=None, adjust=None):
    args, selectors = parse(argv, "mem-" + op, extra=extra)
    if adjust:
        selectors = adjust(args, selectors)
    limit = args.limit if args.limit is not None else default_limit
    conn = memlib.open_db()
    try:
        result = memlib.PROVOPS[op](
            conn, selectors=selectors, since_text=args.since,
            until_text=args.until, limit=limit)
    except memlib.MemError as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


def main_for(op, default_limit, extra=None, adjust=None):
    return run(op, sys.argv, default_limit, extra=extra,
               adjust=adjust)
