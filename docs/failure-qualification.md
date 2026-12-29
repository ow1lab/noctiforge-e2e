# Failure, isolation and lifecycle qualification — ticket #4

Observed **2026-12-29**, x86-64 Linux/NixOS. This qualifies the existing single
`qualify.py` / Nix app through its public command, result files, actual processes
and real service transports. It does not introduce another stack orchestrator,
replacement tools/services, patched selected sources or a compatibility catalog.

## Run the checks

Only Linux/Nix and network/store access are required; the locked development
shell provides the test launcher and all orchestration tools:

```sh
nix --extra-experimental-features 'nix-command flakes' flake check --no-update-lock-file
nix develop --no-update-lock-file --command python3 tests/qualification.py
nix develop --no-update-lock-file --command python3 tests/failures.py
```

The first command runs offline subprocess input/diagnostic tests. The second
performs **two** full real SDK-to-HTTP successes and compares their isolation.
The third runs deliberate real failure/interruption cases. Both slow scripts
call the same `nix run --no-update-lock-file .# --` command as normal users and
print their retained temporary result root. They accept an alternate runner
command as trailing arguments for testing an uncommitted worktree, for example
`nix run --no-update-lock-file path:/absolute/worktree --`.

No networked services run inside a pure Nix check sandbox. Cold-cache project
builds can take substantially longer than the warm-cache observations below.
Do not run the scripts with Python optimization (`-O`): acceptance assertions
must remain enabled.

## Audit: reused coverage and added checks

The #2/#3 tests already exercised real publication, exact HTTP success, an
unavailable SDK SHA, unsupported Core storage selection, SIGTERM during build,
artifact death, worker death and full-stack SIGTERM. Those cases are retained,
not replaced with test-only runner entry points.

| Contract | Public-boundary evidence added for #4 |
| --- | --- |
| Malformed/missing inputs | Branch, short, nonhex and empty values for **each** named SHA; identify the input, retain requested value, resolve nothing, create no children or disposable state. Existing missing-argument and no-overwrite checks retained. |
| Unavailable commits | All-zero full SHA for **each** project fails its own checkout stage, with useful Git stderr and no substitute revision. |
| Build failure | Obstruct only the fresh checkout's **untracked** generated `sdk/target` with a regular file. Actual devenv/Cargo exits unsuccessfully with a filesystem error; selected tracked sources/locks remain unchanged. No injected builder or synthetic guest. |
| Missing guest | Let the actual SDK build finish successfully while the runner is paused, remove only its generated `echo.wasm`, resume. `build-sdk` must fail explicitly before import, without reusing another guest. |
| Early startup/service exit | Kill the actual artifact process; require diagnosed early exit and runner completion within 20 seconds, rather than consuming the readiness deadline. Retain the existing real worker-death regression. |
| Readiness and shutdown expiration | Stop the actual artifact process with SIGSTOP. Public readiness RPCs cannot complete; the runner must exhaust bounded readiness, then escalate past a service unable to honor TERM to KILL. |
| Invocation error | Stop the registered real worker before the request. Actual HTTP/scheduler invocation must fail non-200 (503/504), retain response body and service diagnostics, and finish including cleanup within 55 seconds. |
| Request expiration | Wait for the actual HTTP listener diagnostic, stop HTTP before the request, then require curl's real timeout (exit 28), retained timeout stderr and completion including cleanup within 60 seconds. |
| Signals and descendants | Add SIGINT during a real SDK build **after descendants exist**, retaining SIGTERM build/stack cases. Observe Linux process identities (PID plus start time), including descendants outside their ancestor's process group; no observed live process **or zombie** may survive. |
| Repeated isolation | Two full successes must have different state roots, pairwise-disjoint CLI/artifact/worker directories, recorded explicit storage flags, one initially empty independent worker, remote artifact endpoint, fresh selected SDK guest paths, and exact HTTP 200/body on both runs. |
| Diagnostic retention and unchanged selection | Every failure and success checks completed before/after tracked-source snapshots, including manifests/locks; all command log files and exit records remain readable after writable state is gone. Existing embedded protocol revisions remain distinct from selected Core. |

`tests/process_observation.py` only observes the external Linux process boundary
and retained result contract. It does not import the runner or inspect Rust
internals, registry state or SQLite layouts. Successes sample descendants
throughout execution; fault cases retain observed identities alongside timing
bounds in `fault.json` or `observed-descendants.json`. Every completed run also
checks that **every** recorded owned process group is absent, direct-child exit
codes are recorded, cleanup is complete, and disposable state is absent.

Fault coordination pauses the **runner** with SIGSTOP/confirmed wait status,
injects the fault into the actual child or generated output, then resumes it.
It does not replace a service or alter the selected source. Child work can
continue while the runner is paused. In particular, fault injection must precede
potentially expensive process-tree observation, so an already-started readiness
RPC cannot succeed during that observation interval.

## Development evidence and test-first findings

The agreed seam is parent spec #1's external command and real public
CLI → HTTP → scheduler → worker workflow. Tests were added at that seam first,
then run against the existing implementation. The checked runtime behavior did
not warrant a runner, flake or lock change; no artificial red test or speculative
runtime rewrite is claimed.

An initial expanded-suite run failed its **test's expected stage**, not the
runner's contract: process-tree observation before the artifact SIGSTOP let the
first readiness RPC succeed; the subsequent actual publication then failed
nonzero, retaining diagnostics and cleaning up. The correction confirms the
runner is paused and injects the fault before observing descendants. Evidence:
`/tmp/noctiforge-e2e4-failures.log`, retained root
`/tmp/nix-shell.PMRKN7/noctiforge-qualification-failures-o14rxuw1/`.
This incomplete initial run is not counted as a passing failure suite.

The first repeated-success run passed:
`/tmp/noctiforge-e2e4-repeat.log`, results
`/tmp/nix-shell.XL0Xqo/noctiforge-qualification-test-ljyr9hc2/{first,second}/`.
It proved two exact real HTTP responses, preserved source snapshots, removed
state, and no surviving observed descendant identities or owned process groups.

The corrected expanded suite passed **all 14 cases**:
`/tmp/noctiforge-e2e4-failures-green.log`, results
`/tmp/nix-shell.BqQ4pH/noctiforge-qualification-failures-edrb6fql/`.
Observed fault-to-final-exit times (including cleanup) were 7.67s for actual
Cargo exit 101, 18.72s for missing generated guest after a successful build,
36.04s for readiness exhaustion/KILL escalation, 35.41s for HTTP 504 from the
stopped worker, and 40.39s for curl exit 28 against the stopped HTTP service.
These are observations, not tighter promises than the asserted bounds.
All completed tracked snapshots matched, direct-child exit codes were recorded,
writable state was removed, retained logs were readable, and owned process
groups/observed descendant identities were absent.

Offline validation passed four unittest methods, including 12 malformed-input
subcases; `py_compile qualify.py tests/*.py` and `git diff --check` passed.
Transcripts: `/tmp/noctiforge-e2e4-unit-final.log` and
`/tmp/noctiforge-e2e4-compile.log`.

## Committed-checkout acceptance

Both documented slow commands were rerun successfully against the normal
Git-backed `.#` app from committed test implementation
`eea6a8a18504114b96ad50b775c63be342cbd9fa`, without a development `path:` input:

```sh
nix develop --no-update-lock-file --command python3 tests/qualification.py
nix develop --no-update-lock-file --command python3 tests/failures.py
nix flake check --no-update-lock-file
```

- **Two real successes**, transcript
  `/tmp/noctiforge-e2e4-committed-repeat.log`; results
  `/tmp/nix-shell.WLdXYm/noctiforge-qualification-test-5nvvymiw/{first,second}/`.
  Both returned HTTP 200 and exact `{"msg":"Hello NoctiForge"}`. The two
  disjoint state roots `noctiforge-e2e-hvzjpncy` and `noctiforge-e2e-x56c6h2e`
  were removed; each worker initially had an empty independent cache. Published
  manifests were respectively
  `4341d2b5fc6a82fcc99eb362717820c45d4246a1ca2aafbff6100691be7f41f3` and
  `af5b3ca85c1894057fa1406652654aa7f87f16824c0520b2037654e461690518`.
  The success tests observed 194 and 204 descendant identities respectively;
  none, including zombies, survived cleanup.
- **All 14 deliberate failures verified**, transcript
  `/tmp/noctiforge-e2e4-committed-failures.log`; results
  `/tmp/nix-shell.6yQPib/noctiforge-qualification-failures-2j25wwyc/`.
  Actual Cargo exit 101: 6.06s; missing guest after successful build: 16.55s;
  readiness exhaustion/escalation: 36.04s; real HTTP 504: 35.46s; curl exit 28:
  40.43s. These fault-to-exit measurements include cleanup and satisfy the
  asserted bounds. All other cases had their expected checkout/storage/early
  exit/signal stages and nonzero outcomes.
- **Flake check passed**, including offline subprocess tests; transcript
  `/tmp/noctiforge-e2e4-committed-flake-check.log`. The unchanged app derivation
  is `/nix/store/0x1bih47f84qzyi3s11w8fbflzhhjnf0-noctiforge-e2e.drv`.
- A separate post-shell evidence audit passed for the two successes and all 14
  failures: **42 unchanged selected-source snapshot pairs**, readable retained
  logs, all writable state removed, all recorded owned process groups absent,
  and **414 observed descendant identities absent**. Audit script/transcript:
  `/tmp/noctiforge-e2e4-evidence-audit.py` and
  `/tmp/noctiforge-e2e4-evidence-audit.log`.

Only this evidence document was amended after those committed-checkout runs;
runner, flake, lock and test bytes remained unchanged. The runner, `flake.nix`
and `flake.lock` also remain byte-for-byte unchanged from the required #4 base.

## Limits and nonclaims

The tested selections are SDK `7a619e182b667028414122d115623c96b0296d65`,
Core `ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93`, and HTTP
`7577b9e8340101521750fc9ae48f4d980a389416`. SDK and HTTP keep their Cargo-locked
protocol `b69ed5fae38673b8f3da31a2f52372862a85d373`. Unsupported Core coverage
retains `609bf409f2a125524088e6c8a1a4a57660557932` from the existing regression.
No claim is made about every possible historical incompatibility.

Process observations require normal Linux `/proc` visibility and sample the
actual builds/services, not arbitrary malicious daemonization. Nix daemon-owned
immutable-store builds/cache activity is not a run-owned service stack. SIGKILL
of the runner, host crash, inaccessible process namespaces and adversarial
selected build scripts are not made cleanup-safe by these tests. The upstream
address-only listener interface still leaves a short port release-to-bind race;
contention remains a diagnosed failure. Evidence under `/tmp` is host-local.

This does not implement manual GitHub Actions (#5), close any issue, merge into
integration, or complete Core release #23. Rollout/rollback, offline cache,
multi-worker and separate local CLI invocation coverage remain out of scope.
