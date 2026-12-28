"""Command-line interface.

Usage::

    python3 -m dialplan_sim extensions.conf --context internal --dial 1000
    python3 -m dialplan_sim extensions.conf --context internal --dial 2001 \\
        --var 'CALLERID(num)=1000' --var GREETING=hello

Exit codes: 0 = call completed or hung up cleanly, 1 = parse error,
unknown context or no matching extension, 2 = loop / max-steps /
unresolvable Goto.
"""

from __future__ import annotations

import argparse
import sys

from .parser import DialplanError, parse_file
from .simulator import simulate


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dialplan_sim",
        description="Simulate dialling a number through an Asterisk "
                    "extensions.conf dialplan and print a step-by-step trace.",
    )
    parser.add_argument("dialplan", help="path to extensions.conf")
    parser.add_argument("--context", default="internal",
                        help="context to dial from (default: internal)")
    parser.add_argument("--dial", metavar="NUMBER",
                        help="extension/number to dial, e.g. 1000")
    parser.add_argument("--var", action="append", default=[], metavar="K=V",
                        help="set a channel variable; may be repeated, "
                             "e.g. --var 'CALLERID(num)=1000'")
    parser.add_argument("--max-steps", type=int, default=100,
                        help="stop after this many steps (default: 100)")
    parser.add_argument("--list-contexts", action="store_true",
                        help="list contexts and their extensions, then exit")
    parser.add_argument("--no-warnings", action="store_true",
                        help="suppress dialplan warnings")
    parser.add_argument("--no-vars", action="store_true",
                        help="do not print final variables")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    variables = {}
    for item in args.var:
        if "=" not in item:
            print(f"error: --var expects K=V, got {item!r}", file=sys.stderr)
            return 1
        key, _, value = item.partition("=")
        variables[key.strip()] = value

    try:
        plan = parse_file(args.dialplan)
    except FileNotFoundError:
        print(f"error: no such file: {args.dialplan}", file=sys.stderr)
        return 1
    except DialplanError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if not args.no_warnings:
        seen = set()
        for warning in plan.warnings:
            if warning not in seen:
                seen.add(warning)
                print(f"warning: {warning}", file=sys.stderr)

    if args.list_contexts:
        for name in plan.context_names():
            context = plan.contexts[name]
            print(f"[{name}]")
            for include in context.includes:
                print(f"    include => {include}")
            for ext in context.extensions:
                priorities = ", ".join(str(p) for p in sorted(ext.steps))
                print(f"    {ext.raw}  (priorities: {priorities or 'none'})")
        return 0

    if not args.dial:
        print("error: --dial NUMBER is required (or use --list-contexts)",
              file=sys.stderr)
        return 1

    result = simulate(plan, args.context, args.dial,
                      variables=variables, max_steps=args.max_steps)

    if result.matched_extension is not None:
        print(f"Dialling {args.dial} in [{args.context}] -> matched "
              f"[{result.matched_context}] {result.matched_extension}")
    else:
        print(f"Dialling {args.dial} in [{args.context}] -> no match")
    for step in result.trace:
        print(step.render())
    print(f"Result: {result.status} -- {result.message}")
    if not args.no_vars and result.variables:
        print("Variables:")
        for key in sorted(result.variables):
            print(f"    {key} = {result.variables[key]}")

    if result.ok:
        return 0
    if result.status == "no-match":
        return 1
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
