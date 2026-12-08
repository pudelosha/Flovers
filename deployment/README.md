# Backend rollout configuration

Production supports manual **LIGHT** (forward migrations, no mandatory recovery
manifests) and **FULL** (existing backup/restore-aware migration deployment).
Read [the mode contract and approval procedure](../docs/deployment/PRODUCTION_HARDENING.md)
before dispatching. FULL-only instructions below do not apply to LIGHT.

Private plant-photo storage, its automatically generated Compose overlay, upload limits and backup requirements are described in [PRIVATE_PHOTOS.md](PRIVATE_PHOTOS.md).

The checked-in `docker-compose.yml` is a development stack. The deployment workflow uses `/opt/app/docker-compose.prod.yml` on the VPS; that file and the live proxy configuration are not in this checkout. Verify the current Compose configuration and proxy topology before an approved production release; historical inspection results are not a current readiness check.

## Runtime configuration

Copy the relevant entries from `backend.production.env.example` into the existing private runtime environment for **web, worker and beat**. Keep existing database, SMTP and Firebase settings. Do not replace an existing private signing key with an example value: changing either key invalidates its signed data/tokens. If a previously public development key was used, generate a new private key and require users to sign in again. Production is the default `APP_ENV`; both signing keys must be explicitly supplied, private and at least 32 characters. `APP_ENV=development` or `APP_ENV=test` enables development defaults only for those environments. `LOAD_DOTENV=False` uses injected environment variables without reading an image-local `.env`.

Keep the production runtime environment file restricted to mode `0600`, and preserve its signing keys across deployments. Web, worker and Beat must receive the same configured values.

`EMAIL_TIMEOUT` defaults to 30 seconds and accepts 1-120 seconds, keeping an individual SMTP operation bounded below the notification delivery lease.

Production API throttles now require a shared Redis cache. With `THROTTLE_CACHE_URL`
unset, production selects `redis://redis:6379/2`; set an explicit `redis://` or
`rediss://` URL with a database number for a different topology. An explicitly
empty/invalid URL aborts startup instead of silently falling back to one counter
per web worker. The cache database must be separate from Celery's broker/result
databases; matching host, port and database configurations are rejected. Verify
separation manually if DNS aliases refer to the same Redis server. Do not clear
this database operationally: that resets API allowances. Connection/read timeouts
are bounded to two seconds; Redis failure rejects affected API requests rather
than using a local fallback. Existing API rates, user/device scopes and response
formats stay unchanged. Local development/tests may use local-memory caches.

Shared Redis fixes per-worker quota multiplication, but DRF's existing cache
read/update throttles remain approximate under simultaneous requests. They are
not a strict distributed admission lock. Account email, recognition and admin
login protections use separate database-backed atomic admission budgets.

## Admin login attempt limits

Admin form POSTs allow 20 attempts per client IP and 10 attempts per normalized
login identity in a 15-minute fixed window, including successful submissions.
Known and unknown identities receive the same limits and generic HTTP 429 reply,
with `Retry-After: 900` and `Cache-Control: no-store`. Counters expire logically
on the next attempt after the window; no permanent account lock or automatic
reset on successful login is introduced. Existing authenticated admin sessions
remain usable. GETs and CSRF-rejected requests do not spend login allowances.

The existing `AccountRateLimit` table stores HMAC identities and serializes
concurrent attempts across web processes. Cache clears/restarts do not reset
these limits. Database admission errors return a generic HTTP 503 without
attempting password verification. The existing CSRF checks and staff/session
requirements remain in force. Correct `TRUSTED_PROXY_CIDRS` configuration is
required to distinguish actual clients behind a reverse proxy; otherwise the
proxy's address shares one IP allowance. Passwords are never stored in counters.
A targeted attempt flood can temporarily exhaust an identity's allowance; wait
for the 15-minute window rather than restarting services or disabling limits.

Release this as a backend-only change, with no new migration or mobile build.
Before release, verify Redis database 2 (or the explicit dedicated replacement)
is reachable by every web worker and that no empty `THROTTLE_CACHE_URL` overrides
the production default. Existing runtime signing keys must remain unchanged.
The backend CI lane includes disposable PostgreSQL 16/Redis 7 and requires the
admin concurrency and separate-process API throttle regressions to pass.

The Docker build context excludes `.env` files and the `secrets` directory. Mount credentials at runtime, preserve restrictive permissions and keep secrets outside the repository. Existing images may still contain previously copied credentials; rebuild and rotate any credentials that were exposed.

## Refresh-token logout revocation

`POST /auth/logout/` (also `/api/auth/logout/`) accepts `{"refresh": "..."}`.
A valid refresh credential is added to SimpleJWT's database blacklist; all later
refreshes using it return 401. The endpoint needs no usable access token and
ignores access/session headers, so an expired access token cannot prevent
revocation and a newer login cannot accidentally supply the logout identity.
Revocation is scoped to the submitted refresh token, not every device. Invalid,
expired and already-revoked credentials return the same empty 204 response.
Missing/oversized payloads return 400, shared IP admission can return 429, and
blacklist storage failures return 503 rather than claiming success. Never put
refresh credentials in URLs or logs.

The updated mobile app snapshots the previous refresh token before clearing
local encrypted storage and sends a best-effort request with a five-second
network timeout, no access header, no refresh retry and no global unauthorized
callback. Local logout does not wait for HTTP or native push cleanup. Late login
responses that were cancelled by logout also have their minted refresh token
revoked. A delayed result cannot clear a later session.

**Limits:** offline logout or a failed/timed-out revocation request cannot prove
server revocation. No pending credential is retained after local clearing to
retry later. A copied refresh token can therefore remain usable until expiry or
password change in those cases. Older mobile builds still perform local-only
logout until updated. Existing access tokens retain their 30-minute lifetime;
this change does not add an access-token blacklist or log out other devices.
Refresh rotation stays explicitly disabled, preserving the previous supported
client's access-only refresh response and avoiding lost rotated credentials.

**Release order:** deploy the backend with the built-in
`rest_framework_simplejwt.token_blacklist` migrations before distributing the
new mobile build. The pinned SimpleJWT package supplies migrations through
`0013_alter_blacklistedtoken_options_and_more`; there is no new custom migration
file, but the new app's database tables **must** be migrated before login traffic
uses this image. Validate the migration plan and normal release gates; do not
use a migration-free startup path against an unmigrated database. No migration,
production operation or mobile publication is performed by implementing this fix.

Web, worker and Beat must use the same release. A daily 03:23 UTC Beat task calls
SimpleJWT's `flushexpiredtokens`; it removes expired outstanding/blacklist rows
and preserves live revocations. Do not truncate these tables or unapply their
migrations: that would undo logout revocations. SimpleJWT stores outstanding
refresh-token strings in PostgreSQL, so restrict database/admin/export access as
for other credentials and never log or publish those records. Database recovery
from an older backup can restore earlier token state; account password changes
remain the existing emergency method for invalidating access and refresh tokens.

## Choose the existing proxy topology

**Caddy on the host:** use `Caddyfile.example` as the reverse-proxy portion of the existing site. Publish the backend only as `127.0.0.1:8000:8000`. The peer address seen inside Docker may be the Docker bridge gateway rather than `127.0.0.1`; inspect the socket peer in the actual deployment, then set `TRUSTED_PROXY_CIDRS` to that exact address (`/32` for IPv4, `/128` for IPv6). Do not assume a bridge subnet or trust all private addresses. The example overwrites forwarded identity headers with Caddy's direct client address and TLS scheme. If a CDN or another proxy precedes Caddy, explicitly configure that separate trust chain before preserving its client identity. See [Caddy's reverse proxy documentation](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy).

**Traefik in Docker:** adapt `traefik.compose.example.yml` to the deployed Traefik service, existing HTTPS/certificate configuration and an unused dedicated subnet. The example fixes Traefik's peer to `172.29.0.2` and trusts only that address. Replace the backend's existing `ports` section with no published port; adding a second Compose file can merge an old published port back in. Connect the backend to its existing database/Redis network as well as the proxy network. Do not enable `forwardedHeaders.insecure`; configure `forwardedHeaders.trustedIPs` only if there is another explicitly trusted upstream proxy. See Traefik's [entry point trust settings](https://doc.traefik.io/traefik/reference/install-configuration/entrypoints/) and [Docker routing configuration](https://doc.traefik.io/traefik/reference/routing-configuration/other-providers/docker/).

For either topology, expose only the intended proxy's HTTP/HTTPS ports publicly. Keep PostgreSQL, Redis, MailHog and the backend private; the checked-in development stack now binds their published ports to loopback. A physical development phone needs an explicitly chosen LAN bind address (`BACKEND_BIND_ADDRESS`) and appropriate local firewall access. Docker-to-Docker clients continue to use service names rather than those host bindings.

The backend discards forwarded IP and TLS headers from untrusted socket peers. With no `TRUSTED_PROXY_CIDRS`, requests are safe from forwarded-header quota spoofing, but proxied callers share the proxy's quota and HTTPS recognition is unavailable. Through a trusted peer, the backend walks `X-Forwarded-For` from the right and stops at the first untrusted address. Every trusted proxy must overwrite or correctly append verified identity headers and prevent clients from bypassing it. Do not set `TRUSTED_PROXY_CIDRS=0.0.0.0/0` or `::/0`.

## HTTPS headers and browser cookies

With `APP_ENV=production`, Django marks both CSRF and session cookies `Secure`
and adds `Strict-Transport-Security: max-age=31536000` to HTTPS responses,
including admin pages, error responses and CORS preflights. TLS recognition must
come from an actual HTTPS connection or the exact trusted proxy peer described
above; forwarded headers from an untrusted client cannot enable it. Browser
admin login and email-change confirmation therefore require HTTPS in production.
The existing reverse proxy remains responsible for HTTP-to-HTTPS redirects.

`SECURE_HSTS_SECONDS` can select a shorter initial rollout, for example `3600`,
before raising it to the one-year default. Browsers cache HSTS for the advertised
duration: keep this API hostname's TLS certificate valid, including during
recovery. Explicit `0` disables HSTS and must not be carried into the final
production configuration. `includeSubDomains` and `preload` are intentionally
disabled; this change does not opt other hosts into HSTS or submit a preload
request. `APP_ENV=development` and `APP_ENV=test` default to no HSTS and non-Secure
cookies for local HTTP; `DEBUG=True` alone does not weaken production cookies.

After a separately approved release, inspect HTTPS responses for HSTS and the
admin login page's `Set-Cookie` attributes without submitting credentials. Also
confirm the existing HTTP redirect, successful HTTPS admin login and CORS
preflight behavior. Proxy-generated responses and directly served static/media
files do not pass through Django; any HSTS policy for those must be applied at
the TLS proxy as a separately reviewed configuration change. See [Django's HTTPS
deployment guidance](https://docs.djangoproject.com/en/6.0/howto/deployment/checklist/#https).

## Browser CORS allowlist

Production browser responses permit exactly `https://flovers.app` and
`https://www.flovers.app` by default. `CORS_ALLOWED_ORIGINS` can replace that list
with comma-separated, exact HTTPS origins. Scheme, hostname and port matter;
paths, trailing slashes, URL credentials, wildcards, regular expressions and
`null`/`file://` origins are not accepted. An explicitly empty list denies all
cross-origin browser access. The old allow-every-origin setting is disabled,
including when `DEBUG=True`; setting an environment variable named
`CORS_ALLOW_ALL_ORIGINS` does not reopen it.

`APP_ENV=development` and `APP_ENV=test` default only to localhost and 127.0.0.1
on Vite's ports 5173 and 4173. Set an explicit development allowlist for a different
local port or LAN browser origin. Local origins are not included in production.
The legacy `https://pudelosha.github.io` origin is not trusted by default; add it
only if deliberately serving the website there, noting that CORS trusts the
whole origin and cannot restrict it to a `/Flovers/` repository path.

Cross-origin cookie credentials remain disabled. This policy does not add
`CSRF_TRUSTED_ORIGINS` or change the independent admin/CSRF checks. Native mobile
and ESP clients without an Origin header continue to use their existing JWT or
device authentication. CORS is a browser response-sharing policy, not an API
authentication mechanism or a replacement for request throttling: denied origins
receive no Access-Control-Allow-Origin header, rather than necessarily an HTTP
403. The public website's contact and account-deletion request form remains
supported from the approved origins. See the [django-cors-headers configuration
reference](https://github.com/adamchainz/django-cors-headers#configuration).

Before a separately approved release, check allowed and unlisted preflight
origins and the public contact form against the configured website origin.

If the running release lacks proxy trust, the owner can supply
`trusted_proxy_cidrs` when dispatching a LIGHT backend release. First verify the
actual proxy socket peer, private backend binding and proxy topology. The input
accepts only canonical, exact `/32` or `/128` peers (at most eight); hostnames,
broad networks, whitespace, duplicate peers and shell syntax are refused before
SSH and validated again on the host. An empty input preserves the existing
configuration. The selected value is applied consistently to web, worker and
Beat in the candidate's persistent release override, inside the normal protected
environment and exact-main CI gates. Existing running configuration is still
validated first; previous configuration/images are recorded for recovery. No
live environment file is edited in preparation and FULL behavior is unchanged.

## Public website support delivery

The anonymous contact form delivers only to the configured support inbox. Its
supplied sender address is unverified and is used only for a reply-to address and
the support record. It is never a delivery destination. Legacy `copy_to_user`
inputs are ignored, including when a submitter supplies an authenticated token
to the public endpoint. The website no longer offers the public copy checkbox.
Authenticated in-app Contact support and Report bug keep their existing optional
copy to the account's own address; request payloads cannot replace that address.

Admission uses the existing database-backed `AccountRateLimit` table, with HMAC
identifiers, ordered row locks and namespaces separate from account email limits:
5 submissions per hour and 20 per day per IP; 5 per hour and 10 per day per claimed
sender address; and 50 per hour and 200 per day across the public inbox. These are
fixed windows anchored at first use. Sender and inbox counters are reserved
together before persistence/delivery. Invalid forms and honeypots spend only the
IP allowance. SMTP failures still spend the allowance to bound retries. Limits
survive process changes/cache clears; storage errors fail closed with HTTP 503.
HTTP 429 includes a generic localized response and a conservative one-hour retry
hint. A daily allowance may remain exhausted after that hint.

This change needs backend deployment and website publication, with the backend
first so older public forms cannot request copies during rollout. It adds no
migration and requires no mobile update. The claimed email is not account
ownership proof: external account-deletion requests still require independent
ownership verification before any action. No automated account deletion is
performed by this contact endpoint.

## Owner-approved production deployment

Backend and website publication now require explicit owner dispatch on `main`, an exact revision/confirmation, successful component CI, and a protected environment review. Merging or pushing does not start production deployment. The workflows fail closed until separately approved environment protection and host prerequisites exist.

Follow [the production release and recovery runbook](PRODUCTION_RELEASE.md) for required GitHub settings, database/media backup evidence, capacity checks, controlled web/worker/Beat startup, durable rollback metadata and website artifact recovery. Preparing this code does not activate settings or authorize release.

Both backend modes bundle reviewed deployment/safety modules over the existing fingerprint-verified SSH path, require exact-main CI, protected approval and runtime readiness, and retain private recovery metadata. FULL additionally requires recent backup/restore evidence before migration downtime. LIGHT runs pending forward migrations once after draining writers, verifies completion, and uses direct startup commands without a second migration. Neither automatically reverses migrations or restores data. Database, Redis, proxy and data volumes are not removed.

CI and the Linux AMD64 Docker image use Python 3.12.16 and the same hashed Python dependency lock. CPU-only Torch/TorchVision wheels come from their official package pages; installs require hashes and binary wheels and run `pip check`. The shared recognition smoke check rejects GPU packages, exercises native CPU operators, and runs an actual prediction with Flovers' checked-in model and class mapping. It runs before the full PostgreSQL backend suite in CI and again inside the image build. Failed checks block publication/deployment. See [dependency maintenance](../backend/DEPENDENCIES.md) before changing versions.

The VPS still needs room for the incoming image alongside the active and previous images; retention limits accumulation but cannot guarantee enough space for every deployment. Keeping a previous image does not reverse database migrations or guarantee schema compatibility when rolling back.

The VPS needs Python 3.8+, Docker Compose with `up --wait --wait-timeout` support, and its existing GHCR pull credentials. PostgreSQL and Redis must already be running. The Django service is normally detected as `web`, `backend`, `api`, or `django`, or from a unique non-Celery application command. If detection is ambiguous, set the GitHub repository variable `BACKEND_SERVICE` to its actual Compose service name. All web/worker/beat writers must use the same backend image repository to be included; differently packaged or external writers require separate coordination. Optional profile services are included only when already running or explicitly selected as the Django service.

Before an approved FULL rollout, verify the runtime configuration and paired database/media backup and restore receipt. FULL applies pending migrations before starting web, worker and Beat. LIGHT blocks those migrations instead. Both have planned startup downtime. Pushes alone do not deploy.

A pull or settings-check failure leaves the current application running. A stop, migration, or startup failure fails the workflow and prevents subsequent deployment steps. In particular, failed migrations do not restart old application writers against a potentially changed schema; the backend can remain unavailable until the failure is resolved and the workflow is rerun. Migrations are not automatically reversed. Identity collisions described below are an example of data that needs an operator decision before retrying.

## Migrations and compatibility

`accounts.0002_email_case_insensitive_identity` first checks trimmed, lowercase identities. If accounts collide, it aborts with their account IDs before changing any email or deleting/merging any account. Resolve ownership and assign distinct addresses through an audited operator procedure, then retry. With no collisions, it normalizes existing emails and installs a database `Lower(email)` unique constraint. New registration and email changes normalize identities and return HTTP 400 when another request wins a uniqueness race. Do not run mixed old/new account writers across this migration.

`plant_instances.0005_plant_creation_receipts` adds durable creation receipts. Updated clients send one UUID `creation_key` per draft to `POST /api/plant-instances/`. The first successful transaction returns 201; an identical normalized retry returns the original result with 200 and creates no additional plant/reminders. Reusing the key with changed data returns 400; retry the original data or start a new draft/key. A deleted original plant cannot be resurrected by replay. Existing clients that omit the key remain accepted, but do not gain retry deduplication. Receipts, plant creation and generated reminders commit together. Receipts are retained until the account is deleted; any future retention policy must preserve the intended retry window.

Deploy the corresponding mobile update for logout/push and creation retry behavior. XLSX text exports now preserve application strings as literal cells and remove XML-invalid control characters; formula-looking names and notes do not execute as workbook formulas.

## IoT firmware rollout

Manual watering supports an optional `duration_seconds` integer from 1 to 300 on `POST /readings/devices/:id/pump-schedule/`. The task duration is returned in app task/status responses and `pump-next-task`. Automatic jobs do not use the manual task duration. Automatic runtime is configured separately (1-300 seconds, default 20). Universal firmware synchronizes supported runtime settings from the backend; legacy generated sketches compile `PUMP_RUN_MS` and require regeneration/upload when it changes. Already-installed firmware retains its existing values until updated. Legacy manual tasks without a duration use that firmware fallback.

Apply migration `readings.0008_manual_pump_duration` through the normal deployment. Upload newly generated firmware once to use configurable manual durations. It advertises `supports_manual_duration: true` when polling, after which `pump-status` enables the duration control in the app. Older firmware keeps its existing manual watering behavior; the backend refuses to deliver duration-bearing tasks to firmware without that capability. The app provides the duration control from both Readings and Plant details. Durations are stored with the task, preserved on retries, validated on the board, and included in its persistent cooldown reservation.

Regenerate and reflash devices to obtain the new retry, automatic pump claim, timing and TLS behavior; backend deployment alone cannot update installed firmware. Current generated firmware verifies HTTPS server certificates, requires a valid clock and includes the bundled Let's Encrypt ISRG Root X1/X2 trust anchors. For an issuer outside that trust chain, configure `IOT_TLS_CA_CERT` with the appropriate trusted CA PEM before generating firmware. Keep ingest/feed/pump URLs HTTPS. Do not disable certificate validation as a workaround for an incorrect clock or CA.

New firmware explicitly advertises manual task retry support and records manual execution receipts in flash. Automatic pump execution requires the new backend claim/cooldown protocol and an explicit compatible-firmware flag; legacy automatic behavior requires regeneration/reflash. Keep the matching firmware/backend rollout and existing device credentials coordinated. The default per-device quotas are ingest 60/hour, feed 120/hour, pump polling 120/hour and pump completion/claim 120/hour; invalid unauthenticated requests remain subject to the anonymous quota.
