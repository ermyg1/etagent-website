"""Offline Impact Summary and structural decision contract for D04-C."""

from datetime import datetime, timezone
import hashlib
import json
import re
from threading import Lock
from typing import Protocol
from uuid import UUID, uuid4

from scripts import cloudflare_deploy as destination
from scripts import release_artefact

POLICY = "PRSG-S05-D-D04-C/v1"
CANDIDATE_FIELDS = {
    "repository", "commit", "workflow_ref", "event", "ref", "run_id", "run_attempt",
    "artifact_id", "archive_sha256", "inventory_sha256", "hosting_profile",
}
DECISION_FIELDS = {
    "approval_id", "summary_sha256", "decision", "approver_ref", "authority_ref",
    "decided_at", "expires_at",
}
# These are hypothetical consequences for the exact candidate and destination.
CONSEQUENCES = {
    "publication": (
        "The selected build would replace the content served by the Pages project.",
        "Visitors to the Pages hostname could receive the selected build.",
        "Incorrect content or routing could affect public pages and assets.",
    ),
    "rollback": (
        "The Pages project would revert to the selected recovery candidate.",
        "Visitors to the Pages hostname could receive an earlier version.",
        "Recovery could restore stale content or reintroduce a previous fault.",
    ),
}


def _fields(value, names):
    if type(value) is not dict or value.keys() != names:
        raise ValueError("Missing or unexpected record fields")


def _matches(value, pattern):
    return type(value) is str and re.fullmatch(pattern, value, re.ASCII) is not None


def _identifier(value):
    if type(value) is not str:
        raise ValueError("Expected UUIDv4 identifier")
    parsed = UUID(value)
    if parsed.version != 4 or str(parsed) != value:
        raise ValueError("Expected canonical UUIDv4 identifier")
    return value


def _timestamp(value):
    if not _matches(value, r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"):
        raise ValueError("Expected UTC timestamp with whole seconds")
    return datetime.fromisoformat(value[:-1]).replace(tzinfo=timezone.utc)


def _candidate(value):
    _fields(value, CANDIDATE_FIELDS)
    record = value.copy()
    if any(type(v) is not str for v in record.values()):
        raise ValueError("Expected string candidate fields")
    context, _, _ = release_artefact.candidate({
        "GITHUB_REPOSITORY": record["repository"], "CANDIDATE_COMMIT": record["commit"],
        "BUILD_RUN": record["run_id"], "BUILD_ATTEMPT": record["run_attempt"],
        "ARTIFACT_ID": record["artifact_id"], "ARTIFACT_DIGEST": record["archive_sha256"],
    })
    if (record["repository"] != destination.REPOSITORY
            or any(record[k] != v for k, v in context.items())
            or not _matches(record["inventory_sha256"], "[a-f0-9]{64}")
            or record["hosting_profile"] != "cloudflare-pages-v1"):
        raise ValueError("Unexpected candidate identity or hosting profile")
    return record


def _encode(record):
    return json.dumps(record, ensure_ascii=True, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def _read(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= 65536:
        raise ValueError("Expected canonical JSON bytes")
    record = json.loads(raw.decode("ascii"), object_pairs_hook=destination.unique_object,
                        parse_constant=destination.invalid_constant)
    if type(record) is not dict or _encode(record) != raw:
        raise ValueError("Expected canonical JSON object")
    return record


def impact_summary(candidate, operation, *, created_at, expires_at, request_id=None):
    """Issue immutable canonical bytes. Supply the same inputs to reproduce them."""
    if type(operation) is not str or operation not in CONSEQUENCES:
        raise ValueError("Unknown operation")
    if _timestamp(created_at) >= _timestamp(expires_at):
        raise ValueError("Invalid request lifetime")
    changes, availability, risks = CONSEQUENCES[operation]
    return _encode({
        "schema_version": "impact-summary/v1", "policy_version": POLICY,
        "request_id": _identifier(str(uuid4()) if request_id is None else request_id),
        "created_at": created_at, "expires_at": expires_at,
        "candidate": _candidate(candidate), "operation": operation,
        "destination": {"account_id": destination.ACCOUNT_ID, "project": destination.PROJECT,
                        "hostname": destination.HOSTNAME},
        "expected_changes": changes, "public_availability": availability, "known_risks": risks,
        "unresolved_prerequisites": [
            "Authenticate candidate provenance and verify fresh destination observations.",
            "Authenticate the human decision and consume it in durable replay state.",
            "Verify recovery readiness and obtain separate readiness and migration authority.",
        ],
        "recovery_implications": "A durable recovery candidate and tested rollback procedure remain unresolved.",
    })


class ReplayState(Protocol):
    def consume(self, approval_id: str, request_id: str) -> None:
        """Atomically reserve both unused IDs or raise ValueError without reserving either."""
        ...


class MemoryReplayState:
    """Single shared instance, process-local lifetime."""

    def __init__(self):
        self._approvals = set()
        self._requests = set()
        self._lock = Lock()

    def consume(self, approval_id, request_id):
        with self._lock:
            if approval_id in self._approvals or request_id in self._requests:
                raise ValueError("Previously consumed approval or request")
            self._approvals.add(approval_id)
            self._requests.add(request_id)


def validate_decision(summary, decision, *, candidate, operation, request_id,
                      created_at, expires_at, now, replay_state: ReplayState):
    """Validate against independently retained request inputs; no authority is established."""
    _read(summary)
    expected = impact_summary(candidate, operation, created_at=created_at,
                              expires_at=expires_at, request_id=_identifier(request_id))
    if summary != expected:
        raise ValueError("Impact Summary differs from expected request")
    approval = _read(decision)
    _fields(approval, DECISION_FIELDS)
    approval_id = _identifier(approval["approval_id"])
    digest = hashlib.sha256(summary).hexdigest()
    if approval["decision"] != "approve" or approval["summary_sha256"] != digest:
        raise ValueError("Missing affirmative decision for this summary")
    for field in ("approver_ref", "authority_ref"):
        if not _matches(approval[field], r"[A-Za-z0-9][A-Za-z0-9.:_@/-]{0,255}"):
            raise ValueError("Invalid identity or authority reference")
    if not (_timestamp(created_at) <= _timestamp(approval["decided_at"])
            <= _timestamp(now) < _timestamp(approval["expires_at"])
            <= _timestamp(expires_at)):
        raise ValueError("Decision outside request or approval lifetime")
    replay_state.consume(approval_id, request_id)
    return {
        "classification": "offline-structural-decision", "structural_contract_valid": True,
        "summary_sha256": digest, "approval_id": approval_id, "request_id": request_id,
        "candidate_provenance_authenticated": False, "human_authority_authenticated": False,
        "publication_authorised": False, "publication_performed": False, "rollback_performed": False,
    }
