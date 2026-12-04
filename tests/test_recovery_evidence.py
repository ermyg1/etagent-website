"""D04-E durable offline rollback: no actual provider access or production authority."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
import zipfile

from scripts import cloudflare_deploy as dest
from scripts import deployment_approval as approval
from scripts import publication_evidence as pub
from scripts import recovery_evidence as recovery
from scripts import release_artefact


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store_path = self.root / 'ledger.sqlite3'
        self.store = recovery.RecoveryStore.create(self.store_path)
        self.created = '2026-11-30T09:00:00Z'
        self.expires = '2026-11-30T09:10:00Z'
        self.now = '2026-11-30T09:02:00Z'
        self.current_candidate, cur_inventory, cur_bodies, _ = self.make_release('a')
        self.target_candidate, self.inventory, target_bodies, self.archive = self.make_release('b')
        self.current = self.published(self.current_candidate, cur_inventory, cur_bodies)
        self.target = self.published(self.target_candidate, self.inventory, target_bodies)
        self.attempt = str(uuid4())
        self.request = str(uuid4())
        self.archive_receipt = recovery.verify_archive(self.archive, self.inventory,
                                                       self.target_candidate)
        self.summary = recovery.rollback_summary(current_receipt=self.current,
            target_receipt=self.target, archive_receipt=self.archive_receipt,
            request_id=self.request, created_at=self.created, expires_at=self.expires)
        self.decision_id = str(uuid4())
        self.decision = self.decide(self.summary)
        self.provider_id = str(uuid4())
        self.target_bodies = target_bodies

    def make_release(self, char):
        candidate = {'repository': dest.REPOSITORY, 'commit': char*40,
            'workflow_ref': dest.REPOSITORY+'/.github/workflows/release-build.yml@refs/heads/main',
            'event': 'push', 'ref': dest.REF, 'run_id': '12', 'run_attempt': '1',
            'artifact_id': '34', 'archive_sha256': 'f'*64,
            'hosting_profile': 'cloudflare-pages-v1'}
        site = {
            'index.html': (b'<html><script src="/assets/app.js"></script>'
                           b'<link rel="stylesheet" href="/assets/app.css"></html>'),
            'assets/app.js': b'const x=1;', 'assets/app.css': b'body{}',
            '_redirects': pub.CONTROL,
        }
        public = {'/'+p: pub.digest(b) for p,b in sorted(site.items()) if p != '_redirects'}
        site['release-manifest.json'] = release_artefact.encoded({
            'commit': candidate['commit'], 'sha256': public})
        hashes = dict(sorted((p, pub.digest(b)) for p,b in site.items()))
        inventory = release_artefact.encoded({'sha256': hashes})
        candidate['inventory_sha256'] = pub.digest(inventory)
        context, _, _ = release_artefact.candidate({
            'GITHUB_REPOSITORY': candidate['repository'],
            'CANDIDATE_COMMIT': candidate['commit'],
            'BUILD_RUN': candidate['run_id'], 'BUILD_ATTEMPT': candidate['run_attempt'],
            'ARTIFACT_ID': candidate['artifact_id'], 'ARTIFACT_DIGEST': candidate['archive_sha256']})
        metadata = release_artefact.encoded({**context,
            'classification': 'release-candidate', 'inventory_sha256': pub.digest(inventory)})
        archive = self.root / (char+'.zip')
        with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as zipf:
            for path, data in site.items():
                zipf.writestr('website/'+path, data)
            zipf.writestr('metadata/inventory.json', inventory)
            zipf.writestr('metadata/provenance.json', metadata)
        candidate['archive_sha256'] = pub.digest(archive.read_bytes())
        bodies = {'/'+p: body for p,body in site.items() if p != '_redirects'}
        for route in (*pub.ROUTES, pub.UNKNOWN_ROUTE):
            bodies[route] = site['index.html']
        return candidate, inventory, bodies, archive

    def published(self, candidate, inventory, bodies):
        request_id, attempt_id, deployment_id = (str(uuid4()) for _ in range(3))
        summary = approval.impact_summary(candidate, 'publication', request_id=request_id,
                                          created_at=self.created, expires_at=self.expires)
        decision = approval._encode({'approval_id': str(uuid4()),
            'summary_sha256': pub.digest(summary), 'decision':'approve',
            'approver_ref': 'person:offline-fixture', 'authority_ref':'role:offline-fixture',
            'decided_at':'2026-11-30T09:01:00Z', 'expires_at':'2026-11-30T09:05:00Z'})
        binding = {'attempt_id': attempt_id, 'request_id': request_id,
            'summary_sha256': pub.digest(summary), 'decision_sha256': pub.digest(decision),
            'candidate': candidate.copy(), 'account_id': dest.ACCOUNT_ID,
            'project': dest.PROJECT, 'hostname': dest.HOSTNAME}
        events = [dict(binding, state=state, deployment_id=deployment) for state, deployment in
                  (('attempted', None), ('accepted', deployment_id),
                   ('completed', deployment_id))]
        observations = [dict(deployment_id=deployment_id, url=pub.ORIGIN+path,
                             status=200, body=body) for path,body in bodies.items()]
        return pub.evaluate(candidate=candidate, summary=summary, decision=decision,
            request_id=request_id, created_at=self.created, expires_at=self.expires,
            now=self.now, replay_state=approval.MemoryReplayState(),
            inventory=inventory, attempt_id=attempt_id, events=events,
            observations=observations)

    def decide(self, summary):
        return approval._encode({'approval_id': self.decision_id,
            'summary_sha256': pub.digest(summary), 'decision':'approve',
            'approver_ref': 'person:offline-fixture', 'authority_ref':'role:offline-fixture',
            'decided_at':'2026-11-30T09:01:00Z', 'expires_at':'2026-11-30T09:05:00Z'})

    def begin(self, **changes):
        args = {'attempt_id':self.attempt, 'summary':self.summary,
            'decision':self.decision, 'request_id':self.request,
            'created_at':self.created, 'expires_at':self.expires, 'now':self.now,
            'current_receipt':self.current, 'target_receipt':self.target,
            'archive_path':self.archive, 'inventory':self.inventory}
        args.update(changes)
        return self.store.start(**args)

    def transition(self, state, provider=None, **changes):
        event = approval._encode({'attempt_id': self.attempt, 'state':state,
            'provider_deployment_id':provider, 'evidence_ref':'fixture:record',
            'observed_at':self.now})
        args = {'attempt_id':self.attempt, 'state':state,
                'provider_deployment_id':provider, 'evidence':event}
        args.update(changes)
        return self.store.advance(**args)

    def test_archive_exact_integrity_and_provenance(self):
        self.assertTrue(self.archive_receipt['archive_integrity_verified'])
        self.assertFalse(self.archive_receipt['provenance_authenticated'])
        for changed in (self.inventory+b' ', b'bad'):
            with self.assertRaises(ValueError):
                recovery.verify_archive(self.archive, changed, self.target_candidate)
        self.archive.write_bytes(self.archive.read_bytes()+b'injected')
        with self.assertRaises(ValueError):
            recovery.verify_archive(self.archive, self.inventory, self.target_candidate)

    def test_begin_persists_restart_and_denies_authority(self):
        receipt = self.begin()
        self.assertEqual(receipt['outcome'], 'attempted')
        self.assertTrue(receipt['reconciliation_required'])
        self.assertEqual(receipt['event_count'], 1)
        for key in ('automatic_retry_allowed','rollback_authorised','rollback_performed',
                    'provider_outcome_authenticated','live_restoration_verified',
                    'human_authority_authenticated'):
            self.assertIs(receipt[key], False)
        reopened = recovery.RecoveryStore(self.store_path)
        self.assertEqual(reopened.receipt(self.attempt), receipt)
        self.assertEqual(len(reopened.unresolved()), 1)

    def test_duplicate_approval_and_request_rejected_after_restart(self):
        self.begin()
        self.store = recovery.RecoveryStore(self.store_path)
        with self.assertRaises(ValueError):
            self.begin()
        self.transition('failed')
        with self.assertRaises(ValueError):
            self.begin(attempt_id=str(uuid4()))
        with self.assertRaises(ValueError):
            self.begin(attempt_id=str(uuid4()), request_id=str(uuid4()))

    def test_atomic_concurrent_attempt_consumption(self):
        def call(_):
            try:
                self.begin()
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(call, range(16))), 1)
        self.assertEqual(self.store.receipt(self.attempt)['event_count'], 1)
        db = sqlite3.connect(self.store_path)
        self.assertEqual(db.execute('SELECT COUNT(*) FROM consumed_requests').fetchone()[0], 1)
        self.assertEqual(db.execute('SELECT COUNT(*) FROM consumed_approvals').fetchone()[0], 1)
        db.close()

    def test_missing_state_fails_closed(self):
        os.unlink(self.store_path)
        with self.assertRaises(ValueError):
            self.begin()
        self.assertFalse(self.store_path.exists())

    def test_corruption_and_schema_modification_fails_closed(self):
        self.store_path.write_bytes(b'not sqlite')
        with self.assertRaises(ValueError):
            self.begin()

    def test_stored_request_bytes_tampering_detected(self):
        self.begin()
        db = sqlite3.connect(self.store_path)
        db.execute('UPDATE attempts SET summary_bytes=? WHERE attempt_id=?',
                   (b'{}', self.attempt))
        db.commit()
        db.close()
        with self.assertRaises(ValueError):
            self.store.receipt(self.attempt)

    def test_stored_event_bytes_tampering_detected(self):
        self.begin()
        db = sqlite3.connect(self.store_path)
        db.execute('UPDATE events SET evidence_bytes=? WHERE attempt_id=?',
                   (b'{}', self.attempt))
        db.commit()
        db.close()
        with self.assertRaises(ValueError):
            self.store.receipt(self.attempt)

    def test_schema_drift_fails_closed(self):
        db = sqlite3.connect(self.store_path)
        db.execute('ALTER TABLE attempts ADD COLUMN unsafe TEXT')
        db.commit()
        db.close()
        with self.assertRaises(ValueError):
            self.begin()

    def test_store_permissions_rejected(self):
        self.store_path.chmod(0o644)
        with self.assertRaises(ValueError):
            self.begin()

    def test_failed_transaction_does_not_consume(self):
        with self.assertRaises(ValueError):
            self.begin(summary=self.summary+b' ')
        self.assertEqual(self.store.unresolved(), [])
        self.begin()

    def test_target_archive_substitution_rejected(self):
        with self.assertRaises(ValueError):
            self.begin(archive_path=self.root/'a.zip')

    def test_target_inventory_substitution_rejected(self):
        with self.assertRaises(ValueError):
            self.begin(inventory=self.inventory+b' ')

    def test_candidate_substitution_rejected(self):
        target = dict(self.target, candidate=dict(self.target_candidate,
                                                 commit='c'*40))
        with self.assertRaises(ValueError):
            self.begin(target_receipt=target)

    def test_current_deployment_substitution_rejected(self):
        current = dict(self.current, deployment_id=str(uuid4()))
        with self.assertRaises(ValueError):
            self.begin(current_receipt=current)

    def test_target_deployment_substitution_rejected(self):
        target = dict(self.target, deployment_id=str(uuid4()))
        with self.assertRaises(ValueError):
            self.begin(target_receipt=target)

    def test_destination_substitution_rejected(self):
        target = dict(self.target, destination=dict(self.target['destination'],
                                                     hostname='other.pages.dev'))
        with self.assertRaises(ValueError):
            self.begin(target_receipt=target)

    def test_unverified_prior_publication_and_first_deployment_rejected(self):
        for wrong in (None, dict(self.target, outcome='accepted'),
                      dict(self.target, fixture_bytes_match=False)):
            with self.assertRaises((ValueError, TypeError)):
                self.begin(target_receipt=wrong)

    def test_publication_decision_not_rollback(self):
        pub_summary = approval.impact_summary(self.target_candidate, 'publication',
            request_id=self.request, created_at=self.created, expires_at=self.expires)
        with self.assertRaises(ValueError):
            self.begin(decision=self.decide(pub_summary))

    def test_denial_expiry_tamper(self):
        import json
        for change in ({'decision':'deny'}, {'expires_at':self.now},
                       {'summary_sha256':'0'*64}, {'approval_id':'not-uuid'}):
            modified = approval._encode(dict(json.loads(self.decision), **change))
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.begin(decision=modified)
        with self.assertRaises(ValueError):
            self.begin(now=self.expires)

    def test_unresolved_blocks_conflicting_new_operation(self):
        self.begin()
        newer_request = str(uuid4())
        newer_summary = recovery.rollback_summary(current_receipt=self.current,
            target_receipt=self.target, archive_receipt=self.archive_receipt,
            request_id=newer_request, created_at=self.created, expires_at=self.expires)
        self.decision_id = str(uuid4())
        with self.assertRaises(ValueError):
            self.begin(attempt_id=str(uuid4()), request_id=newer_request,
                       summary=newer_summary, decision=self.decide(newer_summary))

    def test_receipt_failure_leaves_attempt_and_ids_uncommitted(self):
        with patch.object(self.store, '_receipt', side_effect=ValueError('fixture failure')):
            with self.assertRaises(ValueError):
                self.begin()
        self.assertEqual(self.begin()['event_count'], 1)

    def test_receipt_failure_preserves_previous_transition(self):
        self.begin()
        with patch.object(self.store, '_receipt', side_effect=ValueError('fixture failure')):
            with self.assertRaises(ValueError):
                self.transition('accepted', self.provider_id)
        receipt = self.store.receipt(self.attempt)
        self.assertEqual(receipt['outcome'], 'attempted')
        self.assertEqual(receipt['event_count'], 1)
        self.assertIsNone(receipt['provider_deployment_id'])

    def test_receipt_failure_preserves_completed_recovery(self):
        self.begin()
        self.transition('accepted', self.provider_id)
        self.transition('completed', self.provider_id)
        observations = [dict(deployment_id=self.provider_id, url=pub.ORIGIN+p,
                             status=200, body=b) for p,b in self.target_bodies.items()]
        with patch.object(self.store, '_receipt', side_effect=ValueError('fixture failure')):
            with self.assertRaises(ValueError):
                self.store.verify_restoration(attempt_id=self.attempt,
                    inventory=self.inventory, candidate=self.target_candidate,
                    observations=observations)
        receipt = self.store.receipt(self.attempt)
        self.assertEqual(receipt['outcome'], 'completed')
        self.assertEqual(receipt['event_count'], 3)
        self.assertTrue(receipt['reconciliation_required'])

    def test_invalid_transition_preserves_unresolved_state(self):
        self.begin()
        with self.assertRaises(ValueError):
            self.transition('completed', self.provider_id)
        self.assertEqual(self.store.receipt(self.attempt)['outcome'], 'attempted')
        with self.assertRaises(ValueError):
            self.transition('verified', self.provider_id)
        self.assertEqual(self.store.receipt(self.attempt)['event_count'], 1)

    def test_accepted_completed_requires_verified_restoration(self):
        self.begin()
        self.transition('accepted', self.provider_id)
        receipt = self.transition('completed', self.provider_id)
        self.assertTrue(receipt['reconciliation_required'])
        self.assertEqual(receipt['outcome'], 'completed')
        self.assertFalse(receipt['live_restoration_verified'])

    def test_synthetic_verification_never_grants_production_authority(self):
        self.begin()
        self.transition('accepted', self.provider_id)
        self.transition('completed', self.provider_id)
        observations = [dict(deployment_id=self.provider_id, url=pub.ORIGIN+p,
                             status=200, body=b) for p,b in self.target_bodies.items()]
        receipt = self.store.verify_restoration(attempt_id=self.attempt,
            inventory=self.inventory, candidate=self.target_candidate,
            observations=observations)
        self.assertEqual(receipt['outcome'], 'verified')
        self.assertFalse(receipt['live_restoration_verified'])
        self.assertFalse(receipt['rollback_performed'])
        self.assertFalse(receipt['reconciliation_required'])
        self.assertEqual(self.store.unresolved(), [])

    def test_restoration_accepts_only_exact_index_redirect(self):
        self.begin()
        self.transition('accepted', self.provider_id)
        self.transition('completed', self.provider_id)
        observations = [dict(deployment_id=self.provider_id, url=pub.ORIGIN+p,
                             status=200, body=b) for p,b in self.target_bodies.items()]
        index = next(obs for obs in observations if obs['url'] == pub.ORIGIN+'/index.html')
        index.update(status=308, location='/', body=b'')
        receipt = self.store.verify_restoration(attempt_id=self.attempt,
            inventory=self.inventory, candidate=self.target_candidate,
            observations=observations)
        self.assertEqual(receipt['outcome'], 'verified')
        self.assertFalse(receipt['live_restoration_verified'])
        with closing(sqlite3.connect(self.store_path)) as db:
            evidence = db.execute("SELECT evidence_bytes FROM events ORDER BY seq DESC LIMIT 1").fetchone()[0]
        self.assertTrue(any(row[0] == pub.ORIGIN+'/index.html' and row[-1] == '/'
                            for row in json.loads(evidence)['observations']))

    def test_restoration_rejects_wrong_index_redirect(self):
        self.begin()
        self.transition('accepted', self.provider_id)
        self.transition('completed', self.provider_id)
        observations = [dict(deployment_id=self.provider_id, url=pub.ORIGIN+p,
                             status=200, body=b) for p,b in self.target_bodies.items()]
        index = next(obs for obs in observations if obs['url'] == pub.ORIGIN+'/index.html')
        index.update(status=308, location='/wrong', body=b'')
        receipt = self.store.verify_restoration(attempt_id=self.attempt,
            inventory=self.inventory, candidate=self.target_candidate,
            observations=observations)
        self.assertEqual(receipt['outcome'], 'verification-failed')
        self.assertTrue(receipt['reconciliation_required'])

    def test_wrong_public_bytes_not_inferred_success(self):
        self.begin()
        self.transition('accepted', self.provider_id)
        self.transition('completed', self.provider_id)
        observations = [dict(deployment_id=self.provider_id, url=pub.ORIGIN+p,
                             status=200, body=b) for p,b in self.target_bodies.items()]
        observations[0]['body'] = b'incorrect'
        receipt = self.store.verify_restoration(attempt_id=self.attempt,
            inventory=self.inventory, candidate=self.target_candidate,
            observations=observations)
        self.assertEqual(receipt['outcome'], 'verification-failed')
        self.assertTrue(receipt['reconciliation_required'])
        self.assertFalse(receipt['automatic_retry_allowed'])

    def test_invalid_public_observation_keeps_completed_state(self):
        self.begin()
        self.transition('accepted', self.provider_id)
        self.transition('completed', self.provider_id)
        with self.assertRaises(ValueError):
            self.store.verify_restoration(attempt_id=self.attempt,
                inventory=self.inventory, candidate=self.target_candidate,
                observations=[{'url':'https://unrelated.invalid'}])
        self.assertEqual(self.store.receipt(self.attempt)['outcome'], 'completed')

    def test_ambiguous_state_persists_after_restart_without_retry(self):
        self.begin()
        self.transition('ambiguous')
        reopened = recovery.RecoveryStore(self.store_path)
        receipt = reopened.unresolved()[0]
        self.assertEqual(receipt['outcome'], 'ambiguous')
        self.assertFalse(receipt['automatic_retry_allowed'])
        with self.assertRaises(ValueError):
            self.begin(attempt_id=str(uuid4()))
        self.transition('failed')
        self.assertEqual(self.store.unresolved(), [])

    def test_provider_identity_substitution_rejected(self):
        self.begin()
        self.transition('accepted', self.provider_id)
        with self.assertRaises(ValueError):
            self.transition('completed', str(uuid4()))
        self.assertEqual(self.store.receipt(self.attempt)['outcome'], 'accepted')

    def test_unbound_reconciliation_evidence_rejected(self):
        self.begin()
        with self.assertRaises(ValueError):
            self.transition('failed', evidence=approval._encode({'a':1}))
        self.assertEqual(self.store.receipt(self.attempt)['outcome'], 'attempted')

    def test_rollback_cannot_reuse_same_deployment_after_completion(self):
        self.begin()
        self.transition('failed')
        new_id = str(uuid4())
        new_req = str(uuid4())
        new_sum = recovery.rollback_summary(current_receipt=self.current,
            target_receipt=self.target, archive_receipt=self.archive_receipt,
            request_id=new_req, created_at=self.created, expires_at=self.expires)
        self.decision_id = str(uuid4())
        with self.assertRaises(ValueError):
            self.begin(attempt_id=new_id, request_id=new_req, summary=new_sum,
                       decision=self.decide(new_sum))


if __name__ == '__main__':
    unittest.main()
