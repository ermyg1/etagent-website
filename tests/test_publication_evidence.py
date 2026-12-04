import copy
import unittest
from uuid import uuid4

from scripts import deployment_approval as approval
from scripts import publication_evidence as pub
from scripts import cloudflare_deploy as dest


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.candidate = dict(repository=dest.REPOSITORY, commit='a'*40,
            workflow_ref=dest.REPOSITORY+'/.github/workflows/release-build.yml@refs/heads/main',
            event='push', ref=dest.REF, run_id='12', run_attempt='1', artifact_id='34',
            archive_sha256='b'*64, hosting_profile='cloudflare-pages-v1')
        self.bodies = {'/index.html': b'<html>fixture</html>', '/assets/app.js': b'fixture-js',
                       '/assets/app.css': b'fixture-css', '/logo.jpg': b'fixture-image'}
        public = {p: pub.digest(b) for p, b in sorted(self.bodies.items())}
        self.bodies['/release-manifest.json'] = pub.encoded({'commit': self.candidate['commit'], 'sha256': public})
        hashes = {p[1:]: pub.digest(b) for p,b in self.bodies.items()}
        hashes['_redirects'] = pub.digest(pub.CONTROL)
        self.inventory = pub.encoded({'sha256': dict(sorted(hashes.items()))})
        self.candidate['inventory_sha256'] = pub.digest(self.inventory)
        self.args = dict(candidate=self.candidate, request_id=str(uuid4()),
            created_at='2026-11-30T09:00:00Z', expires_at='2026-11-30T09:10:00Z')
        self.summary = approval.impact_summary(operation='publication', **self.args)
        self.decision = approval._encode(dict(approval_id=str(uuid4()), summary_sha256=pub.digest(self.summary),
            decision='approve', approver_ref='person:fixture', authority_ref='role:fixture',
            decided_at='2026-11-30T09:01:00Z', expires_at='2026-11-30T09:05:00Z'))
        self.attempt = str(uuid4())
        self.provider = str(uuid4())
        binding = dict(attempt_id=self.attempt, request_id=self.args['request_id'],
            summary_sha256=pub.digest(self.summary), decision_sha256=pub.digest(self.decision),
            candidate=self.candidate.copy(), account_id=dest.ACCOUNT_ID, project=dest.PROJECT,
            hostname=dest.HOSTNAME)
        self.events = [dict(binding, state=s, deployment_id=i) for s,i in
                       [('attempted',None), ('accepted',self.provider), ('completed',self.provider)]]
        for route in (*pub.ROUTES, pub.UNKNOWN_ROUTE):
            self.bodies[route] = self.bodies['/index.html']
        self.obs = [dict(deployment_id=self.provider, url=pub.ORIGIN+p, status=200, body=b)
                    for p,b in self.bodies.items()]
        self.replay = approval.MemoryReplayState()

    def evaluate(self, **changes):
        args = dict(self.args, summary=self.summary, decision=self.decision, now='2026-11-30T09:02:00Z',
            replay_state=self.replay, inventory=self.inventory, attempt_id=self.attempt,
            events=self.events, observations=self.obs)
        args.update(changes)
        return pub.evaluate(**args)

    def test_all_bytes_match_without_authority(self):
        result = self.evaluate()
        self.assertEqual(result['outcome'], 'evidence-matched')
        self.assertTrue(result['fixture_bytes_match'])
        for key in ('automatic_retry_allowed','provider_outcome_authenticated','candidate_provenance_authenticated',
                    'human_authority_authenticated','live_publication_verified','browser_rendering_verified',
                    'publication_authorised','publication_performed','rollback_performed'):
            self.assertIs(result[key], False)

    def test_exact_index_redirect_and_independent_homepage_required(self):
        items = [dict(i, status=308, location='/', body=b'') if i['url'] == pub.ORIGIN+'/index.html'
                 else i for i in self.obs]
        self.assertEqual(self.evaluate(observations=items)['outcome'], 'evidence-matched')
        for change in ({'location':'//other.invalid/'}, {'location':'/product'},
                       {'location':'/?query=1'}, {'location':pub.ORIGIN+'/'},
                       {'status':301}, {'status':307}, {'status':200}):
            with self.subTest(change=change):
                wrong = [dict(i, **change) if i['url'] == pub.ORIGIN+'/index.html' else i for i in items]
                self.assertEqual(self.evaluate(observations=wrong,
                    replay_state=approval.MemoryReplayState())['outcome'], 'verification-failed')
        for wrong in (
            [i for i in items if i['url'] != pub.ORIGIN+'/'],
            [i for i in items if i['url'] != pub.ORIGIN+'/index.html'],
            [dict(i, body=b'wrong') if i['url'] == pub.ORIGIN+'/' else i for i in items],
            [dict(i, status=308, location='/') if i['url'] == pub.ORIGIN+'/product' else i for i in items],
            [{k:v for k,v in i.items() if k != 'location'} for i in items],
        ):
            self.assertEqual(self.evaluate(observations=wrong,
                replay_state=approval.MemoryReplayState())['outcome'], 'verification-failed')

    def test_incomplete_or_changed_bytes(self):
        for items in (self.obs[:-1], [dict(self.obs[0], body=b'wrong')]+self.obs[1:],
                      [dict(self.obs[0], status=302)]+self.obs[1:]):
            with self.subTest(items=len(items)):
                r = self.evaluate(observations=items, replay_state=approval.MemoryReplayState())
                self.assertEqual(r['outcome'], 'verification-failed')
                self.assertTrue(r['reconciliation_required'])
                self.assertFalse(r['rollback_performed'])

    def test_every_route_and_manifest_required(self):
        for path in (*pub.ROUTES, pub.UNKNOWN_ROUTE, '/release-manifest.json'):
            items = [i for i in self.obs if i['url'] != pub.ORIGIN+path]
            self.assertEqual(self.evaluate(observations=items, replay_state=approval.MemoryReplayState())['outcome'],
                             'verification-failed')

    def test_invalid_observations(self):
        for change in ({'url':'https://other.invalid/index.html'}, {'url':pub.ORIGIN+'/index.html?x=1'},
                       {'deployment_id':str(uuid4())}, {'body':'not bytes'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.evaluate(observations=[dict(self.obs[0], **change)]+self.obs[1:],
                              replay_state=approval.MemoryReplayState())
        with self.assertRaises(ValueError):
            self.evaluate(observations=[self.obs[0]]*2)

    def test_pending_and_ambiguous_no_retry(self):
        for events in (self.events[:1], self.events[:2],
                       self.events[:2]+[dict(self.events[2], state='ambiguous')]):
            result = self.evaluate(events=events, observations=[], replay_state=approval.MemoryReplayState())
            self.assertTrue(result['reconciliation_required'])
            self.assertFalse(result['automatic_retry_allowed'])

    def test_definitive_failure(self):
        events = self.events[:1]+[dict(self.events[0], state='failed')]
        result = self.evaluate(events=events, observations=[])
        self.assertEqual(result['outcome'], 'failed')
        self.assertFalse(result['publication_performed'])

    def test_invalid_transitions(self):
        for events in (self.events[1:], [self.events[0],self.events[2]],
                       self.events[:2]+[dict(self.events[2],state='attempted')],
                       self.events+[self.events[0]]):
            with self.assertRaises(ValueError):
                self.evaluate(events=events, observations=[])
        with self.assertRaises(ValueError):
            self.evaluate(events=self.events[:2])

    def test_binding_substitution(self):
        for change in ({'deployment_id':str(uuid4())}, {'account_id':'other'}, {'project':'other'},
                       {'hostname':'other'}, {'attempt_id':str(uuid4())}, {'request_id':str(uuid4())},
                       {'summary_sha256':'0'*64}, {'decision_sha256':'0'*64},
                       {'candidate':dict(self.candidate, commit='b'*40)}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.evaluate(events=self.events[:2]+[dict(self.events[2], **change)])

    def test_inventory_and_summary_tampering(self):
        for change in ({'inventory':self.inventory+b' '}, {'summary':self.summary+b' '},
                       {'candidate':dict(self.candidate, commit='b'*40)}):
            with self.assertRaises(ValueError):
                self.evaluate(**change)

    def test_replay_after_failed_integrity(self):
        self.assertEqual(self.evaluate(observations=[])['outcome'], 'verification-failed')
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_unapproved_decision(self):
        import json
        denied = approval._encode(dict(json.loads(self.decision), decision='deny'))
        events = [dict(e, decision_sha256=pub.digest(denied)) for e in self.events]
        with self.assertRaises(ValueError):
            self.evaluate(decision=denied, events=events)

    def test_unsafe_inventory_paths(self):
        import json
        for path in ('../evil.js', 'assets/CON.js', 'assets/app-copy.js', 'assets/evil.exe',
                     'assets/APP.js', 'assets/app.js/child.js', '404.html', '_worker.js',
                     '.htaccess', 'src/file.js', 'assets//file.js'):
            hashes = json.loads(self.inventory)['sha256']
            hashes[path] = 'a'*64
            raw = pub.encoded({'sha256':dict(sorted(hashes.items()))})
            with self.subTest(path=path), self.assertRaises(ValueError):
                pub.expected_public(raw, dict(self.candidate, inventory_sha256=pub.digest(raw)))
