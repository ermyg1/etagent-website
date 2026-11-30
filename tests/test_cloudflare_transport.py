import hashlib
import http.client
import io
import json
import os
import ssl
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

from scripts import cloudflare_deploy as contract
from scripts import cloudflare_transport as transport


def envelope(result):
    return json.dumps(dict(success=True, errors=[], result=result)).encode()


def reply(body=b"", status=200, headers=None):
    fields = headers if headers is not None else {"Content-Length": str(len(body))}
    head = "".join(f"{key}: {value}\r\n" for key, value in fields.items())
    return f"HTTP/1.1 {status} Test\r\n{head}\r\n".encode() + body


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.account = dict(id=contract.ACCOUNT_ID, name=contract.ACCOUNT_NAME)
        self.project = dict(name=contract.PROJECT, subdomain=contract.HOSTNAME,
                            source=None, domains=[contract.HOSTNAME])
        self.credential = "offline-fixture-token"
        self.replies = []
        self.connections = []
        self.failure = None

        def offline_connect(connection):
            self.connections.append(connection)
            if self.failure:
                raise self.failure
            sock = MagicMock()
            sock.makefile.return_value = io.BytesIO(self.replies.pop(0))
            connection.sock = sock
            self.sent.append(sock.sendall)

        self.sent = []
        mock_connect = patch.object(http.client.HTTPSConnection, "connect", offline_connect)
        mock_connect.start()
        self.addCleanup(mock_connect.stop)
        proxy = patch.dict(os.environ, {"https_proxy": "http://proxy.invalid:8123"})
        proxy.start()
        self.addCleanup(proxy.stop)

    def verify(self):
        return transport.verify_destination(repository=contract.REPOSITORY,
                                            ref=contract.REF,
                                            bearer_credential=self.credential)

    def good_replies(self):
        return [reply(envelope(self.account)), reply(envelope(self.project))]

    def rejected(self):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            with self.assertRaises(transport.VerificationError) as caught:
                self.verify()
        error = caught.exception
        self.assertIsNone(error.__context__)
        self.assertIsNone(error.__cause__)
        self.assertEqual(output.getvalue(), "")
        for sensitive in (self.credential, "Authorization", "provider-private"):
            self.assertNotIn(sensitive, str(error))
        return str(error)

    def test_authenticated_gets_and_receipt(self):
        self.replies = self.good_replies()
        receipt = self.verify()
        self.assertTrue(receipt["live_destination_verified"])
        self.assertTrue(receipt["contract_match"])
        for flag in ("publication_authorised", "publication_performed"):
            self.assertIs(receipt[flag], False)
        self.assertEqual(len(self.connections), 2)
        for i, (key, endpoint, result) in enumerate((
                ("account_observation", contract.ACCOUNT_URL, self.account),
                ("project_observation", contract.PROJECT_URL, self.project))):
            connection = self.connections[i]
            self.assertEqual(connection.host, urlsplit(endpoint).hostname)
            self.assertEqual(connection.port, 443)
            self.assertTrue(connection._context.check_hostname)
            self.assertEqual(connection._context.verify_mode, ssl.CERT_REQUIRED)
            self.assertGreater(connection.timeout, 0)
            self.assertLessEqual(connection.timeout, transport.REQUEST_TIMEOUT_SECONDS)
            wire = self.sent[i].call_args.args[0].decode().split("\r\n")
            self.assertEqual(wire[0], f"GET {urlsplit(endpoint).path} HTTP/1.1")
            self.assertIn("Authorization: Bearer " + self.credential, wire)
            observation = receipt[key]
            self.assertEqual(observation["endpoint"], endpoint)
            self.assertEqual(observation["status"], 200)
            self.assertEqual(observation["sha256"], hashlib.sha256(envelope(result)).hexdigest())
            self.assertEqual(datetime.fromisoformat(observation["observed_at"]).utcoffset(),
                             timedelta(0))
        serialized = json.dumps(receipt)
        self.assertNotIn(self.credential, serialized)
        self.assertNotIn("Authorization", serialized)
        self.rejected()  # A subsequent invocation must obtain new responses.
        self.assertEqual(len(self.connections), 3)

    def test_substituted_request_endpoint_is_rejected_before_open(self):
        opener = MagicMock()
        for endpoint in (contract.PROJECT_URL + "/", contract.ACCOUNT_URL + "?q=1",
                         contract.ACCOUNT_URL.replace("api.cloudflare.com", "other.invalid")):
            with self.subTest(endpoint=endpoint), self.assertRaisesRegex(
                    transport.VerificationError, "unexpected request endpoint"):
                transport._observe(opener, endpoint, self.credential, float("inf"))
        opener.open.assert_not_called()

    def test_substituted_response_url(self):
        for observed in (contract.PROJECT_URL, contract.ACCOUNT_URL + "?different"):
            with self.subTest(observed=observed), patch.object(
                    http.client.HTTPResponse, "geturl", return_value=observed):
                self.replies = self.good_replies()
                self.assertIn("endpoint", self.rejected())
                self.assertEqual(len(self.replies), 1)

    def test_substituted_account(self):
        self.account["id"] = "other"
        self.replies = self.good_replies()
        self.assertIn("contract", self.rejected())

    def test_redirects_and_other_statuses(self):
        for status in (301, 302, 303, 307, 308, 201, 401, 403, 404, 429, 500):
            with self.subTest(status=status):
                self.replies = [reply(b"provider-private", status,
                                      {"Location": "https://other.invalid/"})]
                self.connections.clear()
                self.assertIn("status", self.rejected())
                self.assertEqual(len(self.connections), 1)

    def test_tls_connection_and_timeout_errors_are_redacted(self):
        for kind in (ssl.SSLCertVerificationError, ConnectionError, TimeoutError):
            with self.subTest(kind=kind):
                self.failure = kind("Authorization: Bearer " + self.credential)
                self.assertIn("transport", self.rejected())

    def test_credential_header_injection(self):
        self.credential += "\r\nX-Other: provider-private"
        self.rejected()
        self.assertEqual(self.connections, [])

    def test_response_bounds_and_framing(self):
        oversized = b"x" * (contract.MAX_RESPONSE_BYTES + 1)
        for data in (reply(oversized, headers={}), reply(oversized),
                     reply(b"{}", headers={"Content-Length": "20"}),
                     reply(b"{}", headers={"Content-Length": "-1"}),
                     reply(headers={"Content-Length": "0", "Transfer-Encoding": "chunked"})):
            self.replies = [data]
            with self.subTest(size=len(data)):
                self.rejected()

    def test_invalid_json_is_redacted(self):
        self.replies = [reply(b"provider-private"), reply(envelope(self.project))]
        self.assertIn("contract", self.rejected())

    def test_stale_during_io_or_after_validation(self):
        for moments in ([0, 0, 15], [0, 0, 1, 1, 2, 15]):
            with self.subTest(moments=moments), patch.object(
                    transport.time, "monotonic", side_effect=moments):
                self.replies = self.good_replies()
                self.assertIn("expired", self.rejected())

    def test_unexpected_source_and_domains(self):
        for change in (dict(source={"type": "github"}), dict(domains=["example.org"])):
            with self.subTest(change=change):
                self.replies = [reply(envelope(self.account)),
                                reply(envelope(self.project | change))]
                self.assertIn("contract", self.rejected())
