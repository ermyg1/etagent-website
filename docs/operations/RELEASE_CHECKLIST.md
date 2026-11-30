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
