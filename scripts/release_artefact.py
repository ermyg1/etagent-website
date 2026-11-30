"""Package or independently compare a retained ZIP with its validated build."""

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from scripts import release


def encoded(value):
    return (json.dumps(value, indent=2) + "\n").encode()


def classification(event, ref):
    if event == "push" and ref == "refs/heads/main":
        return "release-candidate"
    if event == "pull_request" and re.fullmatch(r"refs/pull/[1-9][0-9]*/merge", ref):
        return "pr-validation"
    raise ValueError("Unexpected release build event or ref")


def validate_component(name, path):
    key = name.lower()
    if path != ".htaccess" and (
        not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", name)
        or name.endswith(".")
        or re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", key.split(".")[0])
        or re.search(r"(?:^|[-_.])copy(?:[-_.]?\d+)?(?:\.|$)", name, re.I)
    ):
        raise ValueError(f"Unsafe build path: {path}")


def inventory(directory):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Expected a regular build directory")
    files = {}

    def visit(parent):
        seen = set()
        for item in parent.iterdir():
            path = item.relative_to(directory).as_posix()
            if item.is_symlink():
                raise ValueError(f"Symlink in build: {path}")
            key = item.name.lower()
            if key in seen:
                raise ValueError(f"Case-insensitive filename collision: {path}")
            seen.add(key)
            validate_component(item.name, path)
            if item.is_dir():
                visit(item)
            elif item.is_file():
                files[path] = release.digest(item.read_bytes())
            else:
                raise ValueError(f"Unexpected file type: {path}")

    visit(directory)
    release.hosting_profile(files)
    for required in ("index.html", "release-manifest.json"):
        if required not in files:
            raise ValueError(f"Missing required file: {required}")
    return dict(sorted(files.items()))


def evidence(directory, context):
    hashes = inventory(directory)
    if release.hosting_profile(hashes) != "cloudflare-pages-v1":
        raise ValueError("New builds require the Pages hosting profile")
    public = Path(__file__).resolve().parents[1] / "public"
    for item in public.rglob("*"):
        if item.is_symlink():
            raise ValueError(f"Symlink in public source: {item}")
        if item.is_file():
            path = item.relative_to(public).as_posix()
            if hashes.get(path) != release.digest(item.read_bytes()):
                raise ValueError(f"Missing or changed public file: {path}")
    manifest = release.build_manifest(directory, context["commit"])
    if (directory / "release-manifest.json").read_bytes() != encoded(manifest):
        raise ValueError("Public release manifest differs from validated build")
    inventory_bytes = encoded({"sha256": hashes})
    provenance = {
        **context,
        "classification": classification(context["event"], context["ref"]),
        "inventory_sha256": release.digest(inventory_bytes),
    }
    return hashes, {"metadata/inventory.json": inventory_bytes,
                    "metadata/provenance.json": encoded(provenance)}


def package(mode, directory, archive, context):
    if archive.is_symlink() or directory.resolve() in archive.resolve().parents:
        raise ValueError("Archive must be outside the build directory")
    hashes, metadata = evidence(directory, context)
    members = {"website/" + path: digest for path, digest in hashes.items()}
    members.update({path: release.digest(data) for path, data in metadata.items()})
    if mode == "create":
        with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
            for path in hashes:
                bundle.write(directory / path, "website/" + path)
            for path, data in metadata.items():
                bundle.writestr(path, data)
    with zipfile.ZipFile(archive) as bundle:
        if sorted(bundle.namelist()) != sorted(members):
            raise ValueError("Archive inventory mismatch")
        for entry in bundle.infolist():
            kind = stat.S_IFMT(entry.external_attr >> 16)
            if kind not in (0, stat.S_IFREG) or release.digest(bundle.read(entry)) != members[entry.filename]:
                raise ValueError(f"Archive content mismatch: {entry.filename}")


WORKFLOW = ".github/workflows/release-build.yml"
CHUNK = 1024 * 1024
MAX_ARCHIVE = 512 * 1024**2
MAX_TOTAL = 512 * 1024**2
MAX_MEMBER = 64 * 1024**2
MAX_EVIDENCE = 4 * 1024**2
MAX_ENTRIES = 20000
EVIDENCE_NAMES = {"metadata/inventory.json", "metadata/provenance.json",
                  "website/release-manifest.json", "website/index.html"}


def stream_member(bundle, entry, output=None):
    limit = MAX_EVIDENCE if entry.filename in EVIDENCE_NAMES else MAX_MEMBER
    if not 0 <= entry.file_size <= limit:
        raise ValueError("ZIP member exceeds release limits")
    checksum = hashlib.sha256()
    count = 0
    with bundle.open(entry) as source:
        while chunk := source.read(CHUNK):
            count += len(chunk)
            if count > limit or count > entry.file_size:
                raise ValueError("ZIP member exceeds declared size")
            checksum.update(chunk)
            if output is not None:
                output.write(chunk)
    if count != entry.file_size:
        raise ValueError("ZIP member size mismatch")
    return checksum.hexdigest()


def read_evidence(bundle, entry):
    if not 0 <= entry.file_size <= MAX_EVIDENCE:
        raise ValueError("ZIP evidence exceeds release limits")
    with bundle.open(entry) as source:
        data = source.read(MAX_EVIDENCE + 1)
    if len(data) != entry.file_size or len(data) > MAX_EVIDENCE:
        raise ValueError("ZIP evidence size mismatch")
    return data


def candidate(env):
    repo = env["GITHUB_REPOSITORY"]
    commit = env["CANDIDATE_COMMIT"]
    run, attempt, artifact = (env[key] for key in ("BUILD_RUN", "BUILD_ATTEMPT", "ARTIFACT_ID"))
    digest = env["ARTIFACT_DIGEST"]
    if (not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)
            or not re.fullmatch("[a-f0-9]{40}", commit)
            or not re.fullmatch("[a-f0-9]{64}", digest)
            or not all(re.fullmatch("[1-9][0-9]*", n) for n in (run, attempt, artifact))):
        raise ValueError("Invalid release receipt")
    # Preserve the original C03 producer's JSON field order.
    context = dict(commit=commit, repository=repo,
                   event="push", ref="refs/heads/main",
                   run_id=run, run_attempt=attempt,
                   workflow_ref=f"{repo}/{WORKFLOW}@refs/heads/main")
    return context, artifact, digest


def github(path):
    return json.loads(subprocess.check_output(["gh", "api", path]))


def verify_metadata(context, artifact, digest, api=github):
    repo, commit = context["repository"], context["commit"]
    run, attempt = context["run_id"], context["run_attempt"]
    base = f"repos/{repo}/actions"
    workflow = api(f"{base}/workflows/release-build.yml")
    record = api(f"{base}/runs/{run}/attempts/{attempt}")
    if (workflow["path"] != WORKFLOW or record["workflow_id"] != workflow["id"]
            or record["path"] != WORKFLOW or record["id"] != int(run)
            or record["run_attempt"] != int(attempt) or record["event"] != "push"
            or record["head_branch"] != "main" or record["head_sha"] != commit
            or record["repository"]["full_name"] != repo
            or record["head_repository"]["full_name"] != repo
            or record["status"] != "completed" or record["conclusion"] != "success"):
        raise ValueError("Release workflow or run attempt mismatch")
    name = f"release-{commit}-{run}-{attempt}.zip"
    listing = api(f"{base}/runs/{run}/artifacts?name={name}&per_page=2")
    if listing["total_count"] != 1 or len(listing["artifacts"]) != 1:
        raise ValueError("Expected one retained candidate")
    if listing["artifacts"][0]["id"] != int(artifact):
        raise ValueError("Run does not own the selected artefact")
    item = api(f"{base}/artifacts/{artifact}")
    source = item["workflow_run"]
    if (item["id"] != int(artifact) or item["name"] != name or item["expired"] is not False
            or datetime.fromisoformat(item["expires_at"].replace("Z", "+00:00")) <= datetime.now(timezone.utc)
            or item["digest"] != "sha256:" + digest or source["id"] != int(run)
            or source["repository_id"] != record["repository"]["id"]
            or source["head_repository_id"] != record["head_repository"]["id"]
            or source["head_branch"] != "main" or source["head_sha"] != commit):
        raise ValueError("Retained artefact identity, expiration or digest mismatch")


def extract_candidate(archive, destination, context, digest):
    # Hold the same descriptor for hashing, inspection and extraction.
    if archive.is_symlink() or not archive.is_file() or destination.exists() or destination.is_symlink():
        raise ValueError("Expected a regular archive and a fresh destination")
    with archive.open("rb") as raw:
        if os.fstat(raw.fileno()).st_size > MAX_ARCHIVE:
            raise ValueError("Archive exceeds release limits")
        checksum = hashlib.sha256()
        for chunk in iter(lambda: raw.read(1024 * 1024), b""):
            checksum.update(chunk)
        if checksum.hexdigest() != digest:
            raise ValueError("Downloaded ZIP digest mismatch")
        with zipfile.ZipFile(raw) as bundle:
            entries = bundle.infolist()
            if len(entries) > MAX_ENTRIES or sum(e.file_size for e in entries) > MAX_TOTAL:
                raise ValueError("Archive exceeds release limits")
            hashes = {}
            names = {}
            metadata = {"metadata/inventory.json", "metadata/provenance.json"}
            for e in entries:
                name = e.filename
                if (e.orig_filename != name or name in names or e.flag_bits & 1
                        or e.external_attr & (0x10 | 0x400) or stat.S_IFMT(e.external_attr >> 16) not in (0, stat.S_IFREG)
                        or e.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                    raise ValueError("Unsafe ZIP member")
                if not 0 <= e.file_size <= (MAX_EVIDENCE if name in EVIDENCE_NAMES else MAX_MEMBER):
                    raise ValueError("ZIP member exceeds release limits")
                names[name] = e
                if name in metadata:
                    continue
                if not name.startswith("website/"):
                    raise ValueError("Unexpected ZIP member")
                path = name[len("website/"):]
                for component in path.split("/"):
                    validate_component(component, path)
                    if component.lower() in release.DEVELOPMENT_DIRS:
                        raise ValueError("Development path in ZIP")
                if path not in release.HOSTING_CONTROLS and Path(path).suffix.lower() not in release.PUBLIC_SUFFIXES:
                    raise ValueError("Unexpected website file")
                hashes[path] = stream_member(bundle, e)

            # Check every prefix as well as leaves on case-insensitive filesystems.
            prefixes = {}
            for path in hashes:
                parts = path.split("/")
                for i in range(1, len(parts) + 1):
                    prefix = "/".join(parts[:i])
                    if (prefixes.setdefault(prefix.lower(), prefix) != prefix
                            or (i < len(parts) and prefix in hashes)):
                        raise ValueError("Conflicting website paths")
            release.hosting_profile(hashes)
            required = {"release-manifest.json", "index.html"}
            if not required <= hashes.keys() or not metadata <= names.keys():
                raise ValueError("Missing required release content")
            hashes = dict(sorted(hashes.items()))
            inventory_bytes = encoded({"sha256": hashes})
            provenance = {**context, "classification": "release-candidate",
                          "inventory_sha256": release.digest(inventory_bytes)}
            public = {"/" + p: h for p, h in hashes.items() if p not in release.HOSTING_CONTROLS and p != "release-manifest.json"}
            manifest = {"commit": context["commit"], "sha256": public}
            if read_evidence(bundle, names["metadata/inventory.json"]) != inventory_bytes:
                raise ValueError("Release inventory evidence mismatch")
            if read_evidence(bundle, names["metadata/provenance.json"]) != encoded(provenance):
                raise ValueError("Release provenance evidence mismatch")
            if read_evidence(bundle, names["website/release-manifest.json"]) != encoded(manifest):
                raise ValueError("Release manifest evidence mismatch")
            if not release.entry_assets(read_evidence(bundle, names["website/index.html"])) <= public.keys():
                raise ValueError("Release entry asset evidence mismatch")
            with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
                site = Path(temp) / "website"
                for path in hashes:
                    output = site / path
                    output.parent.mkdir(parents=True, exist_ok=True)
                    with output.open("xb") as f:
                        if stream_member(bundle, names["website/" + path], f) != hashes[path]:
                            raise ValueError("Extracted member digest mismatch")
                if destination.exists() or destination.is_symlink():
                    raise ValueError("Expected a fresh destination")
                site.rename(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode in ("create", "verify", "extract"):
        command = modes.add_parser(mode)
        command.add_argument("directory", type=Path)
        command.add_argument("archive", type=Path)
    modes.add_parser("check-receipt")
    args = parser.parse_args()
    if args.mode in ("check-receipt", "extract"):
        context, artifact, digest = candidate(os.environ)
        if args.mode == "check-receipt":
            verify_metadata(context, artifact, digest)
        else:
            extract_candidate(args.archive, args.directory, context, digest)
        return
    context = {key: os.environ["GITHUB_" + variable] for key, variable in (
        ("commit", "SHA"), ("repository", "REPOSITORY"), ("event", "EVENT_NAME"),
        ("ref", "REF"), ("run_id", "RUN_ID"), ("run_attempt", "RUN_ATTEMPT"),
        ("workflow_ref", "WORKFLOW_REF"),
    )}
    package(args.mode, args.directory, args.archive, context)


if __name__ == "__main__":
    main()
