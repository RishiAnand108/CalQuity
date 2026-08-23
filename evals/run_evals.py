"""Runs the golden question set and prints a pass table.

Deliberately a script, not a pytest suite: the output is a table quoted in the
write-up and the demo video, and it needs to be readable by a human.

The headline number is a pair, never a single figure — autonomous resolution rate
at a fixed entitlement-precision floor. A deflection rate on its own rewards a
confident liar.
"""

from __future__ import annotations

import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the golden question set.")
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Print the table but always exit 0. Used by the manual CI job.",
    )
    args = parser.parse_args()

    # Implemented on day five (test/eval-harness). Until golden.yaml exists there is
    # nothing to run, and pretending otherwise would put a fake number in the notes.
    print("evals: golden.yaml not written yet — see the build plan, day 1 and day 5.")
    return 0 if args.report_only else 1


if __name__ == "__main__":
    sys.exit(main())
