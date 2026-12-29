"""Qualify exact SDK/Core/HTTP Git commits through a real SDK-to-HTTP invocation."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
import uuid

INTERRUPTION_SIGNAL = None

REPOSITORIES = {
    "sdk": "https://github.com/ow1lab/noctiforge-sdk-rust.git",
    "core": "https://github.com/ow1lab/NoctiForge.git",
    "http": "https://github.com/ow1lab/noctiforge-http.git",
}


class QualificationError(Exception):
    pass


def interrupted(signum, _frame):
    # Defer raising until the polling boundary, so child creation/registration
    # cannot be interrupted between Popen and ownership bookkeeping.
    global INTERRUPTION_SIGNAL
    INTERRUPTION_SIGNAL = signum


class QualificationRun:
    def __init__(self, args):
        self.results = args.results_dir.resolve()
        # Never overwrite another run's diagnostics.
        self.results.mkdir(parents=True, exist_ok=False)
        (self.results / "logs").mkdir()
        (self.results / "sources").mkdir()
        self.report = {
            "status": "running",
            "revisions": {name: {"requested": sha, "resolved": None, "repository": REPOSITORIES[name]}
                          for name, sha in (("sdk", args.sdk_sha), ("core", args.core_sha),
                                            ("http", args.http_sha))},
            "manifest_digest": None, "stages": [], "processes": [],
            "cleanup": {"complete": False}, "sources_unchanged": None,
        }
        self.current_stage = "validate-inputs"
        self.active = []
        self.services = []
        self.state = None
        self.snapshots = {}
        self.deadline = time.monotonic() + 7200
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("CARGO_", "RUST", "DEVENV_", "NOCTIFORGE_"))}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_TERMINAL_PROMPT="0")
        self.save()
        print(f"Results: {self.results}", file=sys.stderr, flush=True)

    def save(self):
        temporary = self.results / "result.json.tmp"
        temporary.write_text(json.dumps(self.report, indent=2) + "\n")
        temporary.replace(self.results / "result.json")

    @contextmanager
    def stage(self, name):
        self.current_stage = name
        item = {"name": name, "status": "running", "started": time.time()}
        self.report["stages"].append(item)
        print(f"[{name}]", file=sys.stderr, flush=True)
        self.save()
        try:
            self.check_services()
            yield
            item["status"] = "passed"
        except BaseException as error:
            item.update(status="failed", error=str(error))
            raise
        finally:
            item["finished"] = time.time()
            self.save()

    def check_services(self):
        if INTERRUPTION_SIGNAL is not None:
            raise QualificationError(f"interrupted by signal {INTERRUPTION_SIGNAL}")
        if time.monotonic() >= self.deadline:
            raise QualificationError("overall 7200-second deadline exceeded")
        for process, record in self.services:
            if process.poll() is not None:
                raise QualificationError(
                    f"{record['name']} exited early ({process.returncode}); see logs/{record['name']}.stderr")

    def spawn(self, name, command, cwd=None):
        stdout = self.results / "logs" / f"{name}.stdout"
        stderr = self.results / "logs" / f"{name}.stderr"
        with stdout.open("wb") as out, stderr.open("wb") as err:
            process = subprocess.Popen([str(arg) for arg in command], cwd=cwd,
                                       env=self.env, stdin=subprocess.DEVNULL,
                                       stdout=out, stderr=err, start_new_session=True)
        record = {"name": name, "pid": process.pid, "command": [str(arg) for arg in command],
                  "cwd": str(cwd) if cwd else None, "returncode": None}
        entry = (process, record)
        self.active.append(entry)
        self.report["processes"].append(record)
        self.save()
        return entry

    @staticmethod
    def signal_group(process, signum):
        try:
            os.killpg(process.pid, signum)
        except ProcessLookupError:
            pass

    def stop(self, entry):
        process, record = entry
        self.signal_group(process, signal.SIGTERM)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.signal_group(process, signal.SIGKILL)
            process.wait(timeout=5)
        # A shell can exit before its descendants. Escalate its entire owned group.
        self.signal_group(process, signal.SIGKILL)
        record["returncode"] = process.returncode
        self.active.remove(entry)

    def command(self, name, command, cwd=None, timeout=60, allow_failure=False):
        entry = self.spawn(name, command, cwd)
        process, record = entry
        end = min(self.deadline, time.monotonic() + timeout)
        try:
            while process.poll() is None:
                self.check_services()
                if time.monotonic() >= end:
                    raise QualificationError(f"{name} exceeded its {timeout}-second deadline")
                time.sleep(0.1)
            record["returncode"] = process.returncode
            if process.returncode != 0 and not allow_failure:
                raise QualificationError(
                    f"{name} exited {process.returncode}; see logs/{name}.stderr")
            return (self.results / "logs" / f"{name}.stdout").read_bytes(), process.returncode
        finally:
            self.stop(entry)

    def checkout(self, name):
        path = self.state / name
        path.mkdir()
        revision = self.report["revisions"][name]
        with self.stage(f"checkout-{name}"):
            self.command(f"{name}-init", ["git", "init", "--quiet", str(path)])
            self.command(f"{name}-fetch", ["git", "fetch", "--depth", "1", revision["repository"],
                                          revision["requested"]], cwd=path, timeout=180)
            self.command(f"{name}-checkout", ["git", "checkout", "--detach", "FETCH_HEAD"], cwd=path)
            output, _ = self.command(f"{name}-revision", ["git", "rev-parse", "HEAD"], cwd=path)
            resolved = output.decode().strip()
            revision["resolved"] = resolved
            if resolved != revision["requested"].lower():
                raise QualificationError(f"{name}: checked-out commit differs from requested commit")
            files, _ = self.command(f"{name}-tracked-files", ["git", "ls-files", "-z"], cwd=path)
            tracked = [os.fsdecode(file) for file in files.split(b"\0") if file]
            self.snapshots[name] = (path, tracked, self.hash_sources(path, tracked))
            (self.results / "sources" / f"{name}-before.json").write_text(
                json.dumps(self.snapshots[name][2], indent=2) + "\n")
            lock = tomllib.loads((path / "Cargo.lock").read_text())
            revision["embedded_git_dependencies"] = [
                {"package": package["name"], "source": package["source"]}
                for package in lock.get("package", [])
                if package.get("source", "").startswith("git+")]
        return path

    @staticmethod
    def hash_sources(path, tracked):
        return {name: hashlib.sha256(
            os.fsencode(os.readlink(path / name)) if (path / name).is_symlink()
            else (path / name).read_bytes()).hexdigest() for name in tracked}

    def verify_sources(self):
        unchanged = True
        for name, (path, tracked, before) in self.snapshots.items():
            after = self.hash_sources(path, tracked)
            (self.results / "sources" / f"{name}-after.json").write_text(
                json.dumps(after, indent=2) + "\n")
            unchanged = unchanged and before == after
        self.report["sources_unchanged"] = unchanged
        if not unchanged:
            raise QualificationError("selected tracked sources/manifests/locks changed; see sources/*.json")

    def grpc(self, core, endpoint, digest):
        return ["grpcurl", "-plaintext", "-max-time", "2", "-import-path", core / "proto",
                "-proto", "artifact/v0/artifact.proto", "-d", json.dumps({"digest": digest}),
                endpoint, "noctiforge.artifact.v0.ArtifactService/GetManifest"]

    @staticmethod
    def loopback_endpoint():
        # Upstream accepts an address, not an inherited listener. Contention during
        # this short release-to-bind gap fails startup; it never changes revisions.
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            return f"127.0.0.1:{reservation.getsockname()[1]}"

    def wait_for_log(self, name, message):
        end = min(self.deadline, time.monotonic() + 30)
        while True:
            self.check_services()
            if message in (self.results / "logs" / f"{name}.stderr").read_text(errors="replace"):
                return
            if time.monotonic() >= end:
                raise QualificationError(f"{name} not ready within 30 seconds; see logs/{name}.stderr")
            time.sleep(0.1)

    def qualify(self):
        with self.stage("validate-inputs"):
            for name, revision in self.report["revisions"].items():
                if not re.fullmatch(r"[0-9a-fA-F]{40}", revision["requested"]):
                    raise QualificationError(f"{name} must be a full 40-character Git commit SHA")
        self.state = Path(tempfile.mkdtemp(prefix="noctiforge-e2e-"))
        self.report["state_dir"] = str(self.state)
        self.env["CARGO_HOME"] = str(self.state / "cargo-home")
        sdk = self.checkout("sdk")
        core = self.checkout("core")
        http = self.checkout("http")
        with self.stage("build-core"):
            output, _ = self.command("build-core", [
                "nix", "build", "--no-update-lock-file", "--no-link", "--print-out-paths",
                f"{core}#noctiforge-cli", f"{core}#noctiforge-artifact",
                f"{core}#noctiforge-scheduler", f"{core}#noctiforge-worker"], timeout=3600)
            paths = [Path(line) for line in output.decode().splitlines() if line.startswith("/nix/store/")]
            binaries = {}
            for name in ("noctiforge", "noctiforge-artifact", "noctiforge-scheduler",
                         "noctiforge-worker"):
                matches = [path / "bin" / name for path in paths if (path / "bin" / name).is_file()]
                if len(matches) != 1:
                    raise QualificationError(f"Core build did not produce exactly one installed {name}")
                binaries[name] = matches[0]
            self.report["core_outputs"] = [str(path) for path in paths]
        cli = binaries["noctiforge"]
        with self.stage("core-storage-option"):
            help_output, _ = self.command("core-help", [cli, "--help"])
            if b"--storage-path" not in help_output:
                raise QualificationError(
                    "selected Core lacks required --storage-path; select a commit implementing Core #36; "
                    "will not patch it or use global storage")
        with self.stage("build-sdk"):
            self.command("build-sdk", ["devenv", "--no-tui", "shell", "--", "cargo", "build",
                                       "--locked", "--workspace", "--target", "wasm32-wasip1"],
                         cwd=sdk, timeout=3600)
            guest = sdk / "target/wasm32-wasip1/debug/echo.wasm"
            if not guest.is_file() or guest.stat().st_size == 0:
                raise QualificationError("SDK build succeeded without target/wasm32-wasip1/debug/echo.wasm")
            self.report["guest"] = {"sha256": hashlib.sha256(guest.read_bytes()).hexdigest(),
                                    "bytes": guest.stat().st_size}
        with self.stage("build-http"):
            output, _ = self.command("build-http", [
                "nix", "build", "--no-update-lock-file", "--no-link", "--print-out-paths",
                f"{http}#default"], timeout=3600)
            paths = [Path(line) for line in output.decode().splitlines() if line.startswith("/nix/store/")]
            matches = [path / "bin/noctiforge-http" for path in paths
                       if (path / "bin/noctiforge-http").is_file()]
            if len(matches) != 1:
                raise QualificationError("HTTP build did not produce exactly one installed noctiforge-http")
            adapter = matches[0]
            self.report["http_outputs"] = [str(path) for path in paths]
        with self.stage("artifact-start"):
            cli_state = self.state / "cli-storage"
            artifact_state = self.state / "artifact-storage"
            cli_state.mkdir()
            artifact_state.mkdir()
            endpoint = self.loopback_endpoint()
            self.report["artifact_endpoint"] = f"http://{endpoint}"
            service = self.spawn("artifact", [binaries["noctiforge-artifact"], "--listen", endpoint,
                                               "--storage-path", artifact_state])
            self.services.append(service)
        with self.stage("artifact-ready"):
            end = min(self.deadline, time.monotonic() + 30)
            attempt = 0
            while True:
                self.check_services()
                attempt += 1
                name = f"artifact-ready-{attempt}"
                _, code = self.command(name, self.grpc(core, endpoint, "0" * 64), timeout=3,
                                       allow_failure=True)
                self.check_services()
                error = (self.results / "logs" / f"{name}.stderr").read_text()
                if code != 0 and "Code: NotFound" in error:
                    break
                if time.monotonic() >= end:
                    raise QualificationError("artifact service not ready within 30 seconds; see readiness logs")
                time.sleep(0.1)
        with self.stage("import"):
            output, _ = self.command("import", [cli, "--storage-path", cli_state, "import", guest])
            if not re.fullmatch(rb"[0-9a-f]{64}\n", output):
                raise QualificationError("CLI import did not return exactly one manifest digest")
            digest = output.decode().strip()
        with self.stage("publish"):
            output, _ = self.command("publish", [cli, "--storage-path", cli_state, "push", digest,
                                                "--remote", f"http://{endpoint}"])
            if output != (digest + "\n").encode():
                raise QualificationError("CLI push did not confirm the imported manifest digest")
        with self.stage("read-published-manifest"):
            output, _ = self.command("read-published-manifest", self.grpc(core, endpoint, digest))
            if not json.loads(output).get("content"):
                raise QualificationError("published manifest not available through artifact service")
        with self.stage("scheduler-start"):
            scheduler_endpoint = self.loopback_endpoint()
            self.report["scheduler_endpoint"] = f"http://{scheduler_endpoint}"
            self.services.append(self.spawn("scheduler", [
                binaries["noctiforge-scheduler"], "--listen", scheduler_endpoint,
                "--invocation-timeout-seconds", "30", "--shutdown-timeout-seconds", "2"]))
        with self.stage("scheduler-ready"):
            self.wait_for_log("scheduler", "Scheduler server listening")
        with self.stage("worker-start"):
            worker_state = self.state / "worker-storage"
            worker_state.mkdir()
            self.report["storage"] = {"cli": str(cli_state), "artifact": str(artifact_state),
                                      "worker": str(worker_state)}
            self.report["worker_cache_initially_empty"] = not any(worker_state.iterdir())
            if not self.report["worker_cache_initially_empty"]:
                raise QualificationError("worker cache is not empty before startup")
            worker_endpoint = self.loopback_endpoint()
            self.report["worker_endpoint"] = f"http://{worker_endpoint}"
            self.services.append(self.spawn("worker", [
                binaries["noctiforge-worker"], "--listen", worker_endpoint,
                "--storage-path", worker_state, "--remote", f"http://{endpoint}",
                "--scheduler-endpoint", f"http://{scheduler_endpoint}", "--worker-id", "e2e-worker",
                "--advertise-endpoint", f"http://{worker_endpoint}", "--max-concurrency", "1",
                "--shutdown-timeout-seconds", "2"]))
        with self.stage("worker-registered"):
            # A listening worker alone is insufficient. This existing diagnostic follows
            # a successful public RegisterWorker RPC; the HTTP assertion proves execution.
            self.wait_for_log("worker", "Worker registered with scheduler")
        with self.stage("http-start"):
            http_endpoint = self.loopback_endpoint()
            config = self.results / "adapter.toml"
            config.write_text(
                f'listen = "{http_endpoint}"\n'
                f'scheduler_endpoint = "http://{scheduler_endpoint}"\n'
                'max_body_bytes = 1048576\nrequest_timeout_ms = 30000\n\n'
                '[[routes]]\nmethod = "POST"\npath = "/invoke"\n'
                f'artifact = "sha256:{digest}"\n')
            self.services.append(self.spawn("http", [adapter, "--config", config]))
        with self.stage("http-ready"):
            self.wait_for_log("http", f"listening on {http_endpoint}")
        with self.stage("http-invoke"):
            request = '{"name":"NoctiForge"}'
            expected = b'{"msg":"Hello NoctiForge"}'
            body_path = self.results / "logs/http-invoke.body"
            self.report["invocation"] = {"url": f"http://{http_endpoint}/invoke",
                                          "request_utf8": request,
                                          "expected_utf8": expected.decode(), "status": None}
            output, _ = self.command("http-invoke", [
                "curl", "--disable", "--silent", "--show-error", "--noproxy", "*", "--connect-timeout", "2",
                "--max-time", "35", "--request", "POST", "--header", "Content-Type: application/json",
                "--data-binary", request, "--output", body_path,
                "--dump-header", self.results / "logs/http-invoke.headers",
                "--write-out", "%{http_code}", self.report["invocation"]["url"]], timeout=36)
            body = body_path.read_bytes()
            self.report["invocation"].update(status=int(output), response_utf8=body.decode(errors="replace"))
            if output != b"200" or body != expected:
                raise QualificationError(
                    "HTTP invocation did not return status 200 and exact SDK echo payload; "
                    "see logs/http-invoke.{stdout,body,headers} and service logs")
        with self.stage("verify-sources"):
            self.verify_sources()
        self.check_services()
        self.report["manifest_digest"] = digest

    def cleanup(self):
        errors = []
        for entry in list(reversed(self.active)):
            try:
                self.stop(entry)
            except Exception as error:
                errors.append(str(error))
        # Keep lock/source evidence even when a build fails or is interrupted.
        try:
            if self.snapshots:
                self.verify_sources()
        except Exception as error:
            errors.append(str(error))
        if self.state:
            try:
                shutil.rmtree(self.state)
            except Exception as error:
                errors.append(str(error))
        self.report["cleanup"] = {"complete": not errors, "errors": errors}
        if errors:
            raise QualificationError("cleanup failed: " + "; ".join(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-sha", required=True, help="full SDK Git commit SHA")
    parser.add_argument("--core-sha", required=True, help="full Core Git commit SHA")
    parser.add_argument("--http-sha", required=True, help="full HTTP Git commit SHA")
    parser.add_argument("--results-dir", type=Path,
                        default=Path("results") / str(uuid.uuid4()),
                        help="new retained diagnostic directory (must not already exist)")
    args = parser.parse_args()
    try:
        run = QualificationRun(args)
    except OSError as error:
        print(f"Cannot create results directory: {error}", file=sys.stderr)
        return 1
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, interrupted)
    try:
        run.qualify()
        run.check_services()
        run.report["status"] = "passed"
    except Exception as error:
        run.report.update(status="failed", failed_stage=run.current_stage, error=str(error))
        print(f"FAIL [{run.current_stage}]: {error}", file=sys.stderr)
    finally:
        # Once interrupted, additional signals must not interrupt termination/reaping.
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, signal.SIG_IGN)
        try:
            run.cleanup()
        except Exception as error:
            run.report.update(status="failed", failed_stage="cleanup", error=str(error))
            print(f"FAIL [cleanup]: {error}", file=sys.stderr)
        run.save()
    if run.report["status"] == "passed":
        print(f"Qualified SDK-to-HTTP invocation; published manifest: {run.report['manifest_digest']}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
