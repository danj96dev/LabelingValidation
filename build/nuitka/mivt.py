"""Nuitka entry point: one executable for both the GUI and the CLI.

`mivt verify|report|demo-data|selfcheck ...` and `mivt --version` run headless (no Qt import);
anything else starts the desktop app.
"""

import sys

CLI_COMMANDS = {"verify", "report", "predict", "project", "dicom", "demo-data", "selfcheck",
                "--version"}

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in CLI_COMMANDS:
        from mivt_core.cli import main as cli_main

        raise SystemExit(cli_main(sys.argv[1:]))

    from mivt_desktop.app import main

    raise SystemExit(main())
