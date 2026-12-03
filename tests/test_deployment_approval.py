import hashlib
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from scripts import cloudflare_deploy as dest
from scripts import deployment_approval as approval


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.candidate = dict(repository=dest.REPOSITORY, commit='a'*40,
            workflow_ref=dest.REPOSITORY+'/.github/workflows/release-build.yml@refs/heads/main',
            event='push', ref=dest.REF, run_id='12', run_attempt='1', artifact_id='34',
            archive_sha256='b'*64, inventory_sha256='c'*64, hosting_profile='cloudflare-pages-v1')
        self.args = dict(candidate=self.candidate, operation='publication', request_id=str(uuid4()),
            created_at='2026-11-30T09:00:00Z', expires_at='2026-11-30T09:10:00Z')
        self.summary = approval.impact_summary(**self.args)
        self.decision = dict(approval_id=str(uuid4()), summary_sha256=hashlib.sha256(self.summary).hexdigest(),
            decision='approve', approver_ref='person:fixture', authority_ref='role:fixture',
            decided_at='2026-11-30T09:01:00Z', expires_at='2026-11-30T09:05:00Z')
        self.state = approval.MemoryReplayState()

    def validate(self, summary=None, decision=None, **changes):
        args = dict(self.args, now='2026-11-30T09:02:00Z', replay_state=self.state)
        args.update(changes)
        return approval.validate_decision(self.summary if summary is None else summary,
            approval._encode(self.decision) if decision is None else decision, **args)

    def test_determinism_and_no_authority(self):
        self.assertEqual(self.summary, approval.impact_summary(**self.args))
        result = self.validate()
        self.assertTrue(result['structural_contract_valid'])
        for key in ('candidate_provenance_authenticated', 'human_authority_authenticated',
                    'publication_authorised', 'publication_performed', 'rollback_performed'):
            self.assertIs(result[key], False)

    def test_bad_candidate(self):
        for field, value in [('repository','other/site'), ('commit','bad'), ('event','pull_request'),
            ('ref','refs/pull/1/merge'), ('workflow_ref','other'), ('run_id','0'),
            ('run_attempt','0'), ('artifact_id','0'), ('archive_sha256','x'*64),
            ('inventory_sha256','bad'), ('hosting_profile','legacy-apache')]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                approval.impact_summary(**dict(self.args, candidate=dict(self.candidate, **{field:value})))

    def test_candidate_substitution(self):
        with self.assertRaises(ValueError):
            self.validate(candidate=dict(self.candidate, archive_sha256='d'*64))

    def test_operation_substitution(self):
        with self.assertRaises(ValueError):
            self.validate(operation='rollback')
        with self.assertRaises(ValueError):
            approval.impact_summary(**dict(self.args, operation='unknown'))

    def test_summary_tampering_even_with_matching_digest(self):
        for field, value in [('destination', {'account_id':'other'}), ('policy_version','other'),
            ('expected_changes','changed'), ('expires_at','2026-11-30T09:20:00Z'),
            ('created_at','2026-11-30T08:59:00Z'), ('request_id',str(uuid4()))]:
            altered = approval._encode(dict(json.loads(self.summary), **{field:value}))
            decision = approval._encode(dict(self.decision, summary_sha256=hashlib.sha256(altered).hexdigest()))
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.validate(summary=altered, decision=decision)

    def test_bad_decisions(self):
        for change in [dict(decision='deny'), dict(decision=True), dict(summary_sha256='0'*64),
            dict(approver_ref=''), dict(authority_ref=''), dict(approval_id='bad'),
            dict(decided_at='2026-11-30T09:03:00Z'), dict(decided_at='2026-11-30T08:59:00Z'),
            dict(expires_at='2026-11-30T09:02:00Z'), dict(expires_at='2026-11-30T09:11:00Z')]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.validate(decision=approval._encode(dict(self.decision, **change)))
        for raw in (b'', b'{}', b'null', b'{"a":1,"a":2}', b' '*65537):
            with self.subTest(raw=raw[:30]), self.assertRaises(ValueError):
                self.validate(decision=raw)
        self.assertTrue(self.validate()['structural_contract_valid'])

    def test_canonical_decision(self):
        with self.assertRaises(ValueError):
            self.validate(decision=json.dumps(self.decision).encode())

    def test_replay_approval_and_request(self):
        self.validate()
        with self.assertRaises(ValueError):
            self.validate()
        with self.assertRaises(ValueError):
            self.validate(decision=approval._encode(dict(self.decision, approval_id=str(uuid4()))))
        new_id = str(uuid4())
        summary = approval.impact_summary(**dict(self.args, request_id=new_id))
        decision = approval._encode(dict(self.decision, summary_sha256=hashlib.sha256(summary).hexdigest()))
        with self.assertRaises(ValueError):
            self.validate(summary=summary, decision=decision, request_id=new_id)
        self.state.consume(str(uuid4()), new_id)

    def test_atomic_replay(self):
        def attempt(_):
            try:
                self.validate()
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(attempt, range(32))), 1)

    def test_expired_request(self):
        with self.assertRaises(ValueError):
            self.validate(now=self.args['expires_at'])
