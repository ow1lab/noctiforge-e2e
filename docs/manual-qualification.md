# Manual exact-commit qualification (#5)

[Spec #1](https://github.com/ow1lab/noctiforge-e2e/issues/1) defines the real
CLI-publication → HTTP → scheduler → one worker acceptance seam. The
[workflow](../.github/workflows/qualify.yml) is only an entry point to the existing
Nix app, not another orchestrator. Local usage, input meanings, result contents
and stage deadlines are in the [README](../README.md).

## Operating requirements

- Local: x86-64 Linux, Nix with `nix-command` and `flakes`, a reachable store/daemon,
  outbound HTTPS access to GitHub/dependency caches, and space/time for Core's
  Wasmtime build and a fresh SDK guest. The example command explicitly enables
  Nix's experimental features; there is no separate Rust/Python/devenv install.
- GitHub: Actions enabled and permission to dispatch on `ow1lab/noctiforge-e2e`.
  GitHub requires a `workflow_dispatch` workflow to exist on the **default
  branch** before it can be manually dispatched, even with `--ref` targeting a
  feature branch. Pushing a new workflow only to a feature branch need not
  register it. Do not change the default branch merely to bypass this gate.
- Select the E2E ref deliberately. Each input must be a full 40-hex Git commit in
  its named upstream repository; branches, tags, shortened SHAs, artifact
  manifest digests and blob digests are not accepted. Inputs have no defaults.
  The app records the exact requested value and verifies the resolved checkout.
  The runtime Core SHA is independent of SDK/HTTP embedded Cargo protocol pins.
- Select trusted commits: upstream build scripts execute code. The workflow has
  only `contents: read`, does not persist checkout credentials, adds no secrets
  or write tokens, and pins its three setup/retention actions to full commits.
  This is not containment of malicious guest builds or build scripts.

## Dispatch and inspect

Use the README's `gh workflow run qualify.yml --ref <e2e-ref> ...` command or the
Actions UI. Then locate **your ref and run ID** (a successful dispatch request is
not a successful qualification):

```sh
gh run list --repo ow1lab/noctiforge-e2e --workflow qualify.yml --event workflow_dispatch
gh run watch <run-id> --repo ow1lab/noctiforge-e2e --exit-status
gh run download <run-id> --repo ow1lab/noctiforge-e2e \
  --name qualification-<run-id>-<attempt> --dir ./downloaded-results
```

In the downloaded `qualification/result.json`, inspect `status`, `failed_stage`
and `error` on failure; all three `revisions` entries' `requested` and `resolved`
commits; embedded dependencies; the passed `http-invoke` stage; invocation status
and cleanup. Compare `logs/http-invoke.body` with the literal expected
`{"msg":"Hello NoctiForge"}` (no newline). Per-command stdout/stderr and the four
service logs are retained alongside it; service state and source checkouts are
intentionally disposable. An invalid SHA fails before any checkout/service and
still retains a result report. Missing workflow inputs are rejected by GitHub.

The `always()` upload keeps the same results on command failure and success,
with a 14-day retention period. Fetch evidence before expiration. Provisioning
or evaluation can fail before results exist; in that case the upload warns and
the Actions job log is the evidence. A hard job timeout, force cancellation,
runner loss or upload outage may prevent artifact creation. The outer command
limit allows normal cleanup/upload before the whole-job limit; neither extends
the app's own build/readiness/request deadlines.

## Troubleshooting without compatibility repair

| Symptom/stage | Inspect and next action |
| --- | --- |
| Workflow absent, dispatch HTTP 404/422 | Check default-branch registration, selected E2E ref, Actions enablement and dispatch permissions. A branch push is not a manual run. Keep remote verification pending rather than changing default branch or adding an automatic trigger. |
| Nix setup/evaluation or no result artifact | Read Actions setup/command logs; check daemon access, flakes support, network/cache access, disk and runner limits. Retry infrastructure failures explicitly; do not claim qualification succeeded. |
| `validate-inputs` | Read the component's requested value. Supply full 40-hex Git commits for **all three** projects, not artifact digests or ref names. Values are never evaluated as shell commands. |
| `checkout-sdk`, `checkout-core`, `checkout-http` | Read fetch stderr. Confirm the commit exists and is fetchable from the named public repository. No fallback revision is used. |
| `build-core`, `build-sdk`, `build-http`, missing guest | Read that command's stdout/stderr and source snapshots. Check upstream committed build/lock support, cache/network, available disk/time. The fresh SDK `echo.wasm` is required. Do not unlock dependencies, substitute WAT/prebuilt WASM, or patch source. |
| `core-storage-option` | Selected Core lacks `--storage-path`; select an explicitly approved storage-capable Core revision. Never use global CLI storage. |
| readiness/registration or early service exit | Read `artifact`, `scheduler`, `worker`, `http` stderr and stage error. Port contention, unsupported public options and registration failures are real failures, not listening-socket success. |
| `http-invoke` | Read curl stderr, status/body/headers and correlated HTTP/scheduler/worker logs. HTTP 200 **and exact response bytes** are required. Protocol/ABI mismatch is not repaired by rewriting embedded protocol pins. |
| interruption, command timeout, cleanup | Read `error`, process exit records and `cleanup`. SIGINT/SIGTERM attempt bounded termination/reaping; SIGKILL/host crash cannot. Preserve evidence and investigate; do not silently ignore the failed exit. |
| Existing local results directory | Choose a new `--results-dir`; the app refuses to overwrite evidence. |

## Test seams and commands

Fast checks parse the public workflow definition, checking the sole manual
trigger, required string inputs, x86-64 runner, read-only permissions, pinned
minimal steps, literal same-app command with quoted environment inputs, bounded
execution, failure propagation and unconditional diagnostics retention:

```sh
nix flake check --no-update-lock-file
nix develop --no-update-lock-file --command python3 -m unittest discover -s tests -v
```

Slow verification executes the **literal workflow run script**, with Bash's
Actions fail-fast settings, against the real Nix app:

```sh
nix develop --no-update-lock-file --command python3 tests/manual_workflow.py
```

It first passes shell substitution/quotes/metacharacters/newlines as input data,
checking exact recorded values, no shell execution, nonzero exit and retained
failure diagnostics. It then builds the real SDK, uses real Core publication and
the real HTTP stack, checks exact requested/resolved revisions, HTTP 200 and
payload, unchanged embedded locks/sources, distinct empty-worker storage and
cleanup. It retains console logs and results in a printed unique `/tmp` root.
No fake `nix`, replacement builder or service is used. This local command proof
**does not verify** GitHub provisioning or artifact upload; actual manual Actions
verification is a separate acceptance criterion.

The original repeated-isolation and failure suites remain documented in
[failure qualification](failure-qualification.md). No runner orchestration,
upstream source, protocol pins or flake lock changes are needed for this entry
point. PyYAML is added only to the pinned test/development Python environment.

## Scope

Only manual qualification is supplied. Rollout, rollback, offline-cache checks,
multiple workers, automatic cross-repository triggers, scheduled/PR triggers,
merge gating and release gating are deferred. A separate local CLI invocation
assertion is not this milestone's execution path. No new public service API,
deployment registry, compatibility shim or automatic revision selection is
introduced. Completion does **not** close
[ow1lab/NoctiForge#23](https://github.com/ow1lab/NoctiForge/issues/23).

## Recorded verification (2026-12-29)

Implementation commit tested and pushed: `dfac52eed42d53016f77d27d82cf98fab24cdfb7`
on `feat/5-manual-actions`, based exactly on integration
`8c95cdcf840aac258f99e214e2e7a9f0f734deec`. These are host-local evidence paths,
not published Actions artifacts.

- TDD: `tests/test_manual_workflow.py` first failed because the workflow was
  absent (`/tmp/noctiforge-e2e5-contract-red.log`); it passed after the minimal
  workflow was added (`/tmp/noctiforge-e2e5-contract-green.log`). The later
  same-command assertions and hostile-input/real-run script verified the
  implemented behavior without runner changes.
- `nix flake check --no-update-lock-file`: **pass** at the committed checkout;
  `/tmp/noctiforge-e2e5-flake-check.log`. Six unittest methods pass, including
  the workflow contract and existing malformed-input cases;
  `/tmp/noctiforge-e2e5-unit.log`.
- Pinned Nixpkgs `actionlint` 1.7.12: **pass**, including shell checks;
  `/tmp/noctiforge-e2e5-actionlint.log`.
- `nix develop --no-update-lock-file --command python3 tests/manual_workflow.py`:
  **pass**; `/tmp/noctiforge-e2e5-workflow-command.log`.
  Result root: `/tmp/nix-shell.A40vOP/noctiforge-manual-workflow-85pfbl6o/`.
  `hostile-inputs/results/qualification/result.json` retains all three hostile
  strings byte-for-byte, reports `validate-inputs`, has no started processes,
  and the script returns **1** without executing the injected command.
- `real-qualification/results/qualification/result.json` reports **passed**.
  Requested = resolved SDK `7a619e182b667028414122d115623c96b0296d65`,
  Core `ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93`,
  HTTP `7577b9e8340101521750fc9ae48f4d980a389416`.
  Both embedded protocol revisions remain
  `b69ed5fae38673b8f3da31a2f52372862a85d373`.
  Actual HTTP **200** and exact `{"msg":"Hello NoctiForge"}`;
  manifest `19ca335f4ab4c07faa84bd4a616e5c24d0020e0828b2d73f976cdeb8e1c937d6`.
  All tracked selected sources unchanged, three distinct storage roots,
  initially empty worker cache, all direct children reaped/owned groups absent,
  cleanup complete and disposable state removed. Local console/result evidence
  is also summarized in `/tmp/noctiforge-e2e5-evidence.log`.

### Remote acceptance blocker — no actual manual run passed

The authorized feature-branch push succeeded. GitHub's contents API confirmed
`.github/workflows/qualify.yml` exists at that branch. At **18:47 CET** the
workflow registry returned `total_count: 0`. The exact manual dispatch command
from the README, with `--ref feat/5-manual-actions` and the three full SHAs above,
failed with exit **1**:

```text
HTTP 404: workflow qualify.yml not found on the default branch
```

The branch's `workflow_dispatch` run list was empty. Transcript:
`/tmp/noctiforge-e2e5-remote-verification.log`; push transcript:
`/tmp/noctiforge-e2e5-push.log`.

**Unverified acceptance criterion:** an actual manual GitHub Actions run invokes
this implementation and exposes its revision/results artifact. Neither remote
Nix provisioning, remote resource sufficiency nor actual artifact upload has
been verified. Local execution of the literal script and static retention checks
are not substitutes for that criterion. No run URL or remote artifact exists.

`main` was not changed and no integration/default-branch merge or issue closure
was performed to enable registration. After an independently authorized normal
integration/default-branch registration, a maintainer must dispatch the workflow,
check the job conclusion and download/inspect the recorded revisions and logs
before claiming this final criterion passed.
