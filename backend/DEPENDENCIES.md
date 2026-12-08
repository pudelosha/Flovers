# Reproducible backend dependencies

`requirements.in` lists direct application and test dependencies.
`requirements.txt` is the generated lock: it pins their complete dependency
tree and records SHA-256 hashes. CI and the production image install this same
file, including the test tools, with:

```sh
python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
python -m pip check
python scripts/check_recognition.py
```

Use Python **3.12.16**, recorded in `.python-version` and the Docker base image.
The image is also pinned by digest. The release target is Linux AMD64, matching
the VPS and GitHub runner; the lock also includes Windows-specific dependencies
for development with Python 3.12. macOS/ARM deployments require a separately
validated lock and image.

The initial lock preserves all 82 package versions from the successful backend
deployment of commit `4aa974e`, including `torch==2.15.0+cpu` and
`torchvision==0.29.2+cpu`. It is a reproducibility change, not a framework upgrade.

The two `--find-links` locations expose only the official CPU Torch and
TorchVision wheels. Other dependencies resolve from PyPI. There is no general
secondary package index or separate unpinned Torch installation. Hash checking
rejects unexpected artifacts; wheel-only installation avoids resolving hidden
source-build dependencies. See [pip's secure-install guidance](https://pip.pypa.io/en/stable/topics/secure-installs/).

## Updating the lock

Use **uv 0.13.8** in a separate tooling environment (`python -m pip install
uv==0.13.8`). It is needed only to update the lock, not to build or run Flovers.
From `backend/`, edit `requirements.in`, then run:

```sh
uv pip compile requirements.in --python-version 3.12.16 --universal \
  --generate-hashes --emit-index-url --emit-find-links --no-build \
  --output-file requirements.txt
```

This retains compatible versions already in the output file. To deliberately
update one package, append `--upgrade-package PACKAGE`; use `--upgrade` only for
an intentional full dependency update. Update the Torch/TorchVision pair together
in `requirements.in`. Review the lock diff, install it in a fresh environment,
then run the recognition check and full tests. Commit both dependency files.
The resolver's [compile documentation](https://docs.astral.sh/uv/pip/compile/)
describes these options.

When changing Python, update `.python-version`, the Docker tag/digest, and the
compile command's Python version together, regenerate the lock, and validate the
Linux image. Do not regenerate the lock during a deployment or install extra
floating dependencies afterward.

## Required release checks

### CI reporting tools

`requirements-ci.in` and its generated hashed `requirements-ci.txt` lock add
pytest-cov/coverage.py only to test environments. Their pytest and shared
dependency versions are constrained by `requirements.txt`, so adding reporting
cannot silently upgrade application dependencies. CI installs both locks in a
single wheel-only, hash-checked command, then runs `pip check`:

```sh
python -m pip install --require-hashes --only-binary=:all: -r requirements.txt -r requirements-ci.txt
python -m pip check
```

The Docker image continues to install only `requirements.txt`; coverage tools are
not runtime dependencies. After updating the application lock, regenerate the CI
overlay with the same uv version and review both locks for consistency:

```sh
uv pip compile requirements-ci.in --python-version 3.12.16 --universal \
  --generate-hashes --emit-index-url --no-build --output-file requirements-ci.txt
```

Use `uv --system-certs` where the workstation requires its OS certificate trust
store. Do not disable TLS verification. Coverage is configured in `.coveragerc`;
see [quality checks](../.github/QUALITY_CHECKS.md) for report commands and scope.

### Application and image validation

The backend quality workflow installs the lock, checks dependency compatibility,
then runs `scripts/check_recognition.py`. The script rejects GPU builds and
NVIDIA/CUDA/Triton packages, executes a compiled TorchVision CPU operator, loads
Flovers' actual configured weights and class mapping, and preprocesses an image
through `predict_topk`. It checks that predictions have valid classes, ranks and
finite probabilities. It needs no database, credentials or model download.

Model/migration checks, deployment safeguards, and the full backend suite on
PostgreSQL 16 must also pass before the production image build can start. The
Docker build repeats the same recognition check inside the final image, after
the application and model artifacts have been copied. A failure blocks image
publication and therefore VPS deployment.

To exercise application behavior locally without production services:

```sh
DJANGO_SETTINGS_MODULE=app.ci_settings python -m pytest
```

The local SQLite fallback skips PostgreSQL-only lock/concurrency tests. Those
run in CI. Set `CI_DATABASE_URL` to a disposable loopback `flovers_ci` database
to exercise them locally; see [quality checks](../.github/QUALITY_CHECKS.md).

No database migration, mobile rebuild, or new VPS environment variable is needed
for this dependency change. These checks run on build runners, avoiding extra
recognition-model processes alongside the live app on the 20 GB VPS.

### Recognition request limits

Authenticated recognition uploads accept one static JPEG, PNG or WebP, up to
5 MiB, 20 million pixels and 8192 pixels on either edge. Oversized files are
rejected while streaming; decoding happens outside the web process. Mobile
camera/gallery recognition photos are reduced to 1920 pixels before upload.
Recognition does not save these images as plant or journal photos.

Atomic database budgets allow five attempts per account per minute, thirty per
hour and ten per source IP per minute. PostgreSQL session advisory locks allow
only one recognition worker across web processes; busy requests receive 503
with Retry-After rather than entering a queue. This requires direct PostgreSQL
connections or session pooling; transaction-mode connection pooling is not
supported. SQLite development uses an OS file lock on the local host.

Each job runs in a short-lived child process with a 20-second wall deadline.
Linux additionally enforces 15 CPU seconds, no core dumps, a 384 MiB address-space
limit while decoding untrusted images, and 256 MiB allocation headroom above the
loaded Torch/model address space during inference. Trusted model loading has its
own memory baseline; 384 MiB is not an overall model RSS limit. The child uses one
Torch/BLAS thread, receives no application credentials and is killed if its web
parent dies. Windows development retains the byte, pixel, admission and wall-time
limits; Linux-specific OS protections are exercised by the backend CI lane.

Settings prefixed RECOGNITION_ can lower upload, pixel and timeout limits. Rate
budgets have bounded configuration ranges in app/settings.py. 429 responses
indicate exhausted budgets; busy/time-limited workers return 503. Internal model
exceptions are logged server-side and never included in API responses. The
success payload and legacy probability/confidence fields remain unchanged.


## Targeted security maintenance (2026-12-08)

The hashed production/CI locks now resolve `filelock==4.3.3` and
`setuptools==84.2.1`. Security floors in `requirements.in` prevent a later
resolution from silently returning to the affected versions. Other backend
package versions, including Django and the CPU Torch/TorchVision pair, are
unchanged. Both a clean Python 3.12.16 environment (the pinned release runtime)
and the existing Windows runtime must pass dependency/model checks. See the
[filelock advisory](https://github.com/advisories/GHSA-22wc-j8c9-7gxg) and
[setuptools advisory](https://github.com/advisories/GHSA-xmj3-9gf7-h52w).

The same maintenance change updates the mobile/website npm locks for affected
Babel, parser, networking and build packages. Both now resolve i18next 26.7.2;
the website resolves React Router/DOM 7.18.7 and Vite 7.3.8. Mobile CLI packages
are aligned to 20.1.2, replacing their old XML parser dependency. A narrowly
scoped Firestore override selects gRPC-JS 1.14.7 while leaving the native
Firebase packages unchanged. React and React Native versions are unchanged.
The i18next major update is intentional: its patched release starts at 26.3.4.
A behavioral regression exercises resource merging without shared built-in
corruption in both frontend suites. See the
[i18next advisory](https://github.com/advisories/GHSA-6jcc-5g8w-32mx) and
[router advisory](https://github.com/advisories/GHSA-x8j4-g9rr-8j87).

A fresh OSV scan of these locks found no advisories for the backend or website.
Four mobile packages still carry advisories and must not be reported as fixed:

| Package | Dependency path and reason for deferral |
| --- | --- |
| `decode-uri-component` 0.2.2 | React Navigation uses CommonJS `query-string` 7, which calls this as a function. The patched 0.5.1 package is ESM; forcing it under the old CommonJS consumer would break parsing. Follow the upstream navigation/query-string transition; malicious percent-encoded inputs remain a risk. |
| `glob` 7.2.3 | React Native/codegen, Jest 29, rimraf and coverage tooling retain the old API. The patched major changes callback-based APIs. Do not globally override it to 14. The reported issue concerns absolute ignores when a working path contains braces; use trusted source trees and ordinary workspace paths. |
| `image-size` 1.2.1 | Metro 0.83 consumes the old default callable API. Patched 2.x changes that API. Upgrade Metro with the supported React Native toolchain rather than overriding its image parser. Metro processes build assets; uploaded plant/journal images are decoded elsewhere. Do not bundle untrusted assets. |
| `minimatch` 9.0.9 | The TypeScript ESLint parser pins this major; patched 11.x needs a coordinated tooling upgrade. Its glob escape/resource-exhaustion advisories remain open. Project globs and lint inputs should remain trusted. |

These are tracked compatibility constraints, not assertions that exploitation
is impossible. Re-query advisories before release; findings and patched versions
can change. No blanket npm `--force`, legacy peer-dependency mode, framework
upgrade, advisory suppression or disabled quality gate is used.

Validation includes clean locked installs, dependency compatibility, real CPU
recognition, backend tests, frontend unit tests, mobile TypeScript/ESLint, native
CLI configuration, Android production JS/asset bundling, website production
build and desktop/mobile browser smoke tests. Hosted Linux/PostgreSQL and native
Android emulator/build gates still apply before release; a JS bundle is not an
APK or native E2E result. Local PostgreSQL/compiler-dependent skips must remain
visible and cannot be accepted as CI success.

This broader maintenance change requires new backend, website and mobile builds
to reach users. It introduces no database migration. Release/publication is a
separate owner-approved action; no production service or data is touched by the
local update or its synthetic tests.
