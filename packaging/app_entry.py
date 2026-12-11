"""Entry point for the standalone build (build_standalone.bat).

It lives in its own folder because the repository root has kirapatch_ds.py (the
command-line tool), which would shadow the kirapatch_ds package for PyInstaller.
"""
from kirapatch_ds.app import main

if __name__ == "__main__":
    raise SystemExit(main())
