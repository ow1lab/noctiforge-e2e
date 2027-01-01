"""Synthetic transport fixtures, NOT executable Core qualification evidence."""

import hashlib
import io
import json
from pathlib import Path
import tarfile


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def candidate_fixture(root):
    cli = root / "cli"
    cli.mkdir()
    name = "noctiforge-cli-0.1.0-linux-x86_64.tar.gz"
    with tarfile.open(cli / name, "w:gz") as archive:
        data = (b"#!/bin/sh\ncase \"$*\" in\n"
                b"*--help*) echo --storage-path;;\n"
                b"*--version*) echo 'cli 0.1.0';;\n"
                b"*import*) printf '%064d\\n' 1;;\n"
                b"*push*) printf '%064d\\n' 1;;\nesac\n")
        member = tarfile.TarInfo(name.removesuffix(".tar.gz") + "/noctiforge")
        member.mode = 0o755
        member.size = len(data)
        archive.addfile(member, io.BytesIO(data))
    digest = checksum(cli / name)
    (cli / "metadata.json").write_text(json.dumps({
        "schema_version": 1, "component": "cli", "version": "0.1.0", "os": "linux",
        "architecture": "x86_64", "archive": name, "sha256": digest}))
    (cli / "SHA256SUMS").write_text(f"{digest}  {name}\n")
    candidate = {"schema_version": 1, "core_sha": "a" * 40, "version": "0.1.0",
                 "cli": {"directory": "cli", "sha256": digest}, "images": {}}
    for service in ("artifact", "scheduler", "worker"):
        directory = root / service
        directory.mkdir()
        config = json.dumps({"architecture": "amd64", "os": "linux", "config": {},
                             "rootfs": {"type": "layers", "diff_ids": []}}).encode()
        config_hash = hashlib.sha256(config).hexdigest()
        manifest = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
                               "config": {"digest": "sha256:" + config_hash, "size": len(config),
                                          "mediaType": "application/vnd.oci.image.config.v1+json"},
                               "layers": []}).encode()
        manifest_hash = hashlib.sha256(manifest).hexdigest()
        with tarfile.open(directory / "image.tar", "w") as archive:
            index = json.dumps({"schemaVersion": 2, "manifests": [{
                "mediaType": "application/vnd.oci.image.manifest.v1+json", "size": len(manifest),
                "digest": "sha256:" + manifest_hash}]}).encode()
            for filename, data in (("blobs/sha256/" + config_hash, config),
                                   ("blobs/sha256/" + manifest_hash, manifest),
                                   ("index.json", index), ("oci-layout", b'{"imageLayoutVersion":"1.0.0"}')):
                member = tarfile.TarInfo(filename)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
        (directory / "manifest.json").write_bytes(manifest)
        metadata = {"service": service, "version": "0.1.0", "system": "x86_64-linux",
                    "os": "linux", "architecture": "amd64", "reference": "localhost/unused:fixture",
                    "manifestDigest": "sha256:" + manifest_hash,
                    "configDigest": "sha256:" + config_hash,
                    "archiveSha256": checksum(directory / "image.tar")}
        (directory / "candidate.json").write_text(json.dumps(metadata))
        candidate["images"][service] = {"directory": service,
            "archive_sha256": metadata["archiveSha256"], "manifest_digest": metadata["manifestDigest"]}
    path = root / "candidate.json"
    path.write_text(json.dumps(candidate))
    return path, candidate
