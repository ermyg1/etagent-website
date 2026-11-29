"""Package or independently compare a retained ZIP with its validated build."""

import argparse
import json
import os
import re
import stat
import zipfile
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
            if path != ".htaccess" and (
                not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", item.name)
                or item.name.endswith(".")
                or re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", key.split(".")[0])
                or re.search(r"(?:^|[-_.])copy(?:[-_.]?\d+)?(?:\.|$)", item.name, re.I)
            ):
                raise ValueError(f"Unsafe build path: {path}")
            if item.is_dir():
                visit(item)
            elif item.is_file():
                files[path] = release.digest(item.read_bytes())
            else:
                raise ValueError(f"Unexpected file type: {path}")

    visit(directory)
    for required in (".htaccess", "index.html", "release-manifest.json"):
        if required not in files:
            raise ValueError(f"Missing required file: {required}")
    return dict(sorted(files.items()))


def evidence(directory, context):
    hashes = inventory(directory)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("create", "verify"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    context = {key: os.environ["GITHUB_" + variable] for key, variable in (
        ("commit", "SHA"), ("repository", "REPOSITORY"), ("event", "EVENT_NAME"),
        ("ref", "REF"), ("run_id", "RUN_ID"), ("run_attempt", "RUN_ATTEMPT"),
        ("workflow_ref", "WORKFLOW_REF"),
    )}
    package(args.mode, args.directory, args.archive, context)


if __name__ == "__main__":
    main()
