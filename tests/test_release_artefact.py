import hashlib
import json
import shutil
import stat
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import release, release_artefact as artefact


class ArtefactTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.site = Path(temp.name) / "dist"
        self.archive = Path(temp.name) / "build.zip"
        self.context = dict(event="pull_request", ref="refs/pull/10/merge", commit="ab" * 20,
                            repository="org/site", run_id="12", run_attempt="2", workflow_ref="test")
        shutil.copytree("public", self.site)
        (self.site / "assets").mkdir()
        (self.site / "assets/main.js").write_bytes(b"js")
        (self.site / "assets/main.css").write_bytes(b"css")
        (self.site / "index.html").write_text(
            '<script src="/assets/main.js"></script><link rel="stylesheet" href="/assets/main.css">')
        manifest = release.build_manifest(self.site, self.context["commit"])
        (self.site / "release-manifest.json").write_bytes(artefact.encoded(manifest))

    def package(self, mode):
        artefact.package(mode, self.site, self.archive, self.context)

    def test_verified_zip_layout_and_provenance(self):
        self.package("create")
        self.package("verify")
        with zipfile.ZipFile(self.archive) as bundle:
            data = bundle.read("metadata/inventory.json")
            hashes = json.loads(data)["sha256"]
            self.assertEqual(list(hashes), sorted(hashes))
            expected = {p.relative_to(self.site).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in self.site.rglob("*") if p.is_file()}
            self.assertEqual(hashes, expected)
            self.assertEqual(set(bundle.namelist()), {"website/" + p for p in expected} |
                             {"metadata/inventory.json", "metadata/provenance.json"})
            self.assertEqual(json.loads(bundle.read("metadata/provenance.json")), {
                **self.context, "classification": "pr-validation",
                "inventory_sha256": hashlib.sha256(data).hexdigest(),
            })
        with self.assertRaises(FileExistsError):
            self.package("create")

    def test_candidate_requires_main_push(self):
        self.assertEqual(artefact.classification("push", "refs/heads/main"), "release-candidate")
        for event, ref in (("pull_request", "refs/heads/main"), ("push", "refs/pull/10/merge"),
                           ("push", "refs/heads/feature")):
            with self.subTest(event=event, ref=ref), self.assertRaises(ValueError):
                artefact.classification(event, ref)

    def test_unsafe_paths_and_symlinks(self):
        for name in (".env", "assets/.hidden", ".htaccess 2", "index 2.html", "main-copy.js",
                     "main (1).js", "assets/back\\slash.js", "odd:stream.js", "question?.js", "NUL.js"):
            item = self.site / name
            item.touch()
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.package("create")
            item.unlink()
        for target in (self.site / "assets", self.site / "index.html", self.site / "missing"):
            link = self.site / "link.js"
            link.symlink_to(target)
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.package("create")
            link.unlink()

    def test_missing_files_and_tampered_inputs(self):
        for name in (".htaccess", "release-manifest.json", "assets/main.js", "index.html", "robots.txt"):
            item = self.site / name
            original = item.read_bytes()
            item.unlink()
            with self.subTest(missing=name), self.assertRaises((ValueError, FileNotFoundError)):
                self.package("create")
            item.write_bytes(b"changed")
            with self.subTest(changed=name), self.assertRaises(ValueError):
                self.package("create")
            item.write_bytes(original)

    def test_archive_tampering(self):
        self.package("create")
        with zipfile.ZipFile(self.archive) as bundle:
            files = {p: bundle.read(p) for p in bundle.namelist()}
        for path in ("website/.htaccess", "website/release-manifest.json", "website/assets/main.js",
                     "metadata/inventory.json", "metadata/provenance.json", "../extra"):
            for replacement in ([None, b"changed"] if path in files else [b"extra"]):
                with zipfile.ZipFile(self.archive, "w") as bundle:
                    for name, data in files.items():
                        if name != path:
                            bundle.writestr(name, data)
                    if replacement is not None:
                        bundle.writestr(path, replacement)
                with self.subTest(path=path, replacement=replacement), self.assertRaises(ValueError):
                    self.package("verify")
        with zipfile.ZipFile(self.archive, "w") as bundle:
            for name, data in files.items():
                entry = zipfile.ZipInfo(name)
                if name == "website/.htaccess":
                    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                bundle.writestr(entry, data)
        with self.assertRaises(ValueError):
            self.package("verify")

    def test_duplicate_archive_member(self):
        self.package("create")
        with zipfile.ZipFile(self.archive, "a") as bundle, self.assertWarns(UserWarning):
            bundle.writestr("website/index.html", (self.site / "index.html").read_bytes())
        with self.assertRaisesRegex(ValueError, "inventory mismatch"):
            self.package("verify")
