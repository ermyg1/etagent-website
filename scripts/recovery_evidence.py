"""D04-E offline recovery contract: durable *local* replay and synthetic evidence.

No HTTP, provider mutation, rollback, publication, or production authority.
SQLite persistence is neither tamper-proof nor trusted production storage.
"""

import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile

from scripts import cloudflare_deploy as destination
from scripts import deployment_approval as approval
from scripts import publication_evidence as publication
from scripts import release_artefact

SCHEMA_VERSION = 'd04e-recovery-store/v1'
SUMMARY_VERSION = 'rollback-impact-summary/v1'
RECEIPT_CLASSIFICATION = 'offline-synthetic-publication-evidence/v1'
TRANSITIONS = {
    'attempted': {'accepted', 'failed', 'ambiguous'},
    'accepted': {'completed', 'failed', 'ambiguous'},
    'completed': {'verified', 'verification-failed'},
    'failed': set(), 'ambiguous': {'failed', 'completed'},
    'verification-failed': {'failed'}, 'verified': set(),
}
UNRESOLVED = ('attempted', 'accepted', 'ambiguous', 'completed', 'verification-failed')
DDL = (
    'CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)',
    'CREATE TABLE consumed_requests (request_id TEXT PRIMARY KEY)',
    'CREATE TABLE consumed_approvals (approval_id TEXT PRIMARY KEY)',
    'CREATE TABLE attempts (attempt_id TEXT PRIMARY KEY, request_id TEXT NOT NULL UNIQUE, '
    'approval_id TEXT NOT NULL UNIQUE, source_deployment_id TEXT NOT NULL UNIQUE, '
    'target_deployment_id TEXT NOT NULL, summary_sha256 TEXT NOT NULL, '
    'decision_sha256 TEXT NOT NULL, candidate_sha256 TEXT NOT NULL, '
    'source_receipt_sha256 TEXT NOT NULL, target_receipt_sha256 TEXT NOT NULL, '
    'archive_sha256 TEXT NOT NULL, inventory_sha256 TEXT NOT NULL, '
    'summary_bytes BLOB NOT NULL, decision_bytes BLOB NOT NULL, '
    'source_receipt_bytes BLOB NOT NULL, target_receipt_bytes BLOB NOT NULL, '
    'archive_receipt_bytes BLOB NOT NULL, status TEXT NOT NULL, provider_deployment_id TEXT)',
    'CREATE TABLE events (attempt_id TEXT NOT NULL, seq INTEGER NOT NULL, '
    'state TEXT NOT NULL, provider_deployment_id TEXT, evidence_sha256 TEXT NOT NULL, '
    'evidence_bytes BLOB NOT NULL, prior_hash TEXT NOT NULL, entry_hash TEXT NOT NULL, '
    'PRIMARY KEY (attempt_id, seq))',
)
SCHEMA_HASH = hashlib.sha256(approval._encode(list(DDL))).hexdigest()


def require(test, reason):
    if not test:
        raise ValueError(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def uuid(value):
    return approval._identifier(value)


def hexhash(value):
    require(type(value) is str and re.fullmatch('[a-f0-9]{64}', value) is not None,
            'invalid SHA-256')
    return value


def snapshot(receipt):
    """Bind an independently supplied *synthetic* publication receipt, not a live deployment."""
    require(type(receipt) is dict, 'missing publication receipt')
    require(receipt.get('classification') == RECEIPT_CLASSIFICATION and
            receipt.get('outcome') == 'evidence-matched' and
            receipt.get('fixture_bytes_match') is True and
            receipt.get('reconciliation_required') is False,
            'previous successful synthetic publication evidence required')
    require(receipt.get('provider_outcome_authenticated') is False and
            receipt.get('live_publication_verified') is False and
            receipt.get('publication_authorised') is False and
            receipt.get('publication_performed') is False,
            'unsupported publication claim')
    require(receipt.get('destination') == {
        'account_id': destination.ACCOUNT_ID, 'project': destination.PROJECT,
        'hostname': destination.HOSTNAME}, 'destination substitution')
    deployment_id = uuid(receipt.get('deployment_id'))
    candidate = approval._candidate(receipt.get('candidate'))
    require(hexhash(receipt.get('summary_sha256')) and
            hexhash(receipt.get('decision_sha256')) and
            hexhash(receipt.get('trace_sha256')), 'incomplete publication evidence')
    return {'deployment_id': deployment_id, 'candidate': candidate,
            'receipt_sha256': sha(approval._encode(receipt))}


def verify_archive(archive_path, inventory, candidate):
    """Verify exact recovery ZIP bytes, embedded provenance/inventory and extracted files."""
    candidate = approval._candidate(candidate)
    require(type(inventory) is bytes, 'expected retained inventory bytes')
    publication.expected_public(inventory, candidate)
    archive = Path(archive_path)
    require(not archive.is_symlink() and archive.is_file(), 'missing recovery archive')
    context, artifact_id, archive_sha = release_artefact.candidate({
        'GITHUB_REPOSITORY': candidate['repository'], 'CANDIDATE_COMMIT': candidate['commit'],
        'BUILD_RUN': candidate['run_id'], 'BUILD_ATTEMPT': candidate['run_attempt'],
        'ARTIFACT_ID': candidate['artifact_id'], 'ARTIFACT_DIGEST': candidate['archive_sha256']})
    require(artifact_id == candidate['artifact_id'] and archive_sha == candidate['archive_sha256']
            and all(candidate[key] == context[key] for key in context),
            'recovery provenance differs from retained candidate')
    with tempfile.TemporaryDirectory(prefix='etagent-d04e-') as scratch:
        # The extractor validates exact ZIP digest, archive member bytes, manifest,
        # provenance, canonical inventory and hosting profile; never writes production.
        release_artefact.extract_candidate(archive, Path(scratch) / 'website',
                                          context, archive_sha)
    return {'classification': 'offline-recovery-archive-verification/v1',
            'archive_sha256': candidate['archive_sha256'],
            'inventory_sha256': candidate['inventory_sha256'],
            'candidate_sha256': sha(approval._encode(candidate)),
            'archive_integrity_verified': True,
            'provenance_authenticated': False,
            'recovery_target_available_in_production': False,
            'rollback_authorised': False, 'rollback_performed': False}


def rollback_summary(*, current_receipt, target_receipt, archive_receipt,
                     request_id, created_at, expires_at):
    current, target = snapshot(current_receipt), snapshot(target_receipt)
    require(current['deployment_id'] != target['deployment_id'] and
            current['candidate'] != target['candidate'], 'not a distinct recovery target')
    require(type(archive_receipt) is dict and
            archive_receipt.get('classification') == 'offline-recovery-archive-verification/v1'
            and archive_receipt.get('archive_integrity_verified') is True and
            archive_receipt.get('provenance_authenticated') is False and
            archive_receipt.get('rollback_authorised') is False and
            archive_receipt.get('rollback_performed') is False,
            'archive verification is not established')
    require(archive_receipt.get('archive_sha256') == target['candidate']['archive_sha256']
            and archive_receipt.get('inventory_sha256') == target['candidate']['inventory_sha256']
            and archive_receipt.get('candidate_sha256') == sha(approval._encode(target['candidate'])),
            'recovery archive identity mismatch')
    request_id = uuid(request_id)
    require(approval._timestamp(created_at) < approval._timestamp(expires_at),
            'invalid request lifetime')
    base = approval.impact_summary(target['candidate'], 'rollback',
        created_at=created_at, expires_at=expires_at, request_id=request_id)
    return approval._encode({
        'schema_version': SUMMARY_VERSION,
        'policy_version': approval.POLICY,
        'base_rollback_summary_sha256': sha(base),
        'operation': 'rollback',
        'request_id': request_id,
        'created_at': created_at, 'expires_at': expires_at,
        'destination': {'account_id': destination.ACCOUNT_ID,
                        'project': destination.PROJECT, 'hostname': destination.HOSTNAME},
        'current': current, 'target': target,
        'archive_verification_sha256': sha(approval._encode(archive_receipt)),
        'expected_changes': ['Restore only the exact retained target after separate approval.'],
        'known_risks': ['Stale public content', 'First-publication recovery gap',
                        'Unverified provider outcome or browser behaviour'],
        'recovery_implications': 'No actual provider or public restoration is established.',
    })


def validate_rollback_decision(summary, decision, *, expected_summary, now):
    """Structural check only. Never authenticates identity, authority, or trusted time."""
    require(type(summary) is bytes and summary == expected_summary, 'summary substitution')
    record = approval._read(summary)
    require(record['schema_version'] == SUMMARY_VERSION and
            record['operation'] == 'rollback', 'not a rollback request')
    decision_record = approval._read(decision)
    approval._fields(decision_record, approval.DECISION_FIELDS)
    approval_id = uuid(decision_record['approval_id'])
    require(decision_record['decision'] == 'approve' and
            decision_record['summary_sha256'] == sha(summary),
            'decision does not approve exact rollback summary')
    for field in ('approver_ref', 'authority_ref'):
        require(approval._matches(decision_record[field], r'[A-Za-z0-9][A-Za-z0-9.:_@/-]{0,255}'),
                'invalid identity or authority reference')
    require(approval._timestamp(record['created_at']) <=
            approval._timestamp(decision_record['decided_at']) <=
            approval._timestamp(now) < approval._timestamp(decision_record['expires_at']) <=
            approval._timestamp(record['expires_at']), 'decision not current')
    return approval_id


class RecoveryStore:
    """Local-only SQLite ledger. Explicit creation; existing stores never auto-created."""

    def __init__(self, path):
        self.path = Path(path)

    @classmethod
    def create(cls, path):
        store = cls(path)
        parent = store.path.parent
        require(parent.is_dir() and not parent.is_symlink(), 'invalid state directory')
        fd = os.open(store.path, os.O_CREAT | os.O_EXCL | os.O_RDWR |
                     getattr(os, 'O_NOFOLLOW', 0), 0o600)
        os.close(fd)
        db = store._db(check_schema=False)
        try:
            db.execute('BEGIN IMMEDIATE')
            for sql in DDL:
                db.execute(sql)
            db.execute('INSERT INTO metadata VALUES (?, ?)', ('schema_version', SCHEMA_VERSION))
            db.execute('INSERT INTO metadata VALUES (?, ?)', ('schema_hash', SCHEMA_HASH))
            db.execute('COMMIT')
        finally:
            db.close()
        return store

    def _db(self, check_schema=True):
        path = self.path
        try:
            info = path.lstat()
            require(stat.S_ISREG(info.st_mode) and not (stat.S_IMODE(info.st_mode) & 0o077)
                    and info.st_nlink == 1 and info.st_uid == os.getuid(),
                    'unsafe recovery store permissions')
            # mode=rw deliberately rejects absent files; never auto-initialise.
            from urllib.parse import quote
            uri = 'file:' + quote(str(path.resolve()), safe='/') + '?mode=rw'
            db = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)
            after = path.lstat()
            require((info.st_dev, info.st_ino) == (after.st_dev, after.st_ino),
                    'recovery store replaced during open')
            db.execute('PRAGMA busy_timeout=5000')
            db.execute('PRAGMA synchronous=FULL')
            db.execute('PRAGMA foreign_keys=ON')
            if check_schema:
                require(db.execute('PRAGMA integrity_check').fetchone() == ('ok',),
                        'corrupt recovery store')
                require(dict(db.execute('SELECT key, value FROM metadata')) ==
                        {'schema_version': SCHEMA_VERSION, 'schema_hash': SCHEMA_HASH},
                        'unexpected recovery store version')
                actual = [row[0] for row in db.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]
                require(actual == list(DDL), 'unexpected recovery store schema')
            return db
        except (OSError, sqlite3.Error, ValueError) as error:
            try:
                db.close()
            except (NameError, UnboundLocalError):
                pass
            raise ValueError('recovery store missing, unsafe or invalid') from None

    def start(self, *, attempt_id, summary, decision, request_id, created_at,
              expires_at, now, current_receipt, target_receipt, archive_path, inventory):
        """Recheck ZIP and independent request; atomically consume IDs and persist attempt."""
        attempt_id = uuid(attempt_id)
        current, target = snapshot(current_receipt), snapshot(target_receipt)
        archive_receipt = verify_archive(archive_path, inventory, target['candidate'])
        expected = rollback_summary(current_receipt=current_receipt,
                                    target_receipt=target_receipt,
                                    archive_receipt=archive_receipt,
                                    request_id=request_id, created_at=created_at,
                                    expires_at=expires_at)
        approval_id = validate_rollback_decision(summary, decision,
                                                expected_summary=expected, now=now)
        event_hash = sha(approval._encode({'attempt_id': attempt_id, 'seq': 1,
            'state': 'attempted', 'provider_deployment_id': None,
            'evidence_sha256': sha(summary), 'prior_hash': '0'*64}))
        db = self._db()
        try:
            db.execute('BEGIN IMMEDIATE')
            require(db.execute('SELECT COUNT(*) FROM attempts WHERE status IN (' +
                    ','.join('?' for _ in UNRESOLVED) + ')', UNRESOLVED).fetchone()[0] == 0,
                    'unresolved recovery requires reconciliation')
            db.execute('INSERT INTO consumed_requests VALUES (?)', (request_id,))
            db.execute('INSERT INTO consumed_approvals VALUES (?)', (approval_id,))
            db.execute('INSERT INTO attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (attempt_id, request_id, approval_id, current['deployment_id'],
                 target['deployment_id'], sha(summary), sha(decision),
                 sha(approval._encode(target['candidate'])), current['receipt_sha256'],
                 target['receipt_sha256'], target['candidate']['archive_sha256'],
                 target['candidate']['inventory_sha256'], summary, decision,
                 approval._encode(current_receipt), approval._encode(target_receipt),
                 approval._encode(archive_receipt), 'attempted', None))
            db.execute('INSERT INTO events VALUES (?,?,?,?,?,?,?,?)',
                       (attempt_id, 1, 'attempted', None, sha(summary), summary,
                        '0'*64, event_hash))
            receipt = self._receipt(db, attempt_id)
            db.execute('COMMIT')
            return receipt
        except (ValueError, sqlite3.Error):
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise ValueError('recovery attempt rejected; no retry authorised') from None
        finally:
            db.close()

    def advance(self, *, attempt_id, state, provider_deployment_id, evidence):
        """Record caller-supplied offline outcome evidence; no provider observation is made."""
        uuid(attempt_id)
        require(type(state) is str and state in TRANSITIONS, 'invalid recovery state')
        require(type(evidence) is bytes and 0 < len(evidence) <= 65536,
                'exact retained evidence bytes required')
        record = approval._read(evidence)
        approval._fields(record, {'attempt_id', 'state', 'provider_deployment_id',
                                  'evidence_ref', 'observed_at'})
        require(record['attempt_id'] == attempt_id and record['state'] == state and
                record['provider_deployment_id'] == provider_deployment_id and
                type(record['evidence_ref']) is str and
                re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.:_/-]{0,255}',
                             record['evidence_ref']) is not None,
                'unbound recovery evidence')
        approval._timestamp(record['observed_at'])  # Caller-supplied, untrusted fixture time.
        if provider_deployment_id is not None:
            uuid(provider_deployment_id)
        db = self._db()
        try:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT status, provider_deployment_id FROM attempts '
                             'WHERE attempt_id=?', (attempt_id,)).fetchone()
            require(row is not None and state in TRANSITIONS[row[0]], 'invalid recovery transition')
            previous_id = row[1]
            if state == 'accepted':
                require(previous_id is None and provider_deployment_id is not None,
                        'missing recovery provider identity')
            elif previous_id is not None:
                require(provider_deployment_id == previous_id,
                        'provider deployment substitution')
            else:
                require(provider_deployment_id is None and state in ('failed','ambiguous'),
                        'unexpected provider deployment identity')
            # A 'verified' record requires a distinct verification call, not a state label.
            require(state not in ('verified', 'verification-failed'),
                    'use verify_restoration for public evidence')
            number, previous_hash = db.execute('SELECT seq, entry_hash FROM events '
                'WHERE attempt_id=? ORDER BY seq DESC LIMIT 1', (attempt_id,)).fetchone()
            evidence_sha = sha(evidence)
            new_hash = sha(approval._encode({'attempt_id': attempt_id, 'seq': number+1,
                'state': state, 'provider_deployment_id': provider_deployment_id,
                'evidence_sha256': evidence_sha, 'prior_hash': previous_hash}))
            db.execute('UPDATE attempts SET status=?, provider_deployment_id=? WHERE attempt_id=?',
                       (state, provider_deployment_id, attempt_id))
            db.execute('INSERT INTO events VALUES (?,?,?,?,?,?,?,?)',
                       (attempt_id, number+1, state, provider_deployment_id,
                        evidence_sha, evidence, previous_hash, new_hash))
            receipt = self._receipt(db, attempt_id)
            db.execute('COMMIT')
            return receipt
        except (ValueError, sqlite3.Error):
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise ValueError('invalid recovery evidence; unresolved state preserved') from None
        finally:
            db.close()

    def verify_restoration(self, *, attempt_id, inventory, candidate, observations):
        """Validate *synthetic* public responses for completed recovery only."""
        uuid(attempt_id)
        candidate = approval._candidate(candidate)
        require(type(observations) is list, 'expected synthetic observations')
        expected, manifest = publication.expected_public(inventory, candidate)
        db = self._db()
        try:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT status, provider_deployment_id, candidate_sha256, '
                             'inventory_sha256 FROM attempts WHERE attempt_id=?',
                             (attempt_id,)).fetchone()
            require(row is not None and row[0] == 'completed' and row[1] is not None,
                    'completed recovery is not established')
            require(row[2] == sha(approval._encode(candidate)) and row[3] == sha(inventory),
                    'candidate or inventory substitution')
            seen, matched, total = set(), True, 0
            require(len(observations) <= len(expected), 'unexpected observations')
            for obs in observations:
                publication.fields(obs, ('deployment_id','url','status','body'))
                url, body = obs['url'], obs['body']
                require(type(url) is str and url.startswith(publication.ORIGIN+'/'),
                        'bad recovery observation origin')
                route = url[len(publication.ORIGIN):]
                require(route in expected and route not in seen and
                        obs['deployment_id'] == row[1], 'observation substitution')
                require(type(body) is bytes and len(body) <= publication.MAX_BODY,
                        'invalid public bytes')
                total += len(body)
                require(total <= publication.MAX_TOTAL, 'observation budget exceeded')
                seen.add(route)
                matched = matched and type(obs['status']) is int and obs['status'] == 200
                matched = matched and sha(body) == expected[route]
                if route == '/release-manifest.json':
                    matched = matched and body == manifest
            matched = matched and seen == expected.keys()
            new_state = 'verified' if matched else 'verification-failed'
            number, previous_hash = db.execute('SELECT seq, entry_hash FROM events '
                'WHERE attempt_id=? ORDER BY seq DESC LIMIT 1', (attempt_id,)).fetchone()
            # Canonical evidence contains only digests, never full public response bodies.
            observation_evidence = approval._encode({'attempt_id': attempt_id,
                'provider_deployment_id': row[1], 'observations': sorted(
                (obs['url'], obs['deployment_id'], obs['status'], sha(obs['body']))
                for obs in observations)})
            require(len(observation_evidence) <= publication.MAX_INVENTORY,
                    'recovery observation digest record exceeds limit')
            evidence_digest = sha(observation_evidence)
            new_hash = sha(approval._encode({'attempt_id': attempt_id, 'seq': number+1,
                'state': new_state, 'provider_deployment_id': row[1],
                'evidence_sha256': evidence_digest, 'prior_hash': previous_hash}))
            db.execute('UPDATE attempts SET status=? WHERE attempt_id=?',
                       (new_state, attempt_id))
            db.execute('INSERT INTO events VALUES (?,?,?,?,?,?,?,?)',
                (attempt_id, number+1, new_state, row[1], evidence_digest,
                 observation_evidence, previous_hash, new_hash))
            receipt = self._receipt(db, attempt_id)
            db.execute('COMMIT')
            return receipt
        except (ValueError, sqlite3.Error, TypeError):
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise ValueError('invalid verification evidence; completed state preserved') from None
        finally:
            db.close()

    def receipt(self, attempt_id):
        uuid(attempt_id)
        db = self._db()
        try:
            db.execute('BEGIN')
            return self._receipt(db, attempt_id)
        finally:
            db.close()

    def _receipt(self, db, attempt_id):
        """Read and validate a receipt in the caller's SQLite snapshot."""
        row = db.execute('SELECT request_id, approval_id, source_deployment_id, '
            'target_deployment_id, status, provider_deployment_id, summary_sha256, '
            'decision_sha256, summary_bytes, decision_bytes, source_receipt_bytes, '
            'target_receipt_bytes, archive_receipt_bytes FROM attempts WHERE attempt_id=?',
            (attempt_id,)).fetchone()
        require(row is not None, 'unknown recovery attempt')
        require(sha(row[8]) == row[6] and sha(row[9]) == row[7] and
                sha(row[10]) == db.execute('SELECT source_receipt_sha256 FROM attempts '
                                            'WHERE attempt_id=?', (attempt_id,)).fetchone()[0] and
                sha(row[11]) == db.execute('SELECT target_receipt_sha256 FROM attempts '
                                            'WHERE attempt_id=?', (attempt_id,)).fetchone()[0],
                'stored request evidence differs from digests')
        require(approval._read(row[8])['archive_verification_sha256'] == sha(row[12]),
                'stored archive evidence differs from approved summary')
        entries = db.execute('SELECT seq, state, provider_deployment_id, '
            'evidence_sha256, evidence_bytes, prior_hash, entry_hash FROM events '
            'WHERE attempt_id=? ORDER BY seq', (attempt_id,)).fetchall()
        prior = '0'*64
        for expected_seq, (seq, state, provider_id, evidence_hash, evidence_bytes, previous, entry_hash) in enumerate(entries, 1):
            require(seq == expected_seq and previous == prior and
                    sha(evidence_bytes) == evidence_hash,
                    'broken recovery evidence chain')
            require(sha(approval._encode({'attempt_id': attempt_id,
                'seq': seq, 'state': state, 'provider_deployment_id': provider_id,
                'evidence_sha256': evidence_hash, 'prior_hash': prior})) == entry_hash,
                'recovery evidence hash mismatch')
            prior = entry_hash
        require(entries and entries[0][0] == 1 and entries[-1][1] == row[4],
                'inconsistent recovery evidence')
        return {'classification': 'offline-durable-recovery-receipt/v1',
            'attempt_id': attempt_id, 'request_id': row[0], 'approval_id': row[1],
            'source_deployment_id': row[2], 'target_deployment_id': row[3],
            'outcome': row[4], 'provider_deployment_id': row[5],
            'summary_sha256': row[6], 'decision_sha256': row[7],
            'event_count': len(entries), 'last_event_hash': prior,
            'reconciliation_required': row[4] in UNRESOLVED,
            'automatic_retry_allowed': False, 'rollback_authorised': False,
            'rollback_performed': False, 'provider_outcome_authenticated': False,
            'live_restoration_verified': False, 'human_authority_authenticated': False}


    def unresolved(self):
        db = self._db()
        try:
            db.execute('BEGIN')
            return [self._receipt(db, row[0]) for row in db.execute(
                'SELECT attempt_id FROM attempts WHERE status IN (' +
                ','.join('?' for _ in UNRESOLVED) + ') ORDER BY rowid', UNRESOLVED)]
        finally:
            db.close()
