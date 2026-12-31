# Progress

## 2026-12-20 — first diagnostic projection and review/export prototype

- Selected SafeBundle after checking existing support-bundle workflows and privacy research; see PROBLEM.md. TransitFeedWatch main code/tests and Docker scan passed, but GHCR rejected publication; preserve its verified image separately and treat publication as maintenance backlog, not success.
- Acceptance: (1) project one bounded explicit JSON capture, omit all seven seeded markers and retain six diagnostic checks; (2) preserve request equality using local aliases with no mapping exported; (3) deterministic preview and exact approved archive; (4) reject malformed/oversized/changed input and never overwrite an existing result.
- Implemented CLI, strict projection and export validation, private atomic no-clobber output, synthetic fixture and comparator, tests, reproducible instructions and two-version CI.
- Local: Python 3.12.16, 25 tests passed; Ruff F/E9, compileall, synthetic CLI comparator verified. No remote publication/CI yet; no real user, real diagnostics, auto-collection or upload.
- Next: verify repository creation/branch/CI and integrate only green changes. Then assess a narrowly scoped capture adapter on an authorized backend with actual user review. Do not claim privacy guarantees or release based on synthetic evidence alone.

## 2026-12-20 — bounded ASGI capture, recipient verification and delivery

- Prior slice merged PR #1, main 9ac92bbeacab8be6ef36040266be1a7fac630892; exact main CI https://github.com/Mahad-afk/SafeBundle/actions/runs/50641519384 passed both Python versions.
- Acceptance: (1) bounded opt-in ASGI capture of HTTP status/lifecycle and explicit dependency errors, complete groups and honest omitted/in-flight counts, no content; (2) strict recipient verification of unchanged approved archive with optional independently trusted digest, zero extraction; (3) end-to-end synthetic 503 and 200 incident demo, regression tests; (4) pinned non-root offline image, smoke and critical scan, checksum/image-ID recovery evidence.
- Implemented process-local session, explicit error hook, capture window schema and verification CLI; added concurrency, cancellation, capacity, changed receipt and reissued-archive regressions. Documented exact workflow and limitations. No live service, real records, automatic uploads, or user pilot.
- Local Python 3.12.16: 44 tests pass; Ruff F/E9, compileall, comparator, ASGI capture/export/verify and config syntax checks. Actual Docker/Trivy unavailable locally; CI must prove these. GHCR dispatch deliberately opt-in after previous separate project package denial.
- Branch feature/http-capture-verification: run PR and main CI, verify exact tested image artifact and gate. Next: pilot only with authorized maintainer, consider optional real service integration based on evidence, retain explicit capture and no remote export endpoint.

## 2026-12-28 — response trailers and localhost integration

Main b116eb1 passed 44 unit tests and the checked-in comparator. A loopback Uvicorn 0.52.1 service on Python 3.12.16 received two synthetic POSTs (503 and 200). The review recorded both completed requests with zero skipped, omitted the fixture URI and fake markers, and the exported archive passed verification against its independently computed SHA-256. This exercise used synthetic records on localhost.

Added ASGI trailer completion tracking. A missing, partial, or failed final trailer send after a 200 response keeps the final event at warning. A successful final trailer send restores normal completion. Three regression cases failed on the baseline; the updated suite passed all 46 tests, compileall and the deterministic fixture comparison locally.

## 2026-12-29 — local React review and Windows fixture portability

- Rechecked main df947fb; main CI 52329513339 passed Python 3.10/3.13 and CLI container smoke/critical scan; publication was skipped by design. No open PRs.
- Acceptance: (1) demo/upload returns exact CLI review, bounded bytes, no raw markers or external network; (2) explicit digest-bound ZIP export and no-extraction verification, changed bytes rejected; (3) accessible React timeline and approval reset, browser end-to-end on Windows/Linux; (4) LF fixture attributes, binary Windows file reads and Windows core/evaluator gate.
- Implemented separate localhost FastAPI adapter, React TypeScript review UI, API and Chromium regression suites and Windows CI. Core CLI and container gates remain intact.
- Local git clone and npm registry lookup failed DNS; no local checkout/dependency resolution or browser test. Exact-head CI and generated dependency lock are required before merge. No release, hosting or pilot claimed.

- First branch CI: Windows core and Linux API 5/5 passed; Linux npm audit reported zero vulnerabilities. TypeScript 7 rejected the untyped CSS side-effect import (TS2882); added Vite client type declarations and moved lock evidence ahead of the build. Recheck latest head before integration.

- Follow-up branch 39b84cb: Linux built Chromium workflow passed (push run 52453602069, job 162265364498); Windows core 46 cases, 2 POSIX-only skipped, evaluator 6/6 and zero retained markers passed on prior exact head, and Windows API 5/5 passed. Generated npm lock has 71 package entries including root; checked direct versions, registry origins, integrity fields and Windows bindings. Check in lock and switch to npm ci; final exact-head checks still required.

## 2026-12-29 — post-merge verification and local request bounds

- Rechecked exact main d11cc059: [core and container CI](https://github.com/Mahad-afk/SafeBundle/actions/runs/52453996194) and [Windows/Linux UI CI](https://github.com/Mahad-afk/SafeBundle/actions/runs/52453996149) both passed; GHCR dispatch skipped intentionally. No competing open PRs or issues.
- Acceptance: reject ambiguous security-sensitive headers; cancel stalled body reads within a total deadline without partial output; maintain existing byte-identical preview/export/verify and browser behavior while moving bounded CPU work off the async event loop.
- Added three API regressions and request-body deadline, duplicate header rejection, worker-thread projection/export/verification. Local git clone failed DNS; exact-head CI is required before merge. No registry publication, web container, deployment or pilot claimed.

## 2026-12-29 — fail-closed browser digest checks and verification retry

- PR #5 merged as 6c60d409; exact main [core/container](https://github.com/Mahad-afk/SafeBundle/actions/runs/52567081959) and [Windows/Linux UI](https://github.com/Mahad-afk/SafeBundle/actions/runs/52567082082) CI both passed.
- Acceptance: browser independently hashes review and archive response bytes, refuses inconsistent digests before approval/download, checks verification receipt consistency, and permits a failed verification to be retried or explicitly cleared. Added actual Chromium regression scenarios for altered preview/export/receipt responses and wrong-to-correct expected digest.
- Direct Git checkout hit a certificate error; reconstructed the exact main files through the GitHub connector and verified each Git blob hash. Local Python 3.12.16 core 46/46 and API 8/8 passed, including the pinned web dependencies in a clean virtual environment; Ruff F/E9 and compileall passed. The synthetic evaluator passed 6/6 with no retained markers. The pinned npm lock installed, TypeScript/Vite built and audit reported zero vulnerabilities. Chromium is unavailable locally: Playwright browser download returned 403 and the system launcher has no executable. The exact-head Windows/Linux browser workflow must pass before merging.
- No external transmission, new runtime dependency or public deployment. Browser digest checks are consistency checks, not producer authentication.

## 2026-12-30 — separate local web image

- PR #6 merged as 5f94bd9e after exact-head Windows/Linux browser CI 52567744935 and core/container CI 52567744934 passed; no requested reviews or review threads. Post-merge CI 52683469640/52683469646 was still running at the start of this slice.
- Acceptance: keep the existing local-only bind and CLI image, package built assets and web runtime with no private build context, run the full synthetic HTTP and Chromium workflow in a non-root read-only container, and fail on critical vulnerabilities.
- Added separate image and Dockerfile-specific input allowlist, loopback smoke, reusable browser test and CI gate. Native Linux host networking is deliberately not network isolation; Windows native setup remains supported. Local git checkout failed DNS and Docker is not installed; image and browser execution must be verified on exact-head CI before integration. No package push, public deployment or pilot.

## 2026-12-30 — web smoke preconditions

- On the PR #7 baseline, a failed socket inspection still reached Docker, and optimized Python silently removed HTTP assertions. Both regressions failed locally before the changes.
- Abort if the port cannot be inspected or Python disables assertions. Linux tests use temporary commands and never start Docker. The free-port control still reaches the stub.
- Python 3.12: 29 tests passed in the core and smoke test files. Synthetic evaluation retained 6/6 checks and zero seeded markers in the review and archive. Bash syntax passed. Real container and browser validation remain with CI.

## 2026-12-31 — checked web image recovery

- Rechecked main e4967ec: both exact main workflows 52727009375/52727009378 passed. PR #8 exact head d4324c7 passed workflows 52793655604/52793655663, with no requested reviews or review threads and a clean merge state; merged as 31fffe0. Post-merge core workflow 52904940944 passed; UI workflow 52904940994 was still running at the start of this slice.
- Acceptance: export the exact scanned web image, refuse changed archive bytes or an existing target tag, restore and check image identity and HTTP smoke in CI; retain only the checked main artifact for one day.
- Added Linux shell helper, five stub-Docker regression tests, recovery gate and main-only artifact upload. All five new tests and Bash syntax passed locally on Python 3.13.5. Docker is unavailable and GitHub DNS failed locally; real image recovery, complete regression suite and artifact delivery require exact-head CI. No GHCR attempt, public deployment or real-user pilot.
