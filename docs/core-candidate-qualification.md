# Core candidate qualification (x86-64 only)

Core [#49](https://github.com/ow1lab/NoctiForge/issues/49), under
[#44](https://github.com/ow1lab/NoctiForge/issues/44), consumes this E2E-owned
interface. The existing source qualification mode and manual workflow remain
available unchanged. There is no second orchestrator or release publisher.

## Public input

Transport the original Core #46 CLI directory and #47/#48 service-image
directories to the qualification host. Keep each directory's metadata/checksum
files with its archive. Caller-provided `candidate.json` binds those outputs to
one full Core source SHA and version:

```json
{
  "schema_version": 1,
  "core_sha": "16a3b47cec914540c8703b44029949f9cdeceb6b",
  "version": "0.1.0",
  "cli": {
    "directory": "cli",
    "sha256": "4d25739edb7903207de6bce93d180d6d56d89a4bac26a549ceb11e919cb581a6"
  },
  "images": {
    "artifact": {
      "directory": "artifact",
      "archive_sha256": "f7eb31a097a09d323182b0c3456757ab27737ca25d99d9d1e85145b2432d99cf",
      "manifest_digest": "sha256:68d94191e4e12701db89f243d46e7dbec755e93b497ba8569bc79f0c022a54f7"
    },
    "scheduler": {
      "directory": "scheduler",
      "archive_sha256": "f820ac94ccdc92b8c72345b4a7465115719fedaf1788c2b5ba6bc8bd82cbd48f",
      "manifest_digest": "sha256:13ea26c7f1206c800378a2d64b917d9c0dfacb9be75cd1aeb15907ff2eafc21b"
    },
    "worker": {
      "directory": "worker",
      "archive_sha256": "61a6ec06828a89e23223aaa089c14652cdac40a91078da96fe48678640a5e9db",
      "manifest_digest": "sha256:88bc1a1c3649fe1ba6ac7c40589bbfaf00292583fd513e6e35d2abe7ce7196c8"
    }
  }
}
```

These are concrete local candidate identities, **not qualified releases**.
Directories may be absolute or relative to the descriptor. Each is a local,
already-transported output: no mutable image tag, registry fallback, remote
source build, or automatic artifact selection is accepted. Obtain identity
anchors from the trusted candidate-producing job, not from an untrusted download.
Checksums verify integrity, not publisher authentication or the claimed source
commit's build provenance; the release pipeline owns that provenance binding.

```sh
nix run --no-update-lock-file .# -- \
  --core-candidate ./candidate.json --results-dir ./results/candidate-1
```

Prerequisites are the existing source-mode Nix/network requirements plus native
x86-64 Linux and a **local Docker daemon** accessible over a Unix socket/default
context. Rootless local daemons are allowed only if their private bridge is
host-reachable. Remote daemons, Docker Desktop, emulation and ARM64 full E2E are
not supported. Docker/Skopeo clients are provided by this flake. Docker daemon
access is a hard requirement, not just client installation.

Do **not** pass `--sdk-sha`, `--http-sha`, or `--core-sha` in candidate mode.
`qualify.py` owns the SDK and gateway selections, initially the same exact
SDK/HTTP commits as the documented source qualification. They are fetched,
resolved, locked-built and snapshotted without changing protocol pins or locks.
Core is fetched only for its committed protocol schemas/source evidence, never
built as a replacement. SDK and HTTP builds may compile their own locked Core
library dependencies; none replace the supplied Core runtime outputs.

## Same invocation, exact supplied Core bytes

1. Copy the archives into fresh private state and verify caller checksum/digest
   anchors, CLI `metadata.json`/`SHA256SUMS`, service `candidate.json`, version and
   architecture agreement, OCI manifest/config/layer blob hashes. Keep metadata
   and the descriptor in retained results. Original candidate files are read-only
   inputs and are never rewritten.
2. Extract the entire CLI archive with safe data-only tar extraction. Execute its
   launcher unchanged; require help's isolated-storage flag and `cli <version>`.
   Verify Skopeo's selected OCI manifest before importing those private archives.
   Verify Docker's loaded config identity; run by immutable config ID rather
   than a mutable alias. Never rebuild Core or export replacement OCI bytes.
3. Reuse the existing SDK build, CLI import/push, public artifact retrieval,
   scheduler/Worker registration and exact HTTP assertion stages. The real
   gateway runs on the host; Core images run unprivileged with read-only roots,
   capabilities dropped and health listeners on container loopback. A run-owned
   internal bridge/DNS gives the Worker a reachable advertised endpoint. The
   native Linux host reaches artifact/scheduler over private bridge IPs; no
   wildcard host publication is used. Services remain plaintext/unauthenticated
   on this disposable trusted network.
4. CLI state is host-private. Artifact and Worker each get a **new independent
   `/data` tmpfs**, empty by construction, never a publisher/server cache mount.
   Successful Worker registration alone cannot qualify: the one real HTTP POST
   must return 200 and exactly `{"msg":"Hello NoctiForge"}` from the SDK guest.

## Outcome and lifecycle

Exit 0 and `status: passed` require all stages, source verification **and
cleanup**. Any failure exits nonzero. Core should require matching
`core_candidate` and `verified_candidates`, `coverage: x86_64-linux-sdk-http`, a
nonempty `harness` identity and `result_reference`, and a passed outcome. An
unrelated successful source-mode run cannot qualify a candidate.

`result.json` includes the descriptor's exact Core identities, per-output
verified metadata, harness runner SHA-256, Nix-app harness revision/source NAR
identity, result reference, stage timestamps, extension requested/resolved
commits and embedded Cargo Git dependencies, guest hash, SDK/HTTP outputs,
invocation response, process commands, container names, source snapshots and
cleanup outcome. Direct Python invocation has the runner content identity even
without Nix's revision/NAR envelope. Archive paths in diagnostics are disposable;
retain the original transport artifacts separately for promotion.

`failure_class` is null on success, otherwise `application` or
`environment/dependency`. Missing files/tools, inaccessible Docker, unsupported
host/daemon, checkout acquisition failures and recognized build transport errors
are dependency/environment failures. Identity mismatches, failed application
builds, service exits, wrong responses and unclassified harness failures are
application failures. Raw diagnostics always remain authoritative: dependency
classification uses explicit transport-error diagnostics, not a claim that every
possible infrastructure message is recognizable. **Both classes block promotion.**

Existing 7200-second overall, fetch/build/readiness/HTTP and process-group bounds
apply. OCI import has a 180-second command bound. Private-IP readiness has a
30-second bound with 3-second inspect calls. Cleanup ignores further interruption,
retains container logs/inspection (10 seconds each), terminates owned process
groups, removes only UUID-named owned containers/network/image aliases (15 seconds
per removal), verifies sources and removes private state. Each removal is tried
even if another fails; cleanup failure prevents success. Immutable pre-existing
image content is not pruned. SIGKILL/host loss cannot guarantee cleanup.

## Verification and limits

```sh
nix develop --no-update-lock-file --command python3 -m unittest discover -s tests -v
nix flake check --no-update-lock-file
```

`tests/test_candidates.py` invokes the public subprocess, not internal helpers.
Synthetic OCI/CLI transports and external Git/Nix/Docker/Skopeo/HTTP command
doubles exercise success and failure **contracts only**. They never qualify a
release, real Docker networking, SDK compilation or invocation. Existing slow
real-source acceptance commands remain supporting coverage, not candidate proof.

A genuine local Nix-app candidate attempt used the four concrete identities above
and Core `16a3b47cec914540c8703b44029949f9cdeceb6b`. `nix eval` at that committed
Core revision resolved to the existing #46–48 output directories; no rebuild was
performed. All four candidate identities/blob checks passed. The run failed at
`candidate-environment`, exit 1, `failure_class: environment/dependency`:

```text
permission denied while trying to connect to the docker API at unix:///var/run/docker.sock
```

Diagnostics were retained under
`/tmp/noctiforge-44/evidence-49/local-candidate-run/` with `result.json`, descriptor,
metadata and `logs/docker-{context,info}.*`. Cleanup completed; no services started.
This is genuine blocked-runtime evidence, **not successful qualification**. A new
real candidate run on a Docker-capable x86-64 host is required before promotion.
No ARM64 full E2E, rollout, rollback, offline-cache or multi-Worker coverage is
claimed by this path. This change creates no release/tag/image publication and
does not change the existing source-only manual workflow.
