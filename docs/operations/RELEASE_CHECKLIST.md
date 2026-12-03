# Governed release checklist

## Offline engineering and retained candidate

- [ ] Approved source scope and clean reviewed commit.
- [ ] Pinned dependencies (`npm ci`), lint, claims, Python and governance tests, TypeScript and Vite build pass.
- [ ] Fresh protected-main push build retained; PR builds are not release candidates.
- [ ] Exact commit, run, attempt, artefact ID and SHA-256 authenticated.
- [ ] ZIP inventory, provenance, public manifest and entry assets verified; fresh extraction.
- [ ] New candidate has exact Pages profile, no legacy Apache configuration or unexpected runtime controls.
- [ ] Validation receipt explicitly records no publication or production authorisation.

## Future release gates — currently blocked

- [ ] Authenticated destination and fresh provider evidence verified.
- [ ] Candidate-bound Impact Summary and explicit human authorisation.
- [ ] Durable, verified rollback candidate and recovery procedure.
- [ ] D05 readiness acceptance and separate migration authority.
- [ ] Actual publication identifier and provider outcome recorded.
- [ ] Live public bytes, canonical URLs, direct SPA routes, mobile and desktop behaviour verified.
- [ ] Canonical-domain redirect and DNS verified under separate authorised migration scope.

Do not check future gates merely because offline validation passed. No manual hosting upload or historical workflow bypass is permitted.

## D04-C offline approval contract

- [ ] Independently retained expected request inputs match the canonical Impact Summary and decision digest.
- [ ] Structural decision validation rejects substitution, denial, expiry and replay.
- [ ] Durable atomic replay state, trusted time and authenticated human authority established separately before any live execution.

Offline structural validation is not publication or rollback authorisation.

## D04-D offline publication evidence

- [ ] Synthetic trace binds candidate, decision, request, destination and deployment identity; inconsistent transitions fail closed.
- [ ] All expected public bytes, manifest and ten SPA routes plus unknown-route fallback match in one supplied observation set.
- [ ] Ambiguous or incomplete outcomes require reconciliation; no automatic retry or inferred rollback.
- [ ] Independently authenticate live provider outcome, fresh HTTP observations and browser rendering before making any publication claim.

Offline fixture matching does not satisfy live publication, recovery or readiness gates.

## D04-E offline durable recovery checks (not live authority)

- [ ] Explicit SQLite state creation, restrictive file permissions, schema/integrity checks and missing-state rejection.
- [ ] Atomic replay consumption of distinct approval and request IDs, concurrent duplicate rejection and post-restart persistence.
- [ ] Current deployment, distinct prior synthetic publication target, frozen Pages destination, retained ZIP, inventory and candidate identity all bound to one canonical rollback summary.
- [ ] Separate exact-summary rollback decision; publication decision, substitution, denial and expiry all rejected.
- [ ] Exact archive, embedded provenance, manifest and inventory verified using retained candidate extractor.
- [ ] Persist attempted/accepted/completed/ambiguous/failed/verification-failed/fixture-verified outcomes and canonical evidence bytes, with explicit human reconciliation for unresolved outcomes.
- [ ] No automatic retries, inferred success, production publication/rollback, untrusted provider authentication or DNS changes.
- [ ] D05 separately addresses trusted time and identity, real provider deployment identity, availability, durable independent backups, tamper/rollback resistance, first-publication continuity and live restoration checks.

An offline `verified` status denotes a synthetic response comparison, not actual Cloudflare rollback or live website verification. Preserve unconditional production deployment blocking.
