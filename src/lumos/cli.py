"""The `lumos` command."""

import argparse
import sys
from collections import Counter
from contextlib import closing

import lumos
from lumos import LumosError, __version__, store

MARKS = {"step": "✓", "tool": "→", "result": " ", "thought": "…"}


def investigate(options):
    from lumos import agent

    if options.limit <= 0:
        raise LumosError("--limit must be more than 0.")
    for kind, said in agent.run(options.ticker, env_file=options.env, limit=options.limit):
        if kind == "done":
            show(said)
        elif kind != "thought" or options.thoughts:
            print(f"  {MARKS[kind]} {said}", flush=True)


def show(number):
    with closing(store.open_db()) as db:
        report = store.report(db, number)
    print(f"\n{report['company']}, year to {report['period']}\n")
    for point in report["points"]:
        print(f"- {point['text']} [{', '.join(point['based_on']) or 'reported numbers'}]")
    results = Counter(f["verdict"] for f in report["findings"] if f["kind"] == "claim")
    said = ", ".join(f"{count} {name}" for name, count in results.most_common())
    print(f"\nClaims checked: {said or 'none'}. Cost: ${report['cost']:.2f}.")
    print("The evidence is saved in lumos.db. See it with: lumos app")


def app(options):
    from lumos.launch import run

    run()


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="lumos", description=lumos.__doc__)
    parser.add_argument("--version", action="version", version=f"lumos {__version__}")
    commands = parser.add_subparsers(title="commands", required=True)

    one = commands.add_parser("investigate", help="check a company's newest 10-K")
    one.add_argument("ticker", help="for example KO")
    one.add_argument("--limit", type=float, default=1.0, help="stop at this many dollars (1.00)")
    one.add_argument("--env", default=".env", help="the file with your keys (.env)")
    one.add_argument("--thoughts", action="store_true", help="also print what the agent thinks")
    one.set_defaults(run=investigate)

    one = commands.add_parser("app", help="investigate and read the results in your browser")
    one.set_defaults(run=app)

    options = parser.parse_args(arguments)
    try:
        options.run(options)
    except LumosError as error:
        print(f"\n{error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. What was found so far is saved.", file=sys.stderr)
        return 130
    return 0
