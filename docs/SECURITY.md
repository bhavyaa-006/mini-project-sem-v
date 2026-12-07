# Security

This document records controls visible in source/configuration. It is not a penetration test or a security certification.

## Authentication and authorization

- Passwords are bcrypt-hashed through Passlib.
- API access tokens are signed JWTs with configured expiry; protected handlers resolve an active user from the token subject.
- History, results, report, profile, scan, and alternatives routes require authentication. Resource lookups for user-owned scans scope by `user_id`.
- Admin access requires both admin role and an email matching `ADMIN_EMAIL`. React’s `/admin` route guard is an additional UI control, not a replacement for server authorization.

See [authentication](AUTHENTICATION.md).

## Secrets and deployment configuration

`backend/app/core/config.py` validates non-development configuration and refuses the built-in JWT key or a key shorter than 16 characters, and refuses the default/short admin password. Development/test environments skip this check. Set strong production values via the deployment secret manager; do not commit `.env` files or real credentials.

The checked-in `.env.example` contains development defaults. In particular, its database URL and JWT placeholder are not safe production credentials. The app’s configured admin password default is also development-only. Never publish actual tokens, database URLs, keys, or provider credentials in docs or logs.

## Input and image validation

- Pydantic request schemas validate auth, profile, scan confirmation, and analysis input.
- Barcode format/checksum validation is applied by product/analyze paths.
- Image content is verified with Pillow, normalized to JPEG, limited by byte size and panel count, and not trusted solely by MIME header.
- Per-user rate limiters constrain scan, name-search, and alternatives calls. SlowAPI also configures a default 200/minute limit keyed by remote address.

## CORS and browser storage

The API reads comma-separated `ALLOWED_ORIGINS` (when set) or `CORS_ORIGINS`, and additionally permits origins matching `https://.*\.vercel\.app`. Review whether that broad preview/deployment domain pattern is appropriate for a specific production environment. Credentials are enabled unless the origin list is exactly `["*"]`.

The React client stores its token in browser storage, which is more exposed to same-origin script compromise than Flutter secure storage. Preventing XSS and using a narrowly controlled deployment origin are important. No XSS vulnerability was demonstrated during this documentation task.

## Operational risks

- The user rate limiters and caches are process-local. Multiple workers/replicas do not share counters or cache entries; use a shared store if the deployment scales.
- Uploaded images and generated PDFs are local files. Without durable storage, they may disappear on container replacement.
- Image analysis can send user-provided package images/text to the configured external model/search providers. Review provider terms and user privacy requirements before production use.
- OCR and catalog-derived legal fields can be incomplete or wrong. The product is informational and does not replace professional/legal review.
- This repository contains `backend/app/engines/` duplicate/legacy code beside the shared engine package. Keep production imports and security fixes aligned with the package actually used.

## Security review boundary

No dynamic application, dependency, infrastructure, or penetration testing was performed. See [inspection coverage](INSPECTION_COVERAGE.md) for what source was and was not examined.
