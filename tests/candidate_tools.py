"""External command doubles modeled on Git/Nix/Docker/CLI public output shapes.

These synthetic commands exercise harness contracts only, never qualify Core.
"""

import json
from pathlib import Path
import sys


TOOL = r'''
import json, os, pathlib, signal, sys, time
args = sys.argv[1:]
name = pathlib.Path(sys.argv[0]).name
root = pathlib.Path(os.environ["CONTRACT_ROOT"])
fault = os.environ.get("CONTRACT_FAULT", "")
if name == "git":
    if args[0] == "checkout":
        pathlib.Path("Cargo.lock").write_text('version = 3\n')
    elif args[0] == "fetch":
        pathlib.Path(".selected").write_text(args[-1])
    elif args[0] == "rev-parse":
        print(pathlib.Path(".selected").read_text())
    elif args[0] == "ls-files":
        sys.stdout.write("Cargo.lock\0")
elif name == "nix":
    if fault == "dependency-unavailable":
        print("error: unable to download 'https://cache.nixos.org/example': Could not resolve host", file=sys.stderr)
        sys.exit(1)
    assert "noctiforge-cli" not in " ".join(args), "Core must not be rebuilt"
    print(root / "http-output")
elif name == "devenv":
    guest = pathlib.Path("target/wasm32-wasip1/debug/echo.wasm")
    guest.parent.mkdir(parents=True)
    guest.write_bytes(b"synthetic guest, not qualification")
elif name == "skopeo":
    if args[:2] == ["inspect", "--raw"]:
        if fault == "wrong-selected-manifest":
            print('{"config":{"digest":"sha256:' + 'f' * 64 + '"}}')
        else:
            archive = pathlib.Path(args[2].removeprefix("oci-archive:"))
            print((root / archive.parent.name.removesuffix("-candidate") / "manifest.json").read_text(), end="")
    else:
        assert args[:2] == ["--insecure-policy", "copy"]
        assert args[2].startswith("oci-archive:")
elif name == "docker":
    if fault == "cleanup-failure" and args[:2] == ["rm", "--force"]:
        print("container removal failed", file=sys.stderr)
        sys.exit(1)
    if args[:2] == ["context", "inspect"]:
        print("unix:///var/run/docker.sock")
    elif args[0] == "info":
        print("linux/amd64")
    elif args[:2] == ["network", "create"]:
        print("synthetic-network-id")
    elif args[:2] == ["image", "inspect"]:
        print(os.environ["CONTRACT_CONFIG_DIGEST"])
    elif args[0] == "inspect":
        network = args[-1].rsplit("-", 1)[0]
        print(json.dumps([{"NetworkSettings": {"Networks": {network: {"IPAddress": "127.0.0.1"}}}}]))
    elif args[0] == "run":
        if fault == "service-exit":
            sys.exit(7)
        print("Scheduler server listening\nWorker registered with scheduler", file=sys.stderr, flush=True)
        time.sleep(120)
    elif args[0] not in ("logs", "rm", "image", "network"):
        raise AssertionError(args)
elif name == "grpcurl":
    if '"digest": "' + '0' * 64 in " ".join(args):
        print("Code: NotFound", file=sys.stderr)
        sys.exit(5)
    print('{"content":"e30="}')
elif name == "curl":
    pathlib.Path(args[args.index("--output") + 1]).write_bytes(
        b'wrong' if fault == "bad-response" else b'{"msg":"Hello NoctiForge"}')
    pathlib.Path(args[args.index("--dump-header") + 1]).write_text("HTTP/1.1 200 OK\n")
    sys.stdout.write("200")
elif name == "noctiforge-http":
    config = pathlib.Path(args[args.index("--config") + 1]).read_text()
    endpoint = config.split('"')[1]
    print("listening on " + endpoint, file=sys.stderr, flush=True)
    time.sleep(120)
else:
    raise AssertionError(name)
'''


def install_tools(root, candidate):
    tools = root / "tools"
    tools.mkdir()
    source = tools / "contract-tool"
    source.write_text(f"#!{sys.executable}\n" + TOOL)
    source.chmod(0o755)
    for name in ("git", "nix", "devenv", "skopeo", "docker", "grpcurl", "curl"):
        (tools / name).symlink_to(source)
    output = root / "http-output/bin"
    output.mkdir(parents=True)
    (output / "noctiforge-http").symlink_to(source)
    metadata = json.loads((root / "artifact/candidate.json").read_text())
    return {"CONTRACT_ROOT": str(root), "CONTRACT_CONFIG_DIGEST": metadata["configDigest"],
            "PATH": str(tools)}
