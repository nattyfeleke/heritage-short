"""Stage: narration. Not implemented yet."""

from __future__ import annotations

import sys

from common import load_env, load_storyboard

STAGE = "narration"


def main() -> int:
    load_env()
    load_storyboard()
    sys.exit(f"{STAGE} stage is not implemented yet.")


if __name__ == "__main__":
    sys.exit(main())
