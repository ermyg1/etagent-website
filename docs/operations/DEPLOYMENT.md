# Deployment

## Current authority

Production publication is blocked. Cloudflare Pages is the selected migration target, not an active production deployment pathway. The existing Hostinger service must remain unchanged until separately authorised migration and credential retirement. Do not dispatch historical deployment workflows, manually upload files, change DNS or use deployment credentials to work around the blocker.

## Local engineering

Use the pinned Node/npm versions in `package.json` and CI. In an approved development checkout:

```sh
npm ci
npm run lint
python3 -B -m unittest discover -s tests -p 'test_*.py'
npm run build
npm run test:governance
python3 -B scripts/release.py generate "$(git rev-parse HEAD)" --directory dist
```

Local output is not an authorised release candidate. The retained release build workflow packages a fresh validated build from the exact source commit. Only successful protected-main push builds qualify as release candidates; PR validation does not.

## Candidate verification

Use **Retained artefact integration validation** with the exact main commit, build run, attempt, artefact ID and SHA-256 from the retained build receipt. It authenticates GitHub metadata, downloads and verifies the original ZIP and extracts the website to a fresh destination. The ZIP binds all website bytes (including hosting controls) to inventory and provenance evidence. It does not publish, authorise deployment or establish live website integrity.

New builds use the `cloudflare-pages-v1` profile (`_redirects`, no `.htaccess`). The verifier also accepts historical `legacy-apache` artefacts for integrity review only. Never convert an approved candidate by removing or replacing its files. Only the exact new profile is eligible for future Pages deployment design.

## Publication boundary

The production workflow fails closed. D04 must establish authenticated transport, candidate-bound approval and Impact Summary, destination validation, durable rollback and publication evidence. D05 must establish readiness; actual migration requires separate explicit authority. See [Cloudflare](CLOUDFLARE.md), [legacy Hostinger](HOSTINGER.md) and [release checklist](RELEASE_CHECKLIST.md).

A verified candidate is not a verified publication. Any future publication record must identify the actual provider deployment, approved candidate, destination, outcome and live verification. A failed post-publication check is not evidence of rollback.

## Offline decision contract (D04-C)

`deployment_approval.impact_summary` generates immutable canonical ASCII JSON bytes with sorted keys and compact separators. Its SHA-256 binds the candidate, exact destination, operation, policy, consequences and request lifetime. The caller must independently retain the expected candidate, operation, request ID, creation time and expiry; `validate_decision` reconstructs the expected summary from those inputs, not from submitted lifetime fields. Its `now` input is for offline deterministic validation, not trusted production time. Identity and authority references are assertions only. Candidate metadata and archived digests are not authenticated by this module.

`MemoryReplayState` atomically consumes both identifiers within one shared instance. It does not survive restarts or coordinate across instances or processes. A production integration requires authenticated human identity and authority, trusted time, durable atomic replay state, authenticated candidate provenance, fresh destination evidence and separate readiness and migration authority. Both publication and rollback remain disabled.

## Offline publication evidence (D04-D)

`publication_evidence.evaluate` validates a synthetic lifecycle trace only. Attempted, accepted, completed, failed and ambiguous observations are bound to an independently retained request, candidate, frozen destination, canonical Impact Summary and exact decision bytes. The deployment UUID is a fixture identifier, not authenticated provider evidence. D04-C consumes the structural decision in process-local replay state. A completed trace requires one complete set of supplied HTTP-200 observations for every retained public file, exact release manifest bytes, all ten recognised SPA routes and an unknown-route fallback probe. Each route must match the retained index bytes; this does not establish browser rendering or the semantic Not Found view. Hosting control files are not public fetch targets. The inventory is bound to the candidate digest and checked against the existing release contracts.

Missing or mismatched bytes produce a verification-failed outcome. Invalid structural evidence is rejected; after decision consumption it must be treated as unresolved, not retried. Pending, ambiguous and verification-failed outcomes require reconciliation. No automatic retry, network request, deployment, rollback or authority is provided. The returned trace digest is descriptive and not a durable audit record. The caller must not treat synthetic observations as authenticated or fresh provider evidence. Live deployment identity, trusted time, authenticated observations, browser checks, durable approval/replay state, rollback and separate migration authority remain prerequisites.
