"""Validate storyboard.json against schema/storyboard.schema.json."""

from __future__ import annotations

import sys

from common import load_storyboard


def main() -> int:
    board = load_storyboard()  # exits non-zero with every error listed
    total = sum(s["duration_s"] for s in board["shots"]) + board["end_card"]["duration_s"]
    print(f"storyboard.json OK: {len(board['shots'])} shots, {total:.1f}s incl. end card")
    return 0


if __name__ == "__main__":
    sys.exit(main())
