"""D04-D synthetic evidence contract. No network, execution or authority."""
import hashlib
import json
import re
from uuid import UUID
from pathlib import PurePosixPath

from scripts import cloudflare_deploy as destination
from scripts import deployment_approval as approval
from scripts import release, release_artefact

ROUTES = ('/', '/product', '/trust', '/use-cases', '/governance-demo',
          '/demo/command-centre', '/demo/delivery-exception-review',
          '/demo/fraud-reimbursement-review', '/privacy-policy', '/terms-of-use')
UNKNOWN_ROUTE = '/__etagent_unrecognised_route__'
ORIGIN = 'https://' + destination.HOSTNAME
CONTROL = b'# E.T Agent Pages v1: native SPA fallback; no path redirects.\n'
MAX_INVENTORY = 4 * 1024**2
MAX_BODY = 64 * 1024**2
MAX_TOTAL = 512 * 1024**2
MAX_FILES = 20000
TRANSITIONS = {
    'attempted': {'accepted', 'failed', 'ambiguous'},
    'accepted': {'completed', 'failed', 'ambiguous'},
    'completed': set(), 'failed': set(), 'ambiguous': set(),
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    # Exact retained artefact producer encoding, not approval encoding.
    return release_artefact.encoded(value)


def fields(value, expected):
    require(type(value) is dict and value.keys() == set(expected), 'unexpected fields')


def uuid4_string(value):
    require(type(value) is str, 'invalid identifier')
    parsed = UUID(value)
    require(parsed.version == 4 and str(parsed) == value, 'invalid identifier')
    return value


def expected_public(inventory, candidate):
    require(type(inventory) is bytes and 0 < len(inventory) <= MAX_INVENTORY,
            'invalid inventory size')
    require(digest(inventory) == candidate['inventory_sha256'], 'inventory digest mismatch')
    record = json.loads(inventory.decode('ascii'), object_pairs_hook=destination.unique_object,
                        parse_constant=destination.invalid_constant)
    fields(record, ('sha256',))
    hashes = record['sha256']
    require(type(hashes) is dict and 0 < len(hashes) <= MAX_FILES, 'invalid inventory')
    require(inventory == encoded({'sha256': dict(sorted(hashes.items()))}), 'noncanonical inventory')
    require({'index.html', 'release-manifest.json', '_redirects'} <= hashes.keys(), 'incomplete inventory')
    require(hashes['_redirects'] == digest(CONTROL), 'unexpected routing control')
    require(release.hosting_profile(hashes) == 'cloudflare-pages-v1', 'unexpected hosting profile')
    prefixes = {}
    for path, value in hashes.items():
        require(type(value) is str and re.fullmatch('[0-9a-f]{64}', value), 'invalid file digest')
        parts = path.split('/')
        for part in parts:
            release_artefact.validate_component(part, path)
        require(path == '_redirects' or PurePosixPath(path).suffix.lower() in release.PUBLIC_SUFFIXES,
                'unexpected public file type')
        require(not any(p.lower() in {'src', 'node_modules', 'scripts', 'tests', '__pycache__'} for p in parts),
                'development path')
        require(parts[0].lower() not in {'_worker.js', '_headers', '_routes.json', '404.html'}, 'unexpected hosting file')
        for i in range(1, len(parts)+1):
            prefix = '/'.join(parts[:i])
            require(prefixes.setdefault(prefix.lower(), prefix) == prefix and
                    not (i < len(parts) and prefix in hashes), 'conflicting paths')
    public = {'/'+p: h for p, h in hashes.items() if p not in {'_redirects', 'release-manifest.json'}}
    manifest = encoded({'commit': candidate['commit'], 'sha256': public})
    require(digest(manifest) == hashes['release-manifest.json'], 'manifest digest mismatch')
    require(not set(public).intersection(set(ROUTES) | {UNKNOWN_ROUTE}), 'route collides with file')
    expected = {**public, '/release-manifest.json': digest(manifest)}
    expected.update({p: hashes['index.html'] for p in (*ROUTES, UNKNOWN_ROUTE)})
    return expected, manifest


def observation_fields(observation):
    """Only a redirect observation may include a reported Location value."""
    required = ('deployment_id', 'url', 'status', 'body')
    if type(observation) is dict and 'location' in observation:
        fields(observation, (*required, 'location'))
        require(type(observation['location']) is str and len(observation['location']) <= 2048,
                'invalid observation location')
    else:
        fields(observation, required)


def response_matches(observation, path, expected, manifest):
    """Match one independently observed response, without following a redirect."""
    status, body = observation['status'], observation['body']
    if type(status) is not int:
        return False
    if 'location' in observation:
        return path == '/index.html' and status == 308 and observation['location'] == '/'
    return (status == 200 and digest(body) == expected[path]
            and (path != '/release-manifest.json' or body == manifest))


def evaluate(*, candidate, summary, decision, request_id, created_at, expires_at,
             now, replay_state, inventory, attempt_id, events, observations):
    """Evaluate one synthetic trace. Caller inputs are never authenticated.

    A structurally accepted decision is consumed only after trace structure and
    inventory validation. Observation mismatches consume the attempt decision.
    No returned state establishes actual deployment, browser behaviour or retry authority.
    """
    expected_summary = approval.impact_summary(candidate, 'publication', request_id=request_id,
                                               created_at=created_at, expires_at=expires_at)
    require(type(summary) is bytes and summary == expected_summary, 'summary mismatch')
    expected, manifest = expected_public(inventory, candidate)
    uuid4_string(attempt_id)
    require(type(events) is list and 1 <= len(events) <= 3, 'invalid trace length')
    require(type(observations) is list and len(observations) <= len(expected), 'invalid observation count')
    require(type(decision) is bytes and 0 < len(decision) <= 65536, 'invalid decision bytes')
    binding = {'attempt_id': attempt_id, 'request_id': request_id, 'summary_sha256': digest(summary),
               'decision_sha256': digest(decision),
               'candidate': candidate, 'account_id': destination.ACCOUNT_ID,
               'project': destination.PROJECT, 'hostname': destination.HOSTNAME}
    previous = None
    provider_id = None
    for event in events:
        fields(event, (*binding, 'state', 'deployment_id'))
        require(all(event[k] == v for k, v in binding.items()), 'trace binding mismatch')
        state = event['state']
        require(type(state) is str and (state == 'attempted' if previous is None else
                state in TRANSITIONS[previous]), 'invalid lifecycle transition')
        current_id = event['deployment_id']
        if state == 'accepted':
            provider_id = uuid4_string(current_id)
        else:
            require(current_id == provider_id, 'deployment identity mismatch')
        previous = state
    require(previous == 'completed' or not observations, 'premature public evidence')
    # Validating the decision consumes both IDs in the supplied offline replay state.
    receipt = approval.validate_decision(summary, decision, candidate=candidate,
        operation='publication', request_id=request_id, created_at=created_at,
        expires_at=expires_at, now=now, replay_state=replay_state)
    matched = False
    if previous == 'completed':
        seen = set()
        total = 0
        matched = True
        for item in observations:
            observation_fields(item)
            url, body = item['url'], item['body']
            require(type(url) is str and url.startswith(ORIGIN+'/'), 'unexpected observation origin')
            path = url[len(ORIGIN):]
            require(path in expected and path not in seen, 'unexpected or duplicate observation')
            require(item['deployment_id'] == provider_id, 'observation deployment mismatch')
            require(type(body) is bytes and len(body) <= MAX_BODY, 'invalid observation body')
            total += len(body)
            require(total <= MAX_TOTAL, 'observation budget exceeded')
            seen.add(path)
            matched = response_matches(item, path, expected, manifest) and matched
        matched = matched and seen == expected.keys()
    outcome = ('evidence-matched' if matched else 'verification-failed') if previous == 'completed' else previous
    return {'classification': 'offline-synthetic-publication-evidence/v1',
            'outcome': outcome, 'attempt_id': attempt_id, 'request_id': request_id,
            'approval_id': receipt['approval_id'], 'summary_sha256': digest(summary),
            'deployment_id': provider_id, 'candidate': candidate.copy(),
            'destination': {'account_id': destination.ACCOUNT_ID, 'project': destination.PROJECT,
                            'hostname': destination.HOSTNAME},
            'decision_sha256': digest(decision), 'trace_sha256': digest(approval._encode(events)),
            'fixture_bytes_match': matched, 'reconciliation_required': outcome in
            {'attempted', 'accepted', 'ambiguous', 'verification-failed'},
            'automatic_retry_allowed': False, 'provider_outcome_authenticated': False,
            'candidate_provenance_authenticated': False, 'human_authority_authenticated': False,
            'live_publication_verified': False, 'browser_rendering_verified': False,
            'publication_authorised': False, 'publication_performed': False, 'rollback_performed': False}
