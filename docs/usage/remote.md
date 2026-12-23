# Remote processing

A **mivt server** runs the same verification code as the desktop, on another machine. Use it when a team shares
one processing machine, or later for heavier operations. Local processing stays fully functional and is the
default.

!!! warning "Data leaves this computer only when you agree"
    Nothing is sent to a server without a **transfer authorization** that names that server and covers every
    input file. The desktop asks with a dialog that lists the files and the destination. The CLI needs
    `--allow-upload`. The check is in `RemoteProvider` itself, so no code path can skip it. Only file names are
    sent, never folder paths. If the server cannot be reached, the job fails. It never runs locally instead,
    and a local job never moves to a server.

## Run a server

```sh
export MIVT_SERVER_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
uv run mivt-server --data-dir /srv/mivt --server-id lab-gpu-1
```

| Option | Default | |
|---|---|---|
| `--host`, `--port` | `127.0.0.1`, `8765` | Binds to localhost only. See [TLS](#tls) before exposing it. |
| `--data-dir` | `mivt-server-data` | `blobs/` (uploaded files, by SHA-256) and `jobs/` (per-job input links) |
| `--token-file` | | Read the token from a file instead of `MIVT_SERVER_TOKEN`. At least 16 characters. |
| `--server-id` | host name | Recorded in result provenance as `remote:<server-id>` |
| `--max-blob-mb` | 4096 | Largest accepted upload |

Jobs run one at a time in a worker process, exactly like `LocalProvider`. Job records are in memory, so a restart
forgets jobs but keeps uploaded files. Uploaded files are never deleted automatically. Clean `blobs/` and
`jobs/` according to your data retention rules.

### TLS

The server speaks plain HTTP. Run it on `127.0.0.1` behind a reverse proxy that terminates TLS, for example Caddy:

```
mivt.example.org {
    reverse_proxy 127.0.0.1:8765 {
        flush_interval -1   # do not buffer the event stream
    }
}
```

Send the bearer token only over HTTPS. Over plain HTTP it can be read on the network.

## Use it from the desktop

Click the **Local** pill in the top bar (or *Verify → Processing location…*), choose *A mivt server*, and enter the
URL and token. *OK* checks the connection first. The pill turns amber and reads **Remote · host** while a server is
selected.

On *Verify* or *Verify all*, the app lists the files it would send and the server, and **Cancel** is the default
button. *Don't ask again for this server until I quit* covers every file for that server for the rest of the
session. Switching location is possible only when no job runs. Results show `remote:<server-id>` as their
provider, and the report works as usual: input paths in the result point back to your local files.

The token is stored in the app settings for your user account, in plain text. Ask for a personal token so that it
can be revoked.

## Use it from the CLI

```sh
export MIVT_TOKEN=...   # the server's token
mivt verify pred.nii.gz --reference ref.nii.gz --remote https://mivt.example.org --allow-upload
```

Without `--allow-upload` the command lists what it would send and exits with code 2.

## API

All endpoints except `health` need `Authorization: Bearer <token>`. Errors are JSON `{"detail": ...}`.

| Method and path | Does |
|---|---|
| `GET /v1/health` | `server_id`, `version`, `api`. No token needed. |
| `GET /v1/capabilities` | the [operations](../reference/jobs.md#operations) this server runs |
| `HEAD /v1/blobs/{sha256}` | 200 if the server has the file, else 404 |
| `PUT /v1/blobs/{sha256}` | upload raw bytes. The server hashes them and answers 400 on mismatch, 201 stored, 200 already present. |
| `POST /v1/jobs` | submit. Needs an `Idempotency-Key` header. The body is a [job request](../reference/jobs.md#request) whose inputs are `{"path": "<file name>", "sha256": ...}`. 201 new, 200 same key and same body, 409 same key with a different body or inputs not uploaded, 422 unknown operation, input or file type. |
| `GET /v1/jobs/{id}` | status |
| `GET /v1/jobs/{id}/events?since=N` | events after `N`, as JSON, without waiting |
| `GET /v1/jobs/{id}/events/stream?since=N` | the same as server-sent events. The stream ends after the terminal event. |
| `POST /v1/jobs/{id}/cancel` | cancel |
| `GET /v1/jobs/{id}/result` | state, payload and error. 409 until the job is terminal. |
| `GET /v1/jobs/{id}/logs` | plain-text log |

The server uses only the extension of a submitted file name (`.nii.gz`, `.nii`, `.nrrd`, `.mha`, `.toml`). It
links each input into a per-job folder under its role name, so client paths are never used as server paths.

## What is verified

The test suite runs a real server on localhost (`tests/test_remote.py`). It checks that remote and local results
are identical apart from provider, environment and timestamps, and covers consent, the token, hash checks,
idempotency, cancel and an unreachable server. These are requirements `REM-1` to `REM-7` in the
[trace matrix](../reference/trace.md).
