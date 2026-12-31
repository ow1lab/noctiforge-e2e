# NoctiForge qualification

One Nix-provisioned command **builds and publishes the real Rust SDK echo guest,
then invokes it through HTTP → scheduler → one registered worker**, using three
caller-selected Git commits. The worker starts with an empty independent cache
and obtains the artifact from the real artifact service. Success requires HTTP
200 and the exact SDK response bytes, not just reachable listeners.

This extends publication ticket [#2](https://github.com/ow1lab/noctiforge-e2e/issues/2)
with [#3](https://github.com/ow1lab/noctiforge-e2e/issues/3), under
[spec #1](https://github.com/ow1lab/noctiforge-e2e/issues/1). No generated WAT,
prebuilt guest, fake service, protocol-pin rewrite, or compatible-revision
fallback is used. Failure/isolation/lifecycle verification is tracked in
[#4](https://github.com/ow1lab/noctiforge-e2e/issues/4). A manual-only GitHub
Actions entry point is provided by [#5](https://github.com/ow1lab/noctiforge-e2e/issues/5);
see [manual operation and verification](docs/manual-qualification.md), including
any remote verification limitation. Rollout, rollback, offline cache, multiple
workers and a separate local CLI invocation assertion are deferred. Automatic
cross-repository triggers and merge gating are also deferred. This does **not**
complete [Core release ticket #23](https://github.com/ow1lab/NoctiForge/issues/23).

## Qualify Core release candidates

The same public command also accepts `--core-candidate candidate.json` instead
of the three source-mode revision flags. It verifies and runs the **supplied
x86-64 CLI archive and three OCI archives**, without building Core substitutes.
E2E selects SDK/HTTP revisions itself. See the [candidate input/result contract](docs/core-candidate-qualification.md)
for transport identities, failure classes, bounded container cleanup, and the
actual local Docker-access failure evidence. Contract tests using command
doubles are **not** successful runtime qualification.

## Run locally (source mode)

Prerequisites: **x86-64 Linux, Nix installed with access to its store/daemon, and
network access** to GitHub and upstream dependency/binary caches. No separately
installed Git, Python, Rust, Cargo, protoc, grpcurl, curl or devenv is needed.
The E2E flake locks orchestration tools; each selected project retains its own
locked build environment/toolchain. Real-service orchestration runs outside the
Nix sandbox; only project builds use their usual Nix build mechanisms.

From a checkout of this repository:

```sh
nix --extra-experimental-features 'nix-command flakes' run --no-update-lock-file . -- \
  --sdk-sha 7a619e182b667028414122d115623c96b0296d65 \
  --core-sha ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93 \
  --http-sha 7577b9e8340101521750fc9ae48f4d980a389416 \
  --results-dir "$PWD/results/http-example"
```

All three revision arguments are required **full 40-character Git commit SHAs**,
not branch names, tags, shortened SHAs, or artifact digests. Checkouts are fetched
from `ow1lab/noctiforge-sdk-rust`, `ow1lab/NoctiForge`, and
`ow1lab/noctiforge-http` over HTTPS into new run-owned directories, detached at
and verified against exactly those commits. The example Core commit implements
`--storage-path` (Core #36, PR #41); selecting it does not assert PR merge status.
Older commits lacking that option fail explicitly before import. They are never
patched or allowed to use default CLI storage.

`--results-dir` must name a **new** directory; existing results are never
overwritten. If omitted it defaults to `./results/<unique-id>`. Its absolute path
is printed to stderr immediately. On success stdout reports `Qualified
SDK-to-HTTP invocation; published manifest: <64 lowercase hex characters>`, only
after publication, exact HTTP response validation, source verification and
cleanup. Any required-stage failure or interruption exits nonzero. A missing
required argument exits with a usage error before creating state/results.

See [HTTP qualification evidence](docs/http-qualification.md) for the recorded
three-commit demonstration and [historical publication evidence](docs/publication-qualification.md)
for #2. See [failure and cleanup verification](docs/failure-qualification.md)
for #4 coverage, commands, fault methods and retained evidence. The manifest digest is not a Git commit and need not be identical between
builds in differently named temporary source directories (debug guest bytes can
differ).

## Run manually in GitHub Actions

The [Exact-commit qualification workflow](.github/workflows/qualify.yml) exposes
only `workflow_dispatch`, with required string inputs `sdk_sha`, `core_sha` and
`http_sha`. Once the workflow is registered on the repository's default branch:

```sh
gh workflow run qualify.yml --repo ow1lab/noctiforge-e2e --ref <e2e-branch-or-tag> \
  -f sdk_sha=7a619e182b667028414122d115623c96b0296d65 \
  -f core_sha=ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93 \
  -f http_sha=7577b9e8340101521750fc9ae48f4d980a389416
```

Alternatively use **Actions → Exact-commit qualification → Run workflow** and
select the E2E ref and three commits. The E2E ref selects the harness; the three
inputs select the projects under test. Choose trusted commits: their build scripts
execute code. This is qualification, not a sandbox for untrusted source.

The x86-64 Ubuntu job only checks out this repository, provisions Nix, runs the
same app shown above, and uploads `results/`. Inputs travel through quoted
environment variables unchanged; validation belongs to the app. A nonzero app
exit fails the job. Its 120-minute orchestration bound is inside a 125-minute
command timeout (90-second forced-termination grace), leaving time before the
150-minute job bound for setup and diagnostics upload. No builds, service
readiness, payload assertions or compatibility logic are duplicated in YAML.

Download **`qualification-<run-id>-<attempt>`** from the run's Artifacts section.
It retains `qualification/result.json`, revision snapshots and per-process logs
for **14 days**, on success or failure. Upload uses `always()`; if Nix/setup fails
before the app creates results, inspect the Actions console instead. Job
cancellation, hard timeout, host loss or an upload failure can prevent retention;
`always()` is not a guarantee against infrastructure loss. See the [manual
operation guide](docs/manual-qualification.md) for dispatch prerequisites,
troubleshooting, test commands and actual verification evidence.

## What the command does

1. Validates all inputs, checks out and records the exact commits, and snapshots
   all tracked sources, including manifests, Cargo locks and Nix/devenv locks.
   Embedded Git dependency revisions are recorded separately from runtime Core.
2. Builds selected Core's CLI, artifact service, scheduler and worker through its
   committed flake with `--no-update-lock-file`. Uses installed binaries, not a
   local Cargo target directory. Checks CLI help for the isolated-storage option.
3. Enters selected SDK's committed devenv environment and runs
   `cargo build --locked --workspace --target wasm32-wasip1`. Requires the actual
   `target/wasm32-wasip1/debug/echo.wasm` and records size/hash. Every run has a
   fresh checkout, target directory and Cargo home. Builds selected HTTP's
   `.#default` with its committed flake and `--no-update-lock-file`.
4. Starts a real artifact service on an ephemeral IPv4 loopback port with fresh
   storage. Readiness polls public gRPC `GetManifest` with a missing digest
   (expects `NOT_FOUND`) and checks that the owned service has not exited.
5. Imports through `noctiforge --storage-path <private-cli-state> import`, then
   publishes with `push <digest> --remote <loopback-url>`. Push uses transactional
   manifest-and-referenced-blob publication, not separate blob/manifest writes.
   Public `GetManifest` confirms availability; no SQLite layout is inspected.
6. Starts the real scheduler and one worker. CLI, artifact-service and worker
   storage are distinct fresh directories. The worker receives only its empty
   private cache, the remote artifact URL, and the private scheduler URL. It is
   never given CLI storage or prepopulated artifacts. Readiness requires the
   existing successful `Worker registered with scheduler` diagnostic, not merely
   a worker listening socket. No new health/registry API is introduced.
7. Writes retained `adapter.toml` outside the Nix store with a `POST /invoke`
   invocation route for `sha256:<manifest digest>` (the CLI uses bare hex).
   Starts the real HTTP adapter and waits for its listener diagnostic. Sends
   `{"name":"NoctiForge"}` via bounded HTTP and requires status **200** and bytes
   **`{"msg":"Hello NoctiForge"}`**, without a trailing newline. This actual
   request proves the registered distributed execution path and guest ABI.
   Protocol/function errors or unexpected payloads fail rather than being repaired.
8. Verifies all tracked selected source files are byte-for-byte unchanged,
   terminates/reaps owned processes and removes disposable state. Nothing uses
   `/var/lib/noctiforge` or sibling developer checkouts. SDK/HTTP protocol pins
   remain unchanged even when different from the selected runtime Core commit.

## Diagnostics and lifecycle

The retained result directory is separate from disposable checkouts/build output
and service storage. It contains:

- `result.json`: three requested/resolved revisions, Cargo-locked embedded Git
  sources, guest size/hash, installed Core/HTTP outputs, stage outcomes/timestamps,
  endpoints, distinct storage paths and initially empty worker-cache evidence,
  subprocess commands/PIDs/exit codes, manifest digest on successful qualification,
  HTTP request/response/status, source verification, cleanup and failure details.
- `logs/<command>.stdout` and `.stderr`: fetch/build/help/import/push/readiness
  diagnostics and separate `artifact`, `scheduler`, `worker`, `http` service logs.
- `logs/http-invoke.{stdout,stderr,body,headers}`: status, curl diagnostics and
  unmodified response body/headers. An error response is retained on mismatch.
- `adapter.toml`: exact invocation route, digest and private scheduler mapping.
- `sources/{sdk,core,http}-{before,after}.json`: SHA-256 snapshots of tracked
  sources. These are also checked/retained on failure or interruption where a
  checkout completed. Generated build files and devenv's run-owned Git hooks
  are not modifications to selected tracked sources.

Deadlines: each fetch 180 seconds, each build 3600 seconds, each readiness or
registration wait 30 seconds, other commands 60 seconds, and total orchestration
7200 seconds. Artifact readiness RPCs have 2-second transport/3-second process
bounds. HTTP has a 2-second connect bound, 30-second adapter/scheduler request
bounds, 35-second curl total bound and 36-second process bound. Scheduler/worker
shutdown grace is 2 seconds per drain. Every external command is polled for early
service exits and interruption; readiness polling uses diagnostics/public
transport rather than fixed startup sleeps.

Each subprocess has an owned process group. SIGINT/SIGTERM become diagnosed
failures; cleanup sends TERM, waits up to 5 seconds per child, escalates the group
to KILL as needed and waits up to another 5 seconds for its direct child. Any
remaining descendants in the owned group are killed too. Cleanup is attempted on
success, failure and interruption; any cleanup error makes the run fail and is
recorded. SIGKILL/host crash cannot execute cleanup.

Port selection briefly releases an ephemeral socket before a service binds it
because upstream accepts an address, not an inherited listener. Contention is a
startup failure, not grounds to change versions or silently retry publication.
Nix's shared immutable store and binary caches are allowed; writable service
storage and guest build output are never reused. Git global/system configuration
and inherited Cargo/Rust/devenv/NoctiForge settings are excluded from child
environments. HTTP requests ignore curl user configuration and proxies; normal
Nix daemon/cache configuration remains available for builds.

## Tests

Fast, offline public-subprocess contract tests (invalid/missing SHA, retained
failure diagnostics, refusing to overwrite results):

```sh
nix --extra-experimental-features 'nix-command flakes' flake check --no-update-lock-file
# Or: nix develop --no-update-lock-file --command python3 -m unittest discover -s tests -v
```

Real, slower acceptance tests with network/build access:

```sh
nix develop --no-update-lock-file --command python3 tests/qualification.py
nix develop --no-update-lock-file --command python3 tests/failures.py
nix develop --no-update-lock-file --command python3 tests/manual_workflow.py
```

All invoke the **same Nix app**, not duplicate orchestration, and retain results
under unique temporary directories, printing the paths. `qualification.py` runs
two complete successes, checking exact revisions, real publication, literal HTTP
status/response, unchanged sources/embedded dependencies, explicit isolated
storage and fresh guest paths. It compares state roots/storage across runs and
checks that each worker initially has an empty independent cache. Linux process
identity observations and owned-group checks verify cleanup after success.

`failures.py` retains the #2/#3 regressions and verifies unavailable commits for
all projects, actual Cargo build failure, missing generated guest, early service
exit, readiness expiration, invocation error, request timeout, SIGINT/SIGTERM,
bounded shutdown/KILL escalation, retained useful diagnostics, unchanged sources
and no surviving observed descendants or owned process groups. It uses actual
process signals and generated-output filesystem faults, not fake services,
replacement builders or edited selected manifests. See the [failure evidence
and coverage audit](docs/failure-qualification.md) for precise cases and limits.

`manual_workflow.py` executes the literal workflow `run` script with the same
Bash fail-fast options as Actions. It verifies shell-bearing inputs remain exact
data and fail with retained diagnostics, then runs the real three-commit happy
path. It does not emulate GitHub's checkout, Nix provisioning or artifact upload;
only an actual remote dispatch can verify those. Fast flake checks also validate
the manual-only workflow contract; PyYAML is a test/development dependency only.
