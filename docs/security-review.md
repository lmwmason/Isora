# Security review (self-review, 2026-11-30)

Scope: the `isora` package. This is a developer review with greps and tests, **not** an
independent audit. Isora is a dependency tool, not a sandbox: installing packages can run
third-party build code, and `verify`/`matrix`/`run`/`Session` execute code with your privileges.

| Concern | Finding | Evidence |
|---|---|---|
| Shell injection | No `shell=True`, `os.system` or `os.popen`; every subprocess takes an argument list | `grep` over `src/` returns 0 matches; 15 `subprocess` calls |
| Unsafe deserialization | Worker protocol is JSON + raw buffers; no pickle/eval/exec/marshal. Unknown types are rejected or become handles. Frame and buffer sizes are capped; nesting depth capped at 200 | `transport/codec.py`; tests `test_unsupported_values_are_rejected_not_pickled` |
| Hostile package metadata | Names/versions/hashes are validated by strict grammar before being written into a requirements file (prevents option injection such as `1.0 --index-url=...`); environment directories are named from hex fingerprints only | `environment/manager.py::requirements_lines`, test `test_hostile_metadata_is_rejected` |
| Path traversal | Manifest reader refuses paths resolving outside the project; fingerprints are validated as hex before use in paths; Git revisions starting with `-` are rejected | `project/loader.py`; tests in `test_project_flows.py` |
| Temp files / races | `mkstemp` + `os.replace` for every written file; environments are built under a per-fingerprint OS file lock (released when the process dies) and become visible only when a completion marker is written last; incomplete directories are wiped | `test_concurrent_creation_builds_once`, `test_incomplete_environment_is_recovered` |
| Cache corruption | Result caches are written atomically and ignored if unreadable | `resolver/cache.py` |
| Credentials | Lockfiles store sanitized index URLs (no userinfo, no query) and file URLs reduced to basenames. **Limitation**: credentials in `index-url` are passed to pip on its command line (visible to local users via the process list) and may appear in pip's own diagnostics that Isora relays with `-v` | `IndexConfig.sanitized`, `sanitize_url` |
| Dependency integrity | Environments are installed with `--no-deps --only-binary=:all:` and `--require-hashes` when every package has a sha256 from the resolution. If any package lacks a hash, installation proceeds unhashed (the plan records no hash) | `environment/manager.py` |
| Authorization | Creating environments needs explicit authorization (`--allow-install` / `authorize_install=True` / `ISORA_AUTHORIZE_INSTALL=1`); running tests needs `--allow-tests`; applying a repair needs `--apply N --yes`, may require a verification record (`--min-evidence`), keeps a backup and restores on failed validation | tests in `test_verify.py`, `test_audit.py` |
| Worker leaks | Workers are closed by `Session.close()`, on timeout (killed), and at interpreter exit; shared-memory segments are unlinked by the receiver or by the sender's `release_segments()` | `test_close_terminates_all_workers`, `test_undelivered_shared_memory_is_cleaned_up` |
| Resource exhaustion by a worker | A malicious/buggy worker can send large frames up to the caps (header 256 MiB, buffer 16 GiB) or exhaust memory; the host does not sandbox workers. Tests accept `--memory-mb` (POSIX rlimit) | not mitigated beyond caps |
| Untrusted worker output | Results from a worker are data, but a *worker* is code you chose to run; handles can invoke arbitrary methods inside it | by design |

## Not verified

* Windows locking and macOS behaviour are exercised only by the default test suite in CI (e.g. concurrent environment creation passed on Windows); no stress testing on either.
* No fuzzing of `read_frame`/`Codec.decode` beyond unit tests.
* No review of pip's/uv's own behaviour.

Reporting channel for vulnerabilities: to be set by the repository owner before public release.
