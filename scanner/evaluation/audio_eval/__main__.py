"""Entry point for `python -m scanner.evaluation.audio_eval`."""

import sys

from scanner.commands.audio_eval_cli import main

if __name__ == "__main__":
    sys.exit(main())
