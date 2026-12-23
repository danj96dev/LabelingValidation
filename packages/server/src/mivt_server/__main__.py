"""`mivt-server`: run the API with uvicorn.

The token comes from MIVT_SERVER_TOKEN or --token-file, never from the command line (it would
show in process lists). The server binds to 127.0.0.1 by default; put TLS in front of it with a
reverse proxy before exposing it to a network.
"""

from __future__ import annotations

import argparse
import multiprocessing as mp
import os
import socket
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    mp.freeze_support()
    p = argparse.ArgumentParser(prog="mivt-server", description=__doc__.splitlines()[0])
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--data-dir", type=Path, default=Path("mivt-server-data"))
    p.add_argument("--token-file", type=Path, help="file holding the bearer token")
    p.add_argument("--server-id", default=socket.gethostname(),
                   help="name recorded in result provenance (default: host name)")
    p.add_argument("--max-blob-mb", type=int, default=4096)
    a = p.parse_args(argv)

    token = (a.token_file.read_text(encoding="utf-8").strip() if a.token_file
             else os.environ.get("MIVT_SERVER_TOKEN", ""))
    if len(token) < 16:
        p.error("set a bearer token of at least 16 characters in MIVT_SERVER_TOKEN "
                "or --token-file")

    import uvicorn

    from mivt_server.app import create_app

    app = create_app(a.data_dir, token, a.server_id, a.max_blob_mb << 20)
    print(f"mivt-server {a.server_id} on http://{a.host}:{a.port}  data: {a.data_dir}")
    uvicorn.run(app, host=a.host, port=a.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
