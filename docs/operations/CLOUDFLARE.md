# Cloudflare Pages — offline engineering contract

Status: publication blocked. No credentials, DNS or provider writes are authorised by D03.

## Destination

Dedicated E.T Agent account `78e12d3595b3668c0b6a4a6d625162aa`, project `etagent-website`, hostname `etagent-website.pages.dev`, Direct Upload, no Git integration. `scripts/cloudflare_deploy.py` validates offline response inputs only; they are not proof of authenticated live state. Account-wide Pages Write and token expiry must be addressed before publication. Never put token values in source or evidence.

## Routing profile

Cloudflare Pages serves existing assets and falls back to root `index.html` for unmatched paths when no root `404.html` exists. The exact comment-only `_redirects` file records the version-one profile without a wildcard rewrite that could intercept real assets. It is a provider control file, not a public asset. The retained inventory hashes it; the public manifest excludes it. New builds exclude `.htaccess`; the historical Apache profile remains verifiable without rewriting its evidence. Mixed, absent or altered controls fail closed. Unexpected Pages runtime controls and root 404 are rejected for the new profile.

The legacy hostname redirect cannot be expressed as a hostname-specific Pages `_redirects` rule. A separate approved zone-level redirect must preserve path and query from `www.etagent.io` to `https://etagent.io`; verify exact behaviour during migration. No zone rule or domain changes are made here. Pages also canonicalises HTML URLs (including `/index.html` to `/`); D04 must verify the canonical root bytes without treating the redirect itself as content or silently accepting arbitrary redirects. The legacy CLI verifier is intentionally blocked for Pages candidates until provider-specific live verification is implemented.

References:
- https://developers.cloudflare.com/pages/configuration/serving-pages/
- https://developers.cloudflare.com/pages/configuration/redirects/
- https://developers.cloudflare.com/rules/url-forwarding/

## Evidence and next gates

Retained candidate validation does not grant publication authority. D04 must bind authenticated destination, exact candidate, approval and rollback evidence; D05 must test the controls and establish readiness. Verify actual provider schema, routing, public byte integrity and domain behaviour before declaring migration successful. Existing Hostinger deployment remains untouched. No live publication or rollback is implemented here.
