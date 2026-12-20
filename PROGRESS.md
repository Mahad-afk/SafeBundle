# Progress

## 2026-12-20 — first diagnostic projection and review/export prototype

- Selected SafeBundle after checking existing support-bundle workflows and privacy research; see PROBLEM.md. TransitFeedWatch main code/tests and Docker scan passed, but GHCR rejected publication; preserve its verified image separately and treat publication as maintenance backlog, not success.
- Acceptance: (1) project one bounded explicit JSON capture, omit all seven seeded markers and retain six diagnostic checks; (2) preserve request equality using local aliases with no mapping exported; (3) deterministic preview and exact approved archive; (4) reject malformed/oversized/changed input and never overwrite an existing result.
- Implemented CLI, strict projection and export validation, private atomic no-clobber output, synthetic fixture and comparator, tests, reproducible instructions and two-version CI.
- Local: Python 3.12.16, 25 tests passed; Ruff F/E9, compileall, synthetic CLI comparator verified. No remote publication/CI yet; no real user, real diagnostics, auto-collection or upload.
- Next: verify repository creation/branch/CI and integrate only green changes. Then assess a narrowly scoped capture adapter on an authorized backend with actual user review. Do not claim privacy guarantees or release based on synthetic evidence alone.
