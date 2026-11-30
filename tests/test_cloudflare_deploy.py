import json
import unittest
from scripts import cloudflare_deploy as cf


def envelope(result):
    return json.dumps({"success": True, "errors": [], "result": result}).encode()


class DestinationTests(unittest.TestCase):
    def setUp(self):
        self.account = {"id": cf.ACCOUNT_ID, "name": cf.ACCOUNT_NAME}
        self.project = {"name": cf.PROJECT, "subdomain": cf.HOSTNAME,
                        "source": None, "domains": [cf.HOSTNAME]}
        self.args = dict(repository=cf.REPOSITORY, ref=cf.REF,
                         account_url=cf.ACCOUNT_URL, project_url=cf.PROJECT_URL,
                         account_status=200, project_status=200)

    def validate(self, **changes):
        args = dict(self.args, account_response=envelope(self.account),
                    project_response=envelope(self.project))
        args.update(changes)
        return cf.validate_destination(**args)

    def test_matching_contract_is_not_publication_or_live_evidence(self):
        receipt = self.validate()
        self.assertTrue(receipt["contract_match"])
        for key in ("live_destination_verified", "publication_authorised",
                    "publication_performed"):
            self.assertIs(receipt[key], False)
        self.assertEqual(receipt, self.validate())

    def test_source_and_endpoint_substitution(self):
        for key, value in (("repository", "other/site"), ("ref", "refs/heads/dev"),
                           ("account_url", cf.ACCOUNT_URL + "/"),
                           ("project_url", cf.PROJECT_URL + "?other=1")):
            with self.subTest(key=key), self.assertRaises(cf.DestinationError):
                self.validate(**{key: value})

    def test_status_failures(self):
        for key in ("account_status", "project_status"):
            for status in (201, 301, 403, 404, 500, "200", 200.0, True, None):
                with self.subTest(key=key, status=status), self.assertRaises(cf.DestinationError):
                    self.validate(**{key: status})

    def test_account_mismatch_or_missing(self):
        for key in self.account:
            for value in (None, "other"):
                account = dict(self.account, **{key: value})
                with self.subTest(key=key, value=value), self.assertRaises(cf.DestinationError):
                    self.validate(account_response=envelope(account))
            account = dict(self.account)
            del account[key]
            with self.assertRaises(cf.DestinationError):
                self.validate(account_response=envelope(account))

    def test_project_mismatch_or_missing(self):
        for key in self.project:
            project = dict(self.project)
            del project[key]
            with self.subTest(key=key), self.assertRaises(cf.DestinationError):
                self.validate(project_response=envelope(project))
        for key, value in (("name", "other"), ("subdomain", cf.HOSTNAME + ".evil"),
                           ("source", {}), ("source", {"type": "github"}),
                           ("source", False), ("domains", None),
                           ("domains", [cf.HOSTNAME, "etagent.io"]),
                           ("domains", [cf.HOSTNAME, cf.HOSTNAME])):
            with self.subTest(key=key, value=value), self.assertRaises(cf.DestinationError):
                self.validate(project_response=envelope(dict(self.project, **{key: value})))

    def test_empty_domains_allowed_before_migration(self):
        self.project["domains"] = []
        self.assertTrue(self.validate()["contract_match"])

    def test_malformed_envelopes(self):
        bad = [b"", b"{", b"\xff", b"[]", b"null", b"{}", "{}",
               b'{"success":true,"success":true,"errors":[],"result":{}}',
               b'{"success":true,"errors":[],"result":{"x":NaN}}',
               b"x" * (cf.MAX_RESPONSE_BYTES + 1)]
        for change in ({"success": 1}, {"success": False}, {"errors": None},
                       {"errors": [{"code": 1}]}, {"result": []}):
            bad.append(json.dumps(dict(success=True, errors=[], result=self.project, **{}) | change).encode())
        for key in ("account_response", "project_response"):
            for raw in bad:
                with self.subTest(key=key, size=len(raw)), self.assertRaises(cf.DestinationError):
                    self.validate(**{key: raw})


if __name__ == "__main__":
    unittest.main()
