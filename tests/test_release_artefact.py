import hashlib
import json
import shutil
import stat
import unittest
import zipfile
from unittest.mock import patch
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

    def test_build_to_deployment_handoff(self):
        self.context.update(event="push", ref="refs/heads/main",
                            workflow_ref="org/site/.github/workflows/release-build.yml@refs/heads/main")
        self.package("create")
        digest = release.digest(self.archive.read_bytes())
        for job in ("preflight", "production"):
            site = self.site.parent / job
            artefact.extract_candidate(self.archive, site, self.context, digest)
            self.assertEqual(artefact.inventory(site), artefact.inventory(self.site))
            manifest = release.build_manifest(site, self.context["commit"])
            release.verify(manifest, (site / "release-manifest.json").read_bytes(),
                           lambda path: (site / (path.lstrip("/") or "index.html")).read_bytes(), attempts=1)

    def test_c03_producer_to_c04_consumer(self):
        producer = {
            "commit": self.context["commit"],
            "repository": "org/site",
            "event": "push",
            "ref": "refs/heads/main",
            "run_id": "12",
            "run_attempt": "2",
            "workflow_ref": (
                "org/site/.github/workflows/"
                "release-build.yml@refs/heads/main"
            ),
        }

        artefact.package(
            "create", self.site, self.archive, producer
        )

        digest = release.digest(self.archive.read_bytes())

        consumer, _, expected_digest = artefact.candidate({
            "GITHUB_REPOSITORY": "org/site",
            "CANDIDATE_COMMIT": producer["commit"],
            "BUILD_RUN": "12",
            "BUILD_ATTEMPT": "2",
            "ARTIFACT_ID": "456",
            "ARTIFACT_DIGEST": digest,
        })

        self.assertEqual(producer, consumer)
        self.assertEqual(
            artefact.encoded(producer),
            artefact.encoded(consumer),
        )

        destination = self.site.parent / "verified-c03"
        artefact.extract_candidate(
            self.archive, destination, consumer,
            expected_digest
        )

        self.assertEqual(
            artefact.inventory(destination),
            artefact.inventory(self.site),
        )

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
        for name in ("_redirects", "release-manifest.json", "assets/main.js", "index.html", "robots.txt"):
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
        for path in ("website/_redirects", "website/release-manifest.json", "website/assets/main.js",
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
                if name == "website/_redirects":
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


class CandidateTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.zip = self.root / "candidate.zip"
        self.out = self.root / "verified"
        self.env = dict(GITHUB_REPOSITORY="org/site", CANDIDATE_COMMIT="ab" * 20,
                        BUILD_RUN="123", BUILD_ATTEMPT="2", ARTIFACT_ID="456",
                        ARTIFACT_DIGEST="de" * 32)
        self.ctx, self.id, self.digest = artefact.candidate(self.env)
        self.web = {
            ".htaccess": b"config", "assets/main.js": b"js", "assets/main.css": b"css",
            "index.html": b'<script src="/assets/main.js"></script><link rel="stylesheet" href="/assets/main.css">',
        }

    def entries(self):
        hashes = {p: release.digest(b) for p, b in sorted(self.web.items())}
        manifest = {"commit": self.ctx["commit"],
                    "sha256": {"/" + p: h for p, h in hashes.items() if p not in release.HOSTING_CONTROLS}}
        files = {"website/" + p: b for p, b in self.web.items()}
        data = artefact.encoded(manifest)
        files["website/release-manifest.json"] = data
        hashes["release-manifest.json"] = release.digest(data)
        inventory = artefact.encoded({"sha256": dict(sorted(hashes.items()))})
        files["metadata/inventory.json"] = inventory
        files["metadata/provenance.json"] = artefact.encoded({
            **self.ctx, "classification": "release-candidate", "inventory_sha256": release.digest(inventory)})
        return files

    def write(self, files):
        with zipfile.ZipFile(self.zip, "w") as z:
            for path, data in files.items():
                z.writestr(path, data)
        return release.digest(self.zip.read_bytes())

    def extract(self, digest):
        artefact.extract_candidate(self.zip, self.out, self.ctx, digest)

    def test_exact_bytes_and_fresh_destination(self):
        digest = self.write(self.entries())
        with self.assertRaisesRegex(ValueError, "digest"):
            self.extract(self.digest)
        self.assertFalse(self.out.exists())
        self.extract(digest)
        self.assertEqual({p.relative_to(self.out).as_posix(): p.read_bytes()
                          for p in self.out.rglob("*") if p.is_file()},
                         {p[8:]: b for p, b in self.entries().items() if p.startswith("website/")})
        with self.assertRaisesRegex(ValueError, "fresh"):
            self.extract(digest)

    def test_pages_candidate_and_hosting_control_integrity(self):
        del self.web[".htaccess"]
        self.web["_redirects"] = release.PAGES_CONTROL
        files = self.entries()
        for member in ("website/_redirects",):
            changed = dict(files)
            changed[member] += b"changed"
            with self.assertRaises(ValueError):
                self.extract(self.write(changed))
        self.extract(self.write(files))
        self.assertEqual((self.out / "_redirects").read_bytes(), release.PAGES_CONTROL)
        self.assertFalse((self.out / ".htaccess").exists())

    def test_pages_candidate_rejects_invalid_profiles(self):
        original = dict(self.web)
        for controls in ({}, {".htaccess": b"config", "_redirects": release.PAGES_CONTROL},
                         {"_redirects": b"/* /index.html 200"},
                         {"_redirects": release.PAGES_CONTROL, "404.html": b"not found"},
                         {"_redirects": release.PAGES_CONTROL, "assets/_redirects": b"bad"}):
            self.web = {p: b for p, b in original.items() if p != ".htaccess"}
            self.web.update(controls)
            with self.subTest(controls=controls), self.assertRaises(ValueError):
                self.extract(self.write(self.entries()))
            self.assertFalse(self.out.exists())

    def test_streaming_without_zip_read(self):
        self.web["assets/main.js"] = b"x" * 4097
        digest = self.write(self.entries())
        with patch.object(artefact, "CHUNK", 128), patch.object(
                zipfile.ZipFile, "read", side_effect=AssertionError("Unbounded ZIP read")):
            self.extract(digest)
        self.assertEqual((self.out / "assets/main.js").read_bytes(), self.web["assets/main.js"])

    def test_archive_and_member_limits(self):
        self.web["assets/main.js"] = b"x" * 4097
        digest = self.write(self.entries())
        for limit, value in (("MAX_ARCHIVE", 10), ("MAX_TOTAL", 10),
                             ("MAX_ENTRIES", 1), ("MAX_MEMBER", 4096),
                             ("MAX_EVIDENCE", 10)):
            with self.subTest(limit=limit), patch.object(artefact, limit, value):
                with self.assertRaisesRegex(ValueError, "limits"):
                    self.extract(digest)
                self.assertFalse(self.out.exists())

    def test_zip_namespace_and_special_entries(self):
        symlink = zipfile.ZipInfo("website/link.js")
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        for bad in ("website/../escape.js", "/website/escape.js", "website/.env", "website/CON.js",
                    "website/a//x.js", "website/a\\b.js", "website/src/a.js", "website/a.php",
                    "website/ASSETS/x.js", "website/index.html/x.js", "metadata/other", symlink):
            files = self.entries()
            files[bad] = b"bad"
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.extract(self.write(files))
            self.assertFalse(self.out.exists())
        self.write(self.entries())
        with zipfile.ZipFile(self.zip, "a") as z, self.assertWarns(UserWarning):
            z.writestr("website/assets/main.js", b"js")
        with self.assertRaises(ValueError):
            self.extract(release.digest(self.zip.read_bytes()))
        self.assertFalse(self.out.exists())

    def test_every_member_bound_to_evidence(self):
        for member in self.entries():
            for remove in (False, True):
                files = self.entries()
                if remove:
                    del files[member]
                else:
                    files[member] += b" "
                with self.subTest(member=member, remove=remove), self.assertRaises(ValueError):
                    self.extract(self.write(files))
                self.assertFalse(self.out.exists())

    def test_foreign_provenance_with_matching_archive_digest(self):
        for key, value in (("commit", "ef" * 20), ("repository", "fork/site"),
                           ("run_id", "124"), ("run_attempt", "1"), ("workflow_ref", "other"),
                           ("ref", "refs/pull/1/merge"), ("event", "pull_request"),
                           ("classification", "pr-validation"), ("inventory_sha256", "ab" * 32)):
            files = self.entries()
            provenance = json.loads(files["metadata/provenance.json"])
            provenance[key] = value
            files["metadata/provenance.json"] = artefact.encoded(provenance)
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "evidence"):
                self.extract(self.write(files))
            self.assertFalse(self.out.exists())

    def test_valid_manifest_with_missing_entry_bundle(self):
        del self.web["assets/main.js"]
        with self.assertRaises(ValueError):
            self.extract(self.write(self.entries()))
        self.assertFalse(self.out.exists())

    def test_invalid_selector(self):
        for key, value in (("BUILD_RUN", "1/2"), ("BUILD_ATTEMPT", "0"), ("ARTIFACT_ID", "1,2"),
                           ("CANDIDATE_COMMIT", "main"), ("ARTIFACT_DIGEST", "")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                artefact.candidate({**self.env, key: value})

    def records(self):
        repo = dict(full_name="org/site", id=9)
        commit = self.ctx["commit"]
        return [
            dict(path=artefact.WORKFLOW, id=71),
            dict(path=artefact.WORKFLOW, workflow_id=71, id=123, run_attempt=2, event="push",
                 head_branch="main", head_sha=commit, repository=repo.copy(), head_repository=repo.copy(),
                 status="completed", conclusion="success"),
            dict(total_count=1, artifacts=[dict(id=456)]),
            dict(id=456, name=f"release-{commit}-123-2.zip", expired=False,
                 expires_at="2099-01-01T00:00:00Z", digest="sha256:" + self.digest,
                 workflow_run=dict(id=123, repository_id=9, head_repository_id=9,
                                   head_branch="main", head_sha=commit)),
        ]

    def check(self, records):
        base = "repos/org/site/actions"
        name = f"release-{self.ctx['commit']}-123-2.zip"
        api = dict(zip([f"{base}/workflows/release-build.yml", f"{base}/runs/123/attempts/2",
                        f"{base}/runs/123/artifacts?name={name}&per_page=2", f"{base}/artifacts/456"], records))
        artefact.verify_metadata(self.ctx, self.id, self.digest, api.__getitem__)

    def test_run_and_artifact_identity(self):
        self.check(self.records())
        for index, key, value in (
                (0, "path", "other.yml"), (1, "workflow_id", 1), (1, "path", "untrusted.yml"),
                (1, "event", "pull_request"), (1, "head_branch", "other"), (1, "id", 124),
                (1, "run_attempt", 1), (1, "head_sha", "ff" * 20), (1, "status", "in_progress"),
                (1, "conclusion", "failure"), (1, "head_repository", {"full_name": "fork/site"}),
                (2, "total_count", 2), (2, "artifacts", []), (2, "artifacts", [{"id": 2}]),
                (3, "expired", True), (3, "expires_at", "2000-01-01T00:00:00Z"),
                (3, "name", "release.zip"), (3, "id", 1), (3, "digest", "sha256:" + "00" * 32)):
            records = self.records()
            records[index][key] = value
            with self.subTest(index=index, key=key), self.assertRaises(ValueError):
                self.check(records)
        for key in self.records()[3]["workflow_run"]:
            records = self.records()
            records[3]["workflow_run"][key] = "mismatch"
            with self.subTest(source=key), self.assertRaises(ValueError):
                self.check(records)
