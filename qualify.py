"""Qualify exact Core candidates or SDK/Core/HTTP commits through SDK-to-HTTP invocation."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
import platform
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import uuid

# Extension selections belong here, not in Core release configuration.
CANDIDATE_EXTENSIONS = {
    "sdk": "7a619e182b667028414122d115623c96b0296d65",
    "http": "7577b9e8340101521750fc9ae48f4d980a389416",
}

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
        self.candidate_path = args.core_candidate
        self.candidate = None
        self.containers = []
        self.images = []
        self.network = None
        self.token = "noctiforge-e2e-" + uuid.uuid4().hex
        self.cleaning = False
        self.report.update(
            failure_class=None, result_reference=str(self.results / "result.json"),
            harness={"repository": "https://github.com/ow1lab/noctiforge-e2e",
                     "identity": os.environ.get("NOCTIFORGE_E2E_IDENTITY"),
                     "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
            coverage="x86_64-linux-sdk-http" if self.candidate_path else "exact-source-sdk-http")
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
        end = time.monotonic() + timeout
        if not self.cleaning:
            end = min(self.deadline, end)
        try:
            while process.poll() is None:
                if not self.cleaning:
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

    def validate_candidate(self):
        with self.stage("validate-candidate"):
            self.candidate = json.loads(self.candidate_path.read_text())
            self.report["core_candidate"] = self.candidate
            (self.results / "core-candidate.json").write_bytes(self.candidate_path.read_bytes())
            if self.candidate.get("schema_version") != 1:
                raise QualificationError("candidate schema_version must be 1")
            for name in ("core_sha", "cli", "images"):
                if name not in self.candidate:
                    raise QualificationError(f"candidate missing {name}")
            self.report["revisions"]["core"]["requested"] = self.candidate["core_sha"]

    @staticmethod
    def sha256(path):
        with path.open("rb") as source:
            return hashlib.file_digest(source, "sha256").hexdigest()

    def obtain_candidates(self):
        # Work only from private copies: changing the transport after verification
        # cannot substitute the bytes used by CLI extraction or image import.
        self.candidate_files = {}
        verified = self.report["verified_candidates"] = {}
        with self.stage("verify-candidates"):
            version = self.candidate["version"]
            if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
                raise QualificationError("candidate version must be a release version")
            for service in ("cli", "artifact", "scheduler", "worker"):
                selected = (self.candidate["cli"] if service == "cli"
                            else self.candidate["images"][service])
                directory = (self.candidate_path.resolve().parent / selected["directory"]).resolve()
                private = self.state / (service + "-candidate")
                private.mkdir()
                metadata_name = "metadata.json" if service == "cli" else "candidate.json"
                metadata = json.loads((directory / metadata_name).read_text())
                (self.results / (service + "-metadata.json")).write_text(json.dumps(metadata, indent=2) + "\n")
                archive_name = f"noctiforge-cli-{version}-linux-x86_64.tar.gz" if service == "cli" else "image.tar"
                archive = private / archive_name
                shutil.copyfile(directory / archive_name, archive)
                actual = self.sha256(archive)
                expected = selected["sha256" if service == "cli" else "archive_sha256"]
                if not re.fullmatch(r"[0-9a-f]{64}", expected) or actual != expected:
                    raise QualificationError(f"{service} archive checksum mismatch")
                if service == "cli":
                    if metadata != {"schema_version": 1, "component": "cli", "version": version,
                                    "os": "linux", "architecture": "x86_64", "archive": archive_name,
                                    "sha256": actual}:
                        raise QualificationError("CLI metadata identity/version/platform mismatch")
                    if (directory / "SHA256SUMS").read_text() != f"{actual}  {archive_name}\n":
                        raise QualificationError("CLI SHA256SUMS mismatch")
                else:
                    if any(metadata.get(key) != value for key, value in {
                        "service": service, "version": version, "os": "linux", "architecture": "amd64",
                        "system": "x86_64-linux", "archiveSha256": actual,
                        "manifestDigest": selected["manifest_digest"]}.items()):
                        raise QualificationError(f"{service} metadata identity/version/platform mismatch")
                    manifest = (directory / "manifest.json").read_bytes()
                    digest = "sha256:" + hashlib.sha256(manifest).hexdigest()
                    if digest != selected["manifest_digest"]:
                        raise QualificationError(f"{service} manifest digest mismatch")
                    parsed = json.loads(manifest)
                    if parsed["config"]["digest"] != metadata["configDigest"]:
                        raise QualificationError(f"{service} config digest mismatch")
                    with tarfile.open(archive) as image:
                        for descriptor in [{"digest": digest}, parsed["config"], *parsed["layers"]]:
                            blob_digest = descriptor["digest"]
                            if not re.fullmatch(r"sha256:[0-9a-f]{64}", blob_digest):
                                raise QualificationError(f"{service} invalid OCI digest")
                            source = image.extractfile("blobs/sha256/" + blob_digest[7:])
                            if source is None or "sha256:" + hashlib.file_digest(source, "sha256").hexdigest() != blob_digest:
                                raise QualificationError(f"{service} OCI blob digest mismatch")
                self.candidate_files[service] = archive
                verified[service] = metadata
        with self.stage("candidate-environment"):
            if platform.system() != "Linux" or platform.machine() != "x86_64":
                raise QualificationError("full candidate qualification requires native x86-64 Linux")
            host = self.env.get("DOCKER_HOST", "")
            if (host and not host.startswith("unix:///")) or self.env.get("DOCKER_CONTEXT", "default") != "default":
                raise QualificationError("candidate qualification requires a local Docker Unix socket/default context")
            context, _ = self.command("docker-context", ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
            if not context.strip().startswith(b"unix:///"):
                raise QualificationError("candidate qualification requires a local Docker Unix socket")
            output, _ = self.command("docker-info", ["docker", "info", "--format", "{{.OSType}}/{{.Architecture}}"])
            if output.strip() not in (b"linux/x86_64", b"linux/amd64"):
                raise QualificationError("Docker daemon must be local native x86-64 Linux")

    def load_candidates(self):
        with self.stage("load-candidates"):
            extracted = self.state / "cli-extracted"
            with tarfile.open(self.candidate_files["cli"], "r:gz") as archive:
                archive.extractall(extracted, filter="data")
            cli = extracted / f"noctiforge-cli-{self.candidate['version']}-linux-x86_64/noctiforge"
            if not cli.is_file():
                raise QualificationError("CLI archive missing launcher")
            self.image_refs = {}
            for service in ("artifact", "scheduler", "worker"):
                raw, _ = self.command("selected-manifest-" + service,
                    ["skopeo", "inspect", "--raw", "oci-archive:" + str(self.candidate_files[service])])
                if "sha256:" + hashlib.sha256(raw).hexdigest() != self.candidate["images"][service]["manifest_digest"]:
                    raise QualificationError(f"{service} selected manifest digest mismatch")
                alias = f"localhost/{self.token}-{service}:candidate"
                self.images.append(alias)
                self.command("load-" + service, ["skopeo", "--insecure-policy", "copy",
                             "oci-archive:" + str(self.candidate_files[service]), "docker-daemon:" + alias], timeout=180)
                output, _ = self.command("inspect-" + service, ["docker", "image", "inspect", "--format", "{{.Id}}", alias])
                identity = self.report["verified_candidates"][service]["configDigest"]
                if output.decode().strip() != identity:
                    raise QualificationError(f"loaded {service} config identity mismatch")
                # Run by content ID, never by the mutable import alias.
                self.image_refs[service] = identity
            self.network = self.token
            self.command("network-create", ["docker", "network", "create", "--internal", self.token])
            return cli

    def start_core_service(self, name, flags):
        if not self.candidate_path:
            return self.spawn(name, [self.binaries["noctiforge-" + name], *flags])
        container = self.token + "-" + name
        self.containers.append(container)
        self.report["containers"] = list(self.containers)
        options = ["docker", "run", "--name", container, "--network", self.network,
                   "--network-alias", name, "--read-only", "--user", "65532:65532",
                   "--cap-drop=ALL", "--security-opt=no-new-privileges"]
        if name in ("artifact", "worker"):
            options += ["--tmpfs", "/data:rw,noexec,nosuid,uid=65532,gid=65532,mode=0700,size=128m"]
        health = {"artifact": "51051", "scheduler": "51053", "worker": "51052"}[name]
        return self.spawn(name, [*options, self.image_refs[name], *flags,
                                 "--health-listen", "127.0.0.1:" + health])

    def container_endpoint(self, name, port):
        end = min(self.deadline, time.monotonic() + 30)
        attempt = 0
        while time.monotonic() < end:
            attempt += 1
            output, code = self.command(f"endpoint-{name}-{attempt}",
                ["docker", "inspect", self.token + "-" + name], timeout=3, allow_failure=True)
            if code == 0:
                inspected = json.loads(output)[0]
                address = inspected["NetworkSettings"]["Networks"].get(self.network, {}).get("IPAddress")
                if address:
                    return f"{address}:{port}"
            time.sleep(0.1)
        raise QualificationError(f"{name} private bridge endpoint unavailable within 30 seconds")

    def qualify(self):
        if self.candidate_path:
            self.validate_candidate()
        with self.stage("validate-inputs"):
            for name, revision in self.report["revisions"].items():
                if not re.fullmatch(r"[0-9a-fA-F]{40}", revision["requested"]):
                    raise QualificationError(f"{name} must be a full 40-character Git commit SHA")
        self.state = Path(tempfile.mkdtemp(prefix="noctiforge-e2e-"))
        self.report["state_dir"] = str(self.state)
        self.env["CARGO_HOME"] = str(self.state / "cargo-home")
        if self.candidate_path:
            self.obtain_candidates()
        sdk = self.checkout("sdk")
        core = self.checkout("core")
        http = self.checkout("http")
        binaries = {}
        if self.candidate_path:
            cli = self.load_candidates()
        else:
            with self.stage("build-core"):
                output, _ = self.command("build-core", [
                    "nix", "build", "--no-update-lock-file", "--no-link", "--print-out-paths",
                    f"{core}#noctiforge-cli", f"{core}#noctiforge-artifact",
                    f"{core}#noctiforge-scheduler", f"{core}#noctiforge-worker"], timeout=3600)
                paths = [Path(line) for line in output.decode().splitlines() if line.startswith("/")]
                binaries = {}
                for name in ("noctiforge", "noctiforge-artifact", "noctiforge-scheduler",
                             "noctiforge-worker"):
                    matches = [path / "bin" / name for path in paths if (path / "bin" / name).is_file()]
                    if len(matches) != 1:
                        raise QualificationError(f"Core build did not produce exactly one installed {name}")
                    binaries[name] = matches[0]
                self.report["core_outputs"] = [str(path) for path in paths]
            cli = binaries["noctiforge"]
        self.binaries = binaries
        with self.stage("core-storage-option"):
            help_output, _ = self.command("core-help", [cli, "--help"])
            if b"--storage-path" not in help_output:
                raise QualificationError(
                    "selected Core lacks required --storage-path; select a commit implementing Core #36; "
                    "will not patch it or use global storage")
        if self.candidate_path:
            with self.stage("core-version"):
                output, _ = self.command("core-version", [cli, "--version"])
                if output != f"cli {self.candidate['version']}\n".encode():
                    raise QualificationError("supplied CLI version differs from candidate version")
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
            paths = [Path(line) for line in output.decode().splitlines() if line.startswith("/")]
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
            if not self.candidate_path:
                artifact_state.mkdir()
            endpoint = "0.0.0.0:50051" if self.candidate_path else self.loopback_endpoint()
            service = self.start_core_service("artifact", ["--listen", endpoint,
                "--storage-path", "/data" if self.candidate_path else artifact_state])
            self.services.append(service)
            if self.candidate_path:
                endpoint = self.container_endpoint("artifact", 50051)
            self.report["artifact_endpoint"] = f"http://{endpoint}"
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
            scheduler_endpoint = "0.0.0.0:50053" if self.candidate_path else self.loopback_endpoint()
            self.services.append(self.start_core_service("scheduler", ["--listen", scheduler_endpoint,
                "--invocation-timeout-seconds", "30", "--shutdown-timeout-seconds", "2"]))
            if self.candidate_path:
                scheduler_endpoint = self.container_endpoint("scheduler", 50053)
            self.report["scheduler_endpoint"] = f"http://{scheduler_endpoint}"
        with self.stage("scheduler-ready"):
            self.wait_for_log("scheduler", "Scheduler server listening")
        with self.stage("worker-start"):
            worker_state = self.state / "worker-storage"
            if not self.candidate_path:
                worker_state.mkdir()
            self.report["storage"] = {"cli": str(cli_state), "artifact": str(artifact_state),
                                      "worker": str(worker_state)}
            self.report["worker_cache_initially_empty"] = self.candidate_path is not None or not any(worker_state.iterdir())
            if not self.report["worker_cache_initially_empty"]:
                raise QualificationError("worker cache is not empty before startup")
            worker_endpoint = self.loopback_endpoint()
            self.report["worker_endpoint"] = f"http://{worker_endpoint}"
            if self.candidate_path:
                self.report["storage"].update(artifact=self.token + "-artifact:/data",
                                               worker=self.token + "-worker:/data")
                # New container-private tmpfs is empty by construction and is never
                # shared with the publisher or artifact service.
                self.report["worker_cache_initially_empty"] = True
            self.services.append(self.start_core_service("worker", [
                "--listen", "0.0.0.0:50052" if self.candidate_path else worker_endpoint,
                "--storage-path", "/data" if self.candidate_path else worker_state,
                "--remote", "http://artifact:50051" if self.candidate_path else f"http://{endpoint}",
                "--scheduler-endpoint", "http://scheduler:50053" if self.candidate_path else f"http://{scheduler_endpoint}",
                "--worker-id", "e2e-worker", "--advertise-endpoint",
                "http://worker:50052" if self.candidate_path else f"http://{worker_endpoint}",
                "--max-concurrency", "1", "--shutdown-timeout-seconds", "2"]))
            if self.candidate_path:
                self.report["worker_endpoint"] = "http://worker:50052"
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

    def failure_class(self, error):
        if isinstance(error, (FileNotFoundError, PermissionError)) or self.current_stage.startswith("checkout-") or self.current_stage == "candidate-environment":
            return "environment/dependency"
        # Builds can fail either while realizing dependencies or while compiling
        # the application. Retain the raw log; only recognized transport failures
        # are classified as dependency failures, never converted into skips.
        if self.current_stage.startswith("build-"):
            log = self.results / "logs" / (self.current_stage + ".stderr")
            diagnostic = log.read_text(errors="replace").lower() if log.exists() else ""
            if any(marker in diagnostic for marker in (
                "could not resolve host", "couldn't resolve host", "unable to download",
                "failed to download", "failed to fetch", "cannot connect to daemon",
                "connection refused", "network is unreachable")):
                return "environment/dependency"
        return "application"

    def cleanup(self):
        errors = []
        self.cleaning = True
        # Keep container diagnostics even if attached docker clients exited.
        for container in self.containers:
            for action in ("logs", "inspect"):
                try:
                    self.command("cleanup-" + action + "-" + container,
                                 ["docker", action, container], timeout=10, allow_failure=True)
                except Exception as error:
                    errors.append(str(error))
        for entry in list(reversed(self.active)):
            try:
                self.stop(entry)
            except Exception as error:
                errors.append(str(error))
        resources = [("container", name, ["docker", "rm", "--force", name]) for name in reversed(self.containers)]
        if self.network:
            resources.append(("network", self.network, ["docker", "network", "rm", self.network]))
        resources += [("image", name, ["docker", "image", "rm", name]) for name in self.images]
        for kind, name, command in resources:
            try:
                log_name = "cleanup-remove-" + kind + "-" + str(len(self.report["processes"]))
                _, code = self.command(log_name, command, timeout=15, allow_failure=True)
                error_text = (self.results / "logs" / (log_name + ".stderr")).read_text()
                if code and not any(message in error_text for message in ("No such container", "No such image", "No such network")):
                    raise QualificationError(f"cannot remove owned {kind} {name}: {error_text}")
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
    parser.add_argument("--sdk-sha", help="full SDK Git commit SHA")
    core_input = parser.add_mutually_exclusive_group(required=True)
    core_input.add_argument("--core-sha", help="full Core Git commit SHA")
    core_input.add_argument("--core-candidate", type=Path, help="exact Core candidate descriptor JSON")
    parser.add_argument("--http-sha", help="full HTTP Git commit SHA")
    parser.add_argument("--results-dir", type=Path,
                        default=Path("results") / str(uuid.uuid4()),
                        help="new retained diagnostic directory (must not already exist)")
    args = parser.parse_args()
    if args.core_candidate:
        if args.sdk_sha is not None or args.http_sha is not None:
            parser.error("candidate mode uses E2E-owned SDK/HTTP selections; omit --sdk-sha/--http-sha")
        args.sdk_sha = CANDIDATE_EXTENSIONS["sdk"]
        args.http_sha = CANDIDATE_EXTENSIONS["http"]
    elif args.sdk_sha is None or args.http_sha is None:
        parser.error("source mode requires --sdk-sha and --http-sha")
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
        run.report.update(status="failed", failed_stage=run.current_stage, error=str(error),
                          failure_class=run.failure_class(error))
        print(f"FAIL [{run.current_stage}]: {error}", file=sys.stderr)
    finally:
        # Once interrupted, additional signals must not interrupt termination/reaping.
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, signal.SIG_IGN)
        try:
            run.cleanup()
        except Exception as error:
            run.report.update(status="failed", failed_stage="cleanup", error=str(error),
                              failure_class=run.failure_class(error))
            print(f"FAIL [cleanup]: {error}", file=sys.stderr)
        run.save()
    if run.report["status"] == "passed":
        print(f"Qualified SDK-to-HTTP invocation; published manifest: {run.report['manifest_digest']}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
