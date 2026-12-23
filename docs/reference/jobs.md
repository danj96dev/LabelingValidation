# Jobs and providers

Every computation runs as a **job**: an operation id, input files and a JSON config. A **provider** runs jobs and
reports what happens. The CLI and the desktop app go through `LocalProvider` by default, or through
`RemoteProvider` to a [mivt server](../usage/remote.md), which runs the same requests with the same code.

## Request

```python
from mivt_core.jobs import JobRequest, DataRef

JobRequest(
    operation="verification.verify_case", operation_version="1",
    inputs={"prediction": DataRef(path="case/prediction.nii.gz"),
            "reference": DataRef(path="case/reference.nii.gz", sha256="3a06…")},
    config={},
)
```

- An input is a file path. When `sha256` is set, the runner checks the file before the job starts. A mismatch fails
  the job.
- `submit` validates the request (known operation, matching version, required inputs present, no unknown inputs).
  If validation fails, it raises at once and no job is created.
- `config_hash()` is the SHA-256 of the canonical config JSON, for provenance.

## Operations

| Id | Version | Inputs | Result payload |
|---|---|---|---|
| `verification.verify_case` | 1 | `prediction`; optional `image`, `reference`, `profile` | a [result](../usage/verify.md#result-file) (schema 1) |
| `diagnostics.sleep` | 1 | none; config `seconds` | `{"slept_s": …}`, for testing progress and cancel |

`provider.capabilities()` lists them as `OperationDescriptor`s: id, version, title, input specs, config JSON Schema,
and the implementing function, so differences between local and remote stay visible.

## Lifecycle

```mermaid
stateDiagram-v2
  [*] --> queued: submit
  queued --> running
  queued --> cancelled: cancel
  running --> succeeded
  running --> failed
  running --> cancelled: cancel
```

Terminal states are final. Nothing is retried automatically: a retry is a new submit by the user. A provider never
falls back to another provider.

## Provider API

The API is synchronous and thread-safe. All core code is free of Qt.

| Call | Does |
|---|---|
| `submit(req, idempotency_key=None, transfer=None) -> job_id` | queues the job; the same key returns the same job. `transfer` is required by `RemoteProvider` (see below) and ignored locally. |
| `status(job_id)` | state, timestamps, error |
| `poll(job_id, since=0)` | events newer than `since`, without blocking (the desktop polls this on a timer) |
| `events(job_id, since=0)` | iterator that blocks and ends after the terminal event |
| `result(job_id, timeout=None)` | waits for a terminal state; returns state, payload and error |
| `cancel(job_id)` | queued: dropped. Running: the worker process is terminated |
| `logs(job_id)` | log and warning lines, plus the traceback of a failed job |

Events carry `seq`, `kind` (`state`, `progress`, `log` or `warning`), `state`, `fraction`, `message` and a timestamp.

## LocalProvider

- Jobs run **one at a time** in a persistent worker process started with `spawn`, so imports are paid once.
- Cancelling the running job terminates that process. The next job starts a fresh one.
- If the worker dies, its job fails with the exit code and the provider keeps working.
- `LocalProvider(inline=True)` runs jobs on a thread in the calling process instead, for debugging and tests. Cancel is
  then cooperative: the job stops at its next progress report.

```python
from mivt_core.jobs import verify_request
from mivt_core.providers import LocalProvider

with LocalProvider() as provider:
    job = provider.submit(verify_request("pred.nii.gz", reference="ref.nii.gz"))
    for event in provider.events(job):
        print(event.kind, event.state or "", event.message)
    result = provider.result(job).payload
```

## RemoteProvider

`RemoteProvider(url, token)` has the same API and runs jobs on a [mivt server](../usage/remote.md). It uses only the
standard library, so it adds nothing to the desktop build.

- `submit` raises `TransferNotAuthorized` **before anything is sent** unless `transfer` is a
  `TransferAuthorization` for this server that covers every input:
  `TransferAuthorization.for_files(url, paths)` for exactly these files, or
  `TransferAuthorization(destination=url)` for any file (a session or an organization policy).
- After `submit` returns, a background thread hashes each input, uploads the ones the server lacks (`HEAD`, then
  `PUT /v1/blobs/{sha256}`) and submits the job with an idempotency key. Events then arrive over SSE. A dropped
  connection is resumed from the last event. After five failed attempts the job fails, and the message says the
  remote job may still be running.
- The job stays `queued` while its files upload, and upload progress arrives as `progress` events. In the result,
  provenance input paths are rewritten to the local files.
- Nothing is retried, and nothing falls back to local processing.

```python
from mivt_core.remote import RemoteProvider, TransferAuthorization

with RemoteProvider("https://mivt.example.org", token) as provider:
    req = verify_request("pred.nii.gz", reference="ref.nii.gz")
    ok = TransferAuthorization.for_files(provider.url, [r.path for r in req.inputs.values()])
    job = provider.submit(req, transfer=ok)
    result = provider.result(job).payload   # provenance.provider == "remote:<server-id>"
```
