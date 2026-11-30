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
