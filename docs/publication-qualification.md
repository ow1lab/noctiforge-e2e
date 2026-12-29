# Publication qualification evidence — ticket #2

Historical #2 evidence below describes the two-input publication command at that
revision. The command now requires all three SHAs and performs HTTP invocation;
see [current usage](../README.md) and [#3 evidence](http-qualification.md).
The acceptance test has been extended/renamed to `tests/qualification.py`.

Observed on **2026-12-29**, x86-64 Linux/NixOS. This is a real SDK build and
CLI-to-artifact-service publication, **not an HTTP invocation qualification**.
Core #36's exact implementation commit was fetched without any patches; PR #41
remaining open does not change the commit selected for this demonstration.

## Exact selection and successful result

| Item | Recorded value |
| --- | --- |
| SDK requested and resolved | `7a619e182b667028414122d115623c96b0296d65` |
| Core requested and resolved | `ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93` |
| SDK's unchanged Cargo-locked protocol dependency | `b69ed5fae38673b8f3da31a2f52372862a85d373` |
| E2E tooling Nixpkgs lock | `1e69be93f90631933f1b6cb823bc985c152d2575` |
| Freshly built WASI echo guest | 3,967,485 bytes |
| Guest SHA-256 | `f043d5d9012fc8b2ae405d3616bd9472a46b3de859d858a8e9f9a5cffcf472b6` |
| Published manifest digest | `2fe8faa38f093b7187cc68df62d0cac557f69d8b214c4404e79ce7838405ba37` |
| Public service endpoint during run | `http://127.0.0.1:50739` |
| Result | `passed`, sources unchanged, cleanup complete with no errors |

Retained host evidence:

- `/tmp/noctiforge-publication-test-_xtxlvhg/results/result.json`
- `/tmp/noctiforge-publication-test-_xtxlvhg/results/logs/`
- `/tmp/noctiforge-publication-test-_xtxlvhg/results/sources/`
- Test transcript: `/tmp/noctiforge-e2e2-final-publication-test.log`

The transcript ends with `PASS: real SDK publication`. The acceptance test checks
both verified commit identities; successful build, storage-option, readiness,
import, push, manifest-read and source-verification stages; exact digest-only
CLI import/push stdout; retained source hashes; removed state; exit codes for all
owned subprocesses; and absence of every owned process group after completion.
The disposable state `/tmp/noctiforge-e2e-2zu3r1xi` was removed. Evidence paths are
local review artifacts, not portable checked-in build outputs.

The run was deliberately launched with **`PATH=/nonexistent`** and
**`NIX_CONFIG='experimental-features ='`**, using an absolute host Nix executable
and enabling flakes only on the initial invocation. The E2E app supplied its
own locked tools and enabled the necessary features for nested builds. This
verifies that host Git/Python/Rust/devenv/grpcurl or a populated developer PATH
was not needed by qualification. The Python acceptance-test launcher itself
was an absolute Nix-store executable; it is not a prerequisite for the normal
`nix run` command in the README.

Executed from `/tmp/noctiforge-e2e2` (a run-owned feature worktree):

```sh
PATH=/nonexistent NIX_CONFIG='experimental-features =' \
  /nix/store/phzh0ymkfypfmmcgcdmj6rhd73iypiax-python3-3.14.10/bin/python3 \
  tests/publication.py /run/current-system/sw/bin/nix \
  --extra-experimental-features 'nix-command flakes' \
  run --no-update-lock-file path:/tmp/noctiforge-e2e2 --
```

`path:` includes not-yet-committed worktree files during development. For a
committed checkout, use the normal `nix run . -- ...` command from the README.
An earlier real run also passed, with results at
`/tmp/noctiforge-publication-test-tkh_esv9/results`. Different debug source paths
produced a different guest/manifest hash; the test does not impose a fixed
artifact hash or reuse either prior guest.

## Real failure/lifecycle checks

`tests/failures.py` passed against the same Nix app with actual fetched commits
and processes. Transcript: `/tmp/noctiforge-e2e2-final-failures-test.log`.
Retained result root: `/tmp/noctiforge-publication-failures-88vkxp26/`.

| Result directory | Expected observation (verified) |
| --- | --- |
| `unavailable-sdk` | All-zero full SHA fails `checkout-sdk`, Git fetch diagnostics retained, no fallback revision |
| `unsupported-core` | Exact Core `609bf409f2a125524088e6c8a1a4a57660557932` builds but fails `core-storage-option`; no import/global-storage fallback |
| `interrupted-build` | SIGTERM during actual SDK build fails `build-sdk`, records signal 15, terminates/reaps the build process group |
| `terminated-artifact` | Killing the real artifact child fails `artifact-ready` with early exit `-9`, retains service logs |

Every case exited nonzero with the expected stage/error, a null published digest,
removed disposable state, complete cleanup, and no surviving owned process
group. Completed source snapshots remained unchanged. A concurrent Nix evaluation
emitted one ignored evaluation-cache SQLite-busy warning; the expected tests and
cleanup checks still passed. No fake service/guest or upstream patch was involved.

## Committed-checkout repeats

After committing the implementation, both documented development-shell commands
were rerun against the normal Git-backed `.#` app (not a development `path:`
source). Both passed:

- `nix develop --no-update-lock-file --command python3 tests/publication.py`
  - Transcript: `/tmp/noctiforge-e2e2-committed-publication-test.log`.
  - Results: `/tmp/nix-shell.8zICin/noctiforge-publication-test-q801j__m/results`.
  - Published digest: `deb21546c9beefd666cb69adeb72f7905622faec569afe7015d8cfc84206623f`.
- `nix develop --no-update-lock-file --command python3 tests/failures.py`
  - Transcript: `/tmp/noctiforge-e2e2-committed-failures-test.log`.
  - Results: `/tmp/nix-shell.pClqJk/noctiforge-publication-failures-3gbys65w/`.
  - All four expected failures and cleanup checks passed.
- `nix flake check --no-update-lock-file`
  - Transcript: `/tmp/noctiforge-e2e2-committed-flake-check.log`.
  - All three fast public-subprocess contract tests passed.

Only this evidence/documentation was updated after those repeats; runner code,
locks and tests were unchanged. All listed result directories remained present
after the development-shell commands exited.

## Test-first evidence

The agreed seam is the external qualification command and real public CLI/
artifact transport, as specified by parent #1; no tests inspect private storage.

- `/tmp/noctiforge-e2e2-red-input.log`: expected failing subprocess test before
  the command existed; `/tmp/noctiforge-e2e2-green-input.log`: passed after the
  input/diagnostic slice was implemented.
- `/tmp/noctiforge-e2e2-red-publication.log`: expected failure when the command
  only validated inputs and had not yet fetched/built/published anything. It
  failed on absent resolved revisions, rather than accepting a hollow green run.
- `/tmp/noctiforge-e2e2-final-publication-test.log`: the same acceptance seam
  passed against actual freshly fetched/built SDK and installed Core binaries.
- `/tmp/noctiforge-e2e2-flake-check.log`: all fast public-command contract checks
  passed inside the flake check, without networked services in the Nix sandbox.

No issue closure, integration merge, upstream source patch, HTTP/scheduler/worker
qualification, GitHub workflow run, or completion of Core release #23 is implied.
