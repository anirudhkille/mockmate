"""MockMate entry point.

    python app.py             desktop UI (PySide6)
    python app.py --terminal  terminal version (Milestone 1)

After setup the app is fully offline: no cloud APIs, no telemetry.
"""
from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if "--terminal" in argv:
        from terminal_app import main as terminal_main

        return terminal_main()
    from ui.main_window import run

    return run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
