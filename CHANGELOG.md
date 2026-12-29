# Changelog

## v0.2.4 — 2026-12-29

- Reject redirects, partial HTTP bodies, malformed list rows and missing health status. Disclose capped diagnostic inputs and refuse tag deletion on incomplete listings. Expand paging, post-check and configuration coverage.

## v0.2.3 — 2026-12-29

- Add bounded `secret set --stdin` input, retain hidden prompts and legacy `--value` compatibility, and warn about command-line exposure on stderr. Reject invalid or conflicting stdin before unlocking the credential store.
- Default current setup examples to TLS certificate verification and clarify encrypted-store scope and legacy plaintext cleanup.
- Clarify current audit persistence boundaries and retain historical verification evidence.

- Add layered PR/push CI, weekly full/compatibility runs, and full release checks with verified wheel artifacts.

## v0.2.2 — 2026-12-27

- Fixed execution failures and unknown outcomes being returned with a successful MCP envelope. Governance completes on the original result before one SDK conversion; the operation executes once.
- Explicit legacy list/text failure carriers preserve JSON shapes while recording truthful error/unknown audit summaries and avoiding false undo records. Ordinary business lists, nested item errors and literal text remain successful.
- Added direct and actual stdio regressions for outcome flags, audit results, a single durable intent, one execution, success boundaries and raw value compatibility. Authorization, durable-intent enforcement, budgets and undo policy are unchanged.

## v0.2.1 — 2026-11-14

- Clarify low-scoring MCP tool selection, input parameters, and result semantics in the published tool schema; preserve existing operations.

## v0.2.0 — 2026-11-05

- Expand to 39 governed MCP/CLI tools for project, repository, artifact, tag, vulnerability, quota, GC, replication and retention operations.
- Add bounded job logs, measured pagination truncation and explicit failed probes.
- Add guarded artifact scan, tag creation and exact mutable-tag deletion; preserve unknown outcomes on asynchronous work or lost responses.
- Limit Docker build context and image copies to package source and packaging files.
- Add GitHub CI for tests, lint, security scan and build.

## 0.1.0

- Initial local development version; not published.
