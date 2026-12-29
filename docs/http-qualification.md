# SDK-to-HTTP qualification evidence — ticket #3

Observed **2026-12-29**, x86-64 Linux/NixOS. This extends the existing publication
command, not a second orchestrator. Real SDK build → installed CLI import/push →
artifact service → HTTP adapter → scheduler → one registered, empty-cache worker
completed successfully. No guest/service substitutes, upstream patches, protocol
pin rewrites, default CLI state or sibling working trees were used.

## Exact selection and result

| Item | Recorded value |
| --- | --- |
| SDK requested and resolved | `7a619e182b667028414122d115623c96b0296d65` |
| Core requested and resolved | `ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93` |
| HTTP requested and resolved | `7577b9e8340101521750fc9ae48f4d980a389416` |
| SDK and HTTP unchanged Cargo-locked protocol | `b69ed5fae38673b8f3da31a2f52372862a85d373` |
| E2E tooling Nixpkgs lock (unchanged from #2) | `1e69be93f90631933f1b6cb823bc985c152d2575` |
| Fresh WASI echo guest | 3,972,325 bytes |
| Guest SHA-256 | `03a7675bff86edda928b1732cad5b915074adcc4e72488019465b83ba43a5ff9` |
| Published manifest digest | `3ac2e4564e854b2fe7b96f5d08b1250138d8e02a922da1d507404017c70741cc` |
| HTTP request bytes | `{"name":"NoctiForge"}` |
| HTTP response | **200**, exact bytes `{"msg":"Hello NoctiForge"}`, no newline |
| Final result | `passed`, sources unchanged, cleanup complete with no errors |

Retained first full-run evidence:

- `/tmp/nix-shell.oLw9Ic/noctiforge-qualification-test-fbzu7edo/results/result.json`
- Same directory: `logs/`, `sources/`, `adapter.toml`.
- Transcript: `/tmp/noctiforge-e2e3-green-http.log`.

Command executed from the feature worktree:

```sh
nix develop --no-update-lock-file --command python3 tests/qualification.py \
  nix run --no-update-lock-file path:/tmp/noctiforge-e2e3 --
```

`path:` includes development worktree files before their commit; ordinary usage
is `nix run . --` with all three SHA arguments as documented in the README.
The acceptance test calls that same app and checks exact resolved commits;
public import/push and manifest availability; all required stages; literal HTTP
status/body files; retained config and dependency records; unchanged source
snapshots for all three projects; one process per service; removed writable
state; recorded exit codes; and absence of every owned process group.

CLI, artifact and worker storage were distinct children of the fresh disposable
`/tmp/nix-shell.oLw9Ic/noctiforge-e2e-lc40roxw/`. Worker storage was empty before
startup; the worker's recorded command supplies its own storage path and the
artifact remote URL, not CLI storage. The existing worker diagnostic confirms
successful scheduler registration. The exact HTTP response then proves the
actual registered execution path, artifact retrieval and SDK ABI. No private
SQLite-layout inspection is an acceptance assertion. Writable state was removed;
these result paths remain local review artifacts, not portable build outputs.

Core and HTTP consume their own locked Nix environments; SDK uses its committed
devenv environment and `cargo build --locked --workspace --target wasm32-wasip1`.
All tracked sources, including manifests/locks and the different embedded
protocol pin, remained byte-for-byte unchanged. No compatibility repair was
attempted. Immutable Nix outputs may come from cache; the SDK guest always comes
from this run's fresh checkout/target/Cargo home. Guest and manifest hashes may
differ across fresh debug builds because source paths differ.

## Committed-checkout repeats and tool provisioning

The full acceptance test passed twice more using the normal Git-backed `.#`
app from committed implementation `26af427` (not development `path:` input).
The first repeat deliberately removed host tools and disabled outer experimental
features, demonstrating that the app itself provisions curl as well as all
previous tools and enables nested Nix features:

```sh
PATH=/nonexistent NIX_CONFIG='experimental-features =' \
  /nix/store/phzh0ymkfypfmmcgcdmj6rhd73iypiax-python3-3.14.10/bin/python3 \
  tests/qualification.py /run/current-system/sw/bin/nix \
  --extra-experimental-features 'nix-command flakes' \
  run --no-update-lock-file .# --
```

- Transcript: `/tmp/noctiforge-e2e3-committed-hermetic-http.log`.
- Results: `/tmp/noctiforge-qualification-test-va79m4l6/results/`.
- Guest: 3,967,485 bytes, SHA-256
  `df2c1b433003d4e72b5a7d94b806a94ebb6f5af623852ae5e625998991742902`.
- Published manifest:
  `66f0ab2a5f28a0d91bbf8bd4fa9343c097f42f4fad5aaee4e77cfbaef894b8a0`.
- HTTP 200 and exact `{"msg":"Hello NoctiForge"}`; sources unchanged; cleanup
  complete; fresh state `/tmp/noctiforge-e2e-cnx8kvi1` removed; no owned process
  groups survive. The absolute Python path is only this test launcher, not a
  normal-user prerequisite.

The README's normal development-shell acceptance command also passed:

```sh
nix develop --no-update-lock-file --command python3 tests/qualification.py
```

- Transcript: `/tmp/noctiforge-e2e3-committed-http.log`.
- Results: `/tmp/nix-shell.WSkpVz/noctiforge-qualification-test-rdh5bc4e/results/`.
- Published manifest:
  `b09db737b7f01638e0963ae01a9eecab64b44d142fa36a0da1013b2a726c9f92`.
- Same exact commits/status/payload and successful source/cleanup assertions.
  Fresh state `/tmp/nix-shell.WSkpVz/noctiforge-e2e-m6z0q2tz` was removed.
  These repeated runs used independent CLI/artifact/worker directories, not
  reused writable state. Result directories survived development-shell exit.

Other validation:

- `nix flake check --no-update-lock-file`: all checks passed, including four
  offline subprocess contract tests. Transcript:
  `/tmp/noctiforge-e2e3-committed-flake-check.log`.
- Pinned Python `unittest` and `py_compile qualify.py tests/*.py`: passed.
  Transcript: `/tmp/noctiforge-e2e3-unit-compile.log`.
- Pinned Nixfmt `--check flake.nix`, Git whitespace checks: passed.
- App derivation: `/nix/store/0x1bih47f84qzyi3s11w8fbflzhhjnf0-noctiforge-e2e.drv`.

Only this evidence document was amended after those committed-checkout tests;
runner, flake, lock and test code stayed unchanged.

## Failure and cleanup regressions

`tests/failures.py` passed with actual selected sources and processes. It now
supplies the HTTP SHA and retains the four publication regressions, adding two
checks with all four real services started:

| Result directory | Expected observation (verified) |
| --- | --- |
| `unavailable-sdk` | All-zero full SHA fails `checkout-sdk`, useful fetch log retained, no fallback |
| `unsupported-core` | Core `609bf409f2a125524088e6c8a1a4a57660557932` builds but fails `core-storage-option`; no import/default-state fallback |
| `interrupted-build` | SIGTERM during actual SDK build fails `build-sdk`, records signal 15 |
| `terminated-artifact` | Real artifact process killed; `artifact-ready` fails with early exit `-9` |
| `terminated-worker` | Real worker killed after HTTP starts; `http-ready` fails with early exit `-9` |
| `interrupted-stack` | Runner SIGTERM after all four services start; `http-ready` fails with signal 15 |

Transcript: `/tmp/noctiforge-e2e3-stack-failures.log`.
Result root: `/tmp/nix-shell.xC4RwG/noctiforge-publication-failures-5lkbeskx/`.
Every case verified nonzero exit, stage-specific diagnostics, unchanged completed
source snapshots, null qualification digest, removed writable state, complete
cleanup, all child exit codes and no surviving owned process groups. These are
focused #3 lifecycle regressions, not a claim that broader ticket #4 is done.

The documented `nix develop --no-update-lock-file --command python3 tests/failures.py`
was also rerun against the committed Git-backed app; all six cases passed again.
Transcript: `/tmp/noctiforge-e2e3-committed-failures.log`. Results:
`/tmp/nix-shell.hzpStZ/noctiforge-publication-failures-1bq8xq7x/`. Both new
full-stack cases again failed at `http-ready` with the expected worker exit or
signal diagnostic, and every owned process group was gone after cleanup.

## Test-first evidence

The approved seam is the external command and real public CLI/HTTP/transport
workflow, explicitly confirmed by parent spec #1. No test inspects private Rust
data structures or storage schema.

- `/tmp/noctiforge-e2e3-red-input.log`: expected failure when the existing command
  lacked required `--http-sha` support; missing HTTP was not a usage error.
- `/tmp/noctiforge-e2e3-green-input.log`: four fast subprocess tests passed after
  adding required input/diagnostic recording.
- `/tmp/noctiforge-e2e3-red-http.log`: the extended real acceptance test failed
  after genuine publication because HTTP was unresolved and invocation absent.
  Publication alone was not accepted as complete qualification.
- `/tmp/noctiforge-e2e3-green-http.log`: the full real path passed after the
  HTTP/scheduler/worker slice, including exact expected output and cleanup.

## Scope and limitations

This is first-milestone #3 qualification, not completion of parent #1 or Core
release #23. Manual Actions, broader failure coverage, rollout/rollback, offline
cache, multiple workers and a separate local CLI invocation assertion are not
claimed. Network/cache availability and x86-64 Linux/Nix are required. Readiness
uses existing service diagnostics plus the actual HTTP request, without a new
public health API. Upstream's address-only listeners leave a short ephemeral
port release-to-bind race; contention fails visibly. SIGKILL/host crash cannot
run cleanup. No tracker closure or integration merge was performed by this work.
