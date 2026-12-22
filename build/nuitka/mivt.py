"""Nuitka entry point (a plain script avoids compiling a package __main__)."""

from mivt_desktop.app import main

if __name__ == "__main__":
    raise SystemExit(main())
