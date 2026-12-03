"""Authenticated read-only observations for the frozen D03 destination contract."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import re
import ssl
import time
from urllib.request import HTTPSHandler, OpenerDirector, Request

from scripts import cloudflare_deploy as contract


REQUEST_TIMEOUT_SECONDS = 5
MAX_OPERATION_SECONDS = 15


class VerificationError(ValueError):
    """Fixed diagnostic safe to report to the caller."""


@dataclass
class _Observation:
    endpoint: str
    status: int
    body: bytes = field(repr=False)
    observed_at: str

    def receipt(self):
        return {"endpoint": self.endpoint, "status": self.status,
                "observed_at": self.observed_at,
                "sha256": hashlib.sha256(self.body).hexdigest()}


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise VerificationError("destination observation expired")
    return remaining


def _observe(opener, endpoint, credential, deadline):
    if endpoint not in (contract.ACCOUNT_URL, contract.PROJECT_URL):
        raise VerificationError("unexpected request endpoint")
    request = Request(endpoint, method="GET", headers={
        "Authorization": "Bearer " + credential, "Accept": "application/json",
    })
    timeout = min(REQUEST_TIMEOUT_SECONDS, _remaining(deadline))
    with opener.open(request, timeout=timeout) as response:
        observed_url = response.geturl()
        status = response.status
        if observed_url != endpoint:
            raise VerificationError("unexpected response endpoint")
        if type(status) is not int or status != 200:
            raise VerificationError("unexpected HTTP status")

        lengths = response.headers.get_all("Content-Length", [])
        encodings = response.headers.get_all("Transfer-Encoding", [])
        if encodings and (lengths or encodings != ["chunked"]):
            raise VerificationError("invalid response framing")
        expected = None
        if lengths:
            if len(lengths) != 1 or not re.fullmatch(r"[0-9]+", lengths[0]):
                raise VerificationError("invalid response length")
            expected = int(lengths[0])
            if expected > contract.MAX_RESPONSE_BYTES:
                raise VerificationError("response too large")
        body = response.read(contract.MAX_RESPONSE_BYTES + 1)
        if len(body) > contract.MAX_RESPONSE_BYTES:
            raise VerificationError("response too large")
        if expected is not None and len(body) != expected:
            raise VerificationError("incomplete response")
        observed_at = datetime.now(timezone.utc).isoformat()
    _remaining(deadline)
    return _Observation(observed_url, status, body, observed_at)


def verify_destination(*, repository, ref, bearer_credential):
    """Verify both destinations in this call and return descriptive audit evidence."""
    if type(repository) is not str or type(ref) is not str or (
            repository != contract.REPOSITORY or ref != contract.REF):
        raise VerificationError("unexpected source context")
    if type(bearer_credential) is not str or not re.fullmatch(
            r"[A-Za-z0-9._~+/\-]+=*", bearer_credential):
        raise VerificationError("invalid bearer credential")

    deadline = time.monotonic() + MAX_OPERATION_SECONDS
    try:
        # TLS client mode requires trusted certificates and hostname verification.
        # Construct directly so SSLKEYLOGFILE cannot enable TLS secret logging.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        opener = OpenerDirector()
        # No proxy, redirect, HTTP error-body, or non-HTTPS protocol handlers.
        opener.add_handler(HTTPSHandler(context=context, debuglevel=0))
        account = _observe(opener, contract.ACCOUNT_URL, bearer_credential, deadline)
        project = _observe(opener, contract.PROJECT_URL, bearer_credential, deadline)
        receipt = contract.validate_destination(
            repository=repository, ref=ref,
            account_url=account.endpoint, project_url=project.endpoint,
            account_status=account.status, project_status=project.status,
            account_response=account.body, project_response=project.body)
        receipt.update(classification="authenticated-destination-observation",
                       live_destination_verified=True,
                       account_observation=account.receipt(),
                       project_observation=project.receipt())
        _remaining(deadline)
        return receipt
    except contract.DestinationError:
        message = "destination contract rejected response"
    except VerificationError as error:
        message = str(error)
    except Exception:
        # Library exceptions may embed headers, request URLs or response data.
        message = "destination transport failed"
    # Raise outside the handler so even __context__ cannot expose provider data.
    raise VerificationError(message)
