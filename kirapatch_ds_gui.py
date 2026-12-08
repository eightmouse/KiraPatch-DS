#!/usr/bin/env python3
"""Open the KiraPatch DS patcher window.

    python kirapatch_ds_gui.py [rom.nds]

Needs pywebview (pip install -r requirements-gui.txt).
"""
from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    src_dir = Path(__file__).resolve().parent / "src"
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))
    from kirapatch_ds.app import main as app_main

    return app_main()


if __name__ == "__main__":
    raise SystemExit(main())
