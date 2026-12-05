# Phase 2A report — Product Review engine (2026-12-05)

Re-scoped with the owner: the first value a customer gets is an end-to-end **Product Health Review** for a product at any stage (idea → mature), with quick setup and no sandbox. Code is read, never executed.

## Inputs (quick setup)
- Requirements / idea text (paste).
- Code archive upload (.zip, ≤ 50 MB; read in memory, never extracted; zip-slip, symlink, bomb and size guards; vendor/build dirs skipped).
- Public GitHub repository snapshot by URL (fixed hosts only; size-capped stream).
- Next: GitHub App (private repos), one-click read-only cloud roles (AWS CloudFormation / Azure / GCP), optional customer-CI GitHub Action.

## Review areas and how each is analysed
| Area | Deterministic analyzers | AI (model gateway) |
|---|---|---|
| Requirements | missing sections (users, problem, scope, acceptance, metrics, NFRs), vague wording | refined, testable requirements |
| Architecture | CI, observability, health probes, pinned images | target architecture + migration steps |
| Cloud | IaC presence, public buckets/DBs, open ingress, encryption | managed-service design for AWS/Azure/GCP |
| Features | — | new / enhanced feature suggestions |
| Bugs | tests present, swallowed errors, mutable defaults, float money, complexity | code-level issues in key files |
| Security | 15 secret/injection/crypto/TLS/JWT/XSS rules (secrets redacted), EOL runtimes, root containers, OSV.dev known vulnerabilities | hardening gaps |
| Code quality | large files, long functions, duplication, TODO debt, README | refactoring |
| Performance | N+1 queries, blocking sleeps, K8s requests/limits | scaling |
| Cost | gp2→gp3, untagged billable resources | right-sizing guidance (no invented prices) |

Scores: each analysed area starts at 100 and loses points per distinct problem by severity (repeated hits of one rule grow up to 2×; AI findings weighted by confidence ≤ 0.8). Areas not analysed show "—", never a made-up score. Coverage (AI model used or why not, dependency check status) is shown on every report.

## Verified
- API tests: **35 passed** (12 new: analyzers incl. traversal/garbage archives, secret redaction, mocked OSV; end-to-end review via API; tenant isolation of sources/reviews; read-only role cannot add sources).
- Web: lint, type-check, 6 tests, static build.
- Live run on OWASP NodeGoat (public, intentionally vulnerable): 96 files, 380 pinned packages checked against OSV (42 vulnerable), Groq `openai/gpt-oss-120b` produced summary, AWS target architecture, refined requirements and 11 AI findings; 68 findings total. Screenshot: `phase2-review-report.jpeg`.

## Known gaps / blockers
- Cloudflare Workers AI fallback: the stored `CLOUDFLARE_API_TOKEN` lacks the Workers AI permission (auth error). Groq works.
- Reviews run in the API process; a separate worker comes with the job queue.
- Private repositories need the GitHub App registration (owner action).
