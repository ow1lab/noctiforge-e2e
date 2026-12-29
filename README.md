# NoctiForge exact-commit qualification

This repository's first tracer bullet **builds and publishes a real Rust SDK
example** using caller-selected SDK and Core commits. It invokes the installed
Core CLI and a real loopback artifact service. No generated WAT, prebuilt guest,
fake service, protocol-pin rewrite, or compatible-revision fallback is used.

This implements publication ticket [#2](https://github.com/ow1lab/noctiforge-e2e/issues/2),
part of [spec #1](https://github.com/ow1lab/noctiforge-e2e/issues/1). HTTP, scheduler,
worker invocation and manual GitHub Actions are subsequent tickets, **not claims
made by this command**. This does not complete Core release ticket #23.

## Run locally

Prerequisites: **x86-64 Linux, Nix installed with access to its store/daemon, and
network access** to GitHub and upstream dependency/binary caches. No separately
installed Git, Python, Rust, Cargo, protoc, grpcurl or devenv is needed. The E2E
flake locks its orchestration tools; each selected project retains its own locked
build environment/toolchain. The command runs normally outside the Nix sandbox;
only project builds use their usual Nix build mechanisms.

From a checkout of this repository:

```sh
nix --extra-experimental-features 'nix-command flakes' run --no-update-lock-file . -- \
  --sdk-sha 7a619e182b667028414122d115623c96b0296d65 \
  --core-sha ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93 \
  --results-dir "$PWD/results/publication-example"
```

Both revision arguments are required **full 40-character Git commit SHAs**, not
branch names, tags, shortened SHAs, or artifact digests. Checkouts are fetched
from `ow1lab/noctiforge-sdk-rust` and `ow1lab/NoctiForge` over HTTPS into new,
run-owned directories, detached at and verified against exactly those commits.
The example Core commit implements `--storage-path` (Core #36, PR #41); its use
here does not imply PR #41 is merged. Older commits lacking that option fail
explicitly before importing or writing CLI storage. They are never patched.

`--results-dir` must name a **new** directory; existing results are never
overwritten. If omitted it defaults to `./results/<unique-id>`. Its absolute path
is printed to stderr immediately. On success stdout reports `Published manifest:
<64 lowercase hex characters>`, only after push confirms the same digest, a
public `GetManifest` request succeeds, sources are verified, and cleanup finishes.
Any required-stage failure or interruption exits nonzero; a missing required
argument exits with a usage error before creating state/results.

See [recorded qualification](docs/publication-qualification.md) for exact evidence.
The manifest digest is not a Git commit and need not be identical between builds
in differently named temporary source directories (debug guest bytes can differ).

## What the command does

1. Validates inputs, checks out and records the exact commits, and snapshots all
   tracked sources, including manifests, Cargo locks and Nix/devenv locks.
2. Builds selected Core's `noctiforge-cli` and `noctiforge-artifact` through its
   committed flake with `--no-update-lock-file`. Uses the resulting installed
   binaries, not a local Cargo target directory. Checks CLI help for the required
   isolated-storage option before attempting import.
3. Enters selected SDK's committed devenv environment and runs
   `cargo build --locked --workspace --target wasm32-wasip1`. Requires the actual
   `target/wasm32-wasip1/debug/echo.wasm` output and records its size/hash. Every
   run has a fresh checkout, target directory and Cargo home.
4. Starts a real artifact service on an ephemeral IPv4 loopback port with fresh
   storage. Readiness polls the public gRPC `GetManifest` operation with a missing
   digest (expects `NOT_FOUND`) and checks that the owned service has not exited.
   No gRPC reflection or new health API is required.
5. Imports the guest through `noctiforge --storage-path <private-cli-state> import`,
   then publishes with `push <digest> --remote <loopback-url>`. Push uses Core's
   transactional manifest-and-referenced-blob publication operation, not separate
   blob/manifest writes. A successful public `GetManifest` confirms availability;
   no private SQLite/storage layout is inspected.
6. Verifies that all tracked selected source files are byte-for-byte unchanged,
   terminates/reaps owned processes and removes disposable state. CLI and service
   storage are separate; `/var/lib/noctiforge` and sibling developer checkouts are
   never used. Embedded Git dependencies (notably the SDK protocol's different
   Core pin) remain unchanged and are recorded, not replaced by selected Core.

## Diagnostics and lifecycle

The retained result directory is separate from disposable checkouts/build output
and service storage. It contains:

- `result.json`: requested/resolved revisions, Cargo-locked embedded Git sources,
  guest size/hash, installed Core outputs, stage outcomes/timestamps, public
  endpoint, subprocess commands/PIDs/exit codes, publication digest (on verified
  publication), source verification and cleanup outcome, and failure stage/error.
- `logs/<command>.stdout` and `.stderr`: separate fetch/build/help/import/push,
  readiness-attempt and manifest-read logs, plus the long-lived `artifact` logs.
- `sources/{sdk,core}-{before,after}.json`: SHA-256 snapshots of tracked sources.
  These are also checked/retained on build failure or interruption where a
  checkout was completed. Generated build files and devenv's run-owned Git hooks
  are not modifications to selected tracked sources.

Deadlines: each fetch 180 seconds, each build 3600 seconds, readiness 30 seconds
(with 2-second RPCs and 3-second subprocess bounds), other commands 60 seconds,
and total orchestration 7200 seconds. Child exits are checked during command and
readiness polling, not just at startup. Each subprocess has an owned process
group. SIGINT/SIGTERM become diagnosed failures; cleanup sends TERM, waits up to
5 seconds, escalates the group to KILL as needed and waits up to another 5 seconds
for its direct child. Descendants in the owned group are also killed. Cleanup is
attempted on success, failure and interruption; any cleanup error makes the run
fail and is recorded. SIGKILL/host crash cannot run cleanup.

Port selection briefly releases an ephemeral socket before Core binds it because
Core accepts an address, not an inherited listener. Contention is a startup
failure, not grounds to change source/versions or silently retry publication.
Nix's shared immutable store and binary caches are allowed; writable service
storage and guest build output are never reused across runs. Git global/system
configuration and inherited Cargo/Rust/devenv/NoctiForge settings are excluded
from child environments; normal Nix daemon/cache configuration remains available.

## Tests

Fast, offline public-subprocess contract tests (invalid/missing SHA, retained
failure diagnostics, refusing to overwrite results):

```sh
nix --extra-experimental-features 'nix-command flakes' flake check --no-update-lock-file
# Or: nix develop --no-update-lock-file --command python3 -m unittest discover -s tests -v
```

Real, slower acceptance tests with network/build access:

```sh
nix develop --no-update-lock-file --command python3 tests/publication.py
nix develop --no-update-lock-file --command python3 tests/failures.py
```

Both invoke the **same Nix app**, not duplicate orchestration. They retain their
results in unique temporary directories and print the paths (a Nix development
shell may nest them under its own `/tmp/nix-shell.*` directory).
`publication.py` checks exact commits, actual import/push digest outputs, public
manifest availability, unchanged sources, disposed state and no surviving owned
process groups. `failures.py` checks a truly unavailable commit, actual Core
`609bf409f2a125524088e6c8a1a4a57660557932` lacking the required CLI option,
SIGTERM during a real SDK build, and unexpected termination of the real artifact
service, including retained diagnostics and process-group cleanup. These narrow publication tests do not replace the later full HTTP
qualification/failure suite. No fake service or fake guest is used by any test.
