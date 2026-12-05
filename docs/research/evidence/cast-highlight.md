# CAST Highlight: competitor evidence (Phase 0)

Researched 2026-12-05, read-only, public pages only. No sign-up, trial, or authenticated UI was used. I used one browser tab, with the page's own `fetch` on public same-origin pages. I did not download any proprietary assets (PPTX/PDF/ZIP links were noted but not opened).

## Sources (all visited 2026-12-05)
- https://www.castsoftware.com/highlight (overview)
- https://www.castsoftware.com/highlight/capabilities
- https://www.castsoftware.com/highlight/pricing
- https://www.castsoftware.com/imaging (CAST Imaging, brief)
- https://doc.casthighlight.com/ (docs index / nav)
- https://doc.casthighlight.com/gettingstarted
- https://doc.casthighlight.com/software-health/
- https://doc.casthighlight.com/software-resiliency/
- https://doc.casthighlight.com/software-agility/
- https://doc.casthighlight.com/software-elegance/
- https://doc.casthighlight.com/definition-roar-index/
- https://doc.casthighlight.com/business-impact/
- https://doc.casthighlight.com/cloud-maturity/
- https://doc.casthighlight.com/cloudmaturity/ (pattern catalog)
- https://doc.casthighlight.com/feature-focus-cloudready-effort-estimate/
- https://doc.casthighlight.com/portfolio-advisor-cloud-automated-smart-way-segment-application-portfolio-cloud-migration/
- https://doc.casthighlight.com/feature-focus-cloud-migration-wave-advisor/
- https://doc.casthighlight.com/feature-focus-custom-portfolio-segmentation/
- https://doc.casthighlight.com/open-source-safety/
- https://doc.casthighlight.com/software-composition-in-highlight-how-open-source-component-detection-works/
- https://doc.casthighlight.com/feature-focus-green-impact-score-calculation/
- https://doc.casthighlight.com/greenpatterns/
- https://doc.casthighlight.com/feature-focus-enhanced-technical-debt-estimates/
- https://doc.casthighlight.com/product-tutorials-third-party-tools/automated-code-scan-command-line/
- https://doc.casthighlight.com/faq/
- https://doc.casthighlight.com/mcp
- https://doc.casthighlight.com/feature-focus-ai-assistant-ask-cast/
- https://doc.casthighlight.com/agenticreadiness
- https://doc.casthighlight.com/feature-focus-domain-surveys/
- https://doc.casthighlight.com/extensions
- Docs search result listings: `/?s=green+impact+score`, `/?s=business+impact+survey`, `/?s=cloud+maturity+score`

## Product summary and target customers
CAST Highlight is a SaaS tool for rapid, portfolio-level analysis of an organization's custom applications. A local "Code Reader" or CLI scans source code on the customer's machine. Only metric files are uploaded, never source. Application owners also answer web surveys. The portal combines both inputs into scores for Software Health (Resiliency, Agility, Elegance), Cloud Maturity (blockers and boosters), Open Source Safety / SCA, Green Impact, AI Opportunity, and Agentic Readiness, plus technical debt and effort estimates. It also offers portfolio segmentation "advisors" (5R cloud strategy, migration waves, and custom segmentations) and benchmarks.

Targets (confirmed by marketing copy and case studies): CIOs, portfolio managers, enterprise architects, M&A/tech due-diligence teams, and cloud migration programs. Named cases include Mercer, Liberty Mutual, and Broadridge.

CAST Imaging (brief): a separate product that builds deterministic architecture, call-graph and data-access maps across 450+ languages, frameworks and databases. It verifies changes against ISO 5055 and exposes this context to AI agents through MCP ("headless via MCP"). Deployment options are self-hosted or SaaS ("Imaging Express"). It works at deep single-application level, while Highlight works across the whole portfolio.

## Capability inventory
| Capability | Description | Evidence | Status |
|---|---|---|---|
| Local code scan (Code Reader GUI and CLI) | Scans locally and produces CSV metric output with anonymized IDs, uploaded over HTTPS. Source code never leaves the machine. | /gettingstarted, /faq/ | confirmed |
| CLI / Docker / CI scanning | `HighlightAutomation.jar` (v6.0.14) with options such as `--sourceDir`, `--workingDir`, `--technologies`, `--ignoreDirectories`, `--gitUrl`/`--gitToken`/`--gitType`, `--propertiesPath`, `--skipUpload`. Also ships as a Docker image. Supports Azure DevOps pipelines. | /automated-code-scan-command-line/ | confirmed |
| Technology coverage | Docs say 40+ technologies, marketing says 50+. Scan speed: about 150k LOC of Java in under 5 minutes, 1M LOC in under 1 hour. | /faq/, capabilities | confirmed |
| Software Health | Health = straight average of Resiliency, Agility, Elegance. Thresholds: Health <53 red, 53–75 orange, >75 green. Resiliency 65/87. Agility 54/69. Elegance 39/70. | /software-health/ etc. | confirmed |
| Per-file pattern scoring | Each file starts at an ideal score that is reduced for each detected "code insight". The percentage lost classifies the file (about 25% lost is green, 50% orange, 75% or more red). Results aggregate per health factor. | /faq/ | confirmed |
| ROAR index | Risk ranking: `ROAR = ((100−Res)*7 + (100−Eleg)*2 + (100−Agil)*1)/10 * BusinessImpact/100` | /definition-roar-index/ | confirmed |
| Technical debt | Sum over code insights of occurrences × per-insight fix effort. 700+ insights. Effort template is customizable (min/hour/person-day) and supports Recompute. API returns minutes. | /feature-focus-enhanced-technical-debt-estimates/ | confirmed |
| Maintenance estimates | COCOMO II–based maintenance guidance and backfired function points. | capabilities, docs nav | confirmed (formula not read) |
| Business Impact survey | Weighted average of answers covering failure impact (disruption, revenue, image, customer confidence), audience, user count, alignment with tech direction, FTEs, and releases per 12 months. Weights are customizable per portfolio. | /business-impact/ | confirmed |
| Custom and domain surveys | Customizable application surveys, domain-level surveys (text, numeric, single and multiple choice, mandatory flags), bulk import/export, and survey campaigns. | /feature-focus-domain-surveys/, /gettingstarted | confirmed |
| Cloud Maturity index | Average of Cloud Scan (blockers and boosters in code) and Cloud Survey (organizational questions). Range 0–100. | /cloud-maturity/ | confirmed |
| Blocker/booster catalog | 216 patterns in 20 categories (156 blockers, 60 boosters) across 19 technologies. Each has a criticality level (Critical to None). | /cloudmaturity/ | confirmed |
| Cloud effort estimate | Sum of blocker occurrences × unit remediation effort, in man-days. Template is customizable. Blockers can be excluded. | /feature-focus-cloudready-effort-estimate/ | confirmed |
| Cloud native service recommendations | Best-fit PaaS on AWS, Azure, Google, Oracle, IBM. Container insights, multi-cloud readiness, VMware exit path, VS Code extension. | capabilities | confirmed (marketing) |
| Portfolio Advisor for Cloud (5R) | Rehost/Refactor/Rearchitect/Rebuild/Retire. Point-based scoring over Business Impact, Cloud Scan, Health, OSS Safety, and complexity. Ties are broken in that order. Manual override, Save, roll-back, Excel export. Shown as a parliament chart and bubble chart. | portfolio-advisor page | confirmed |
| Cloud Migration Wave Advisor | Wave 1 Quick Wins / 2 Core Cloud / 3 Long-Term Bets / 4 Pursue Later. Uses BI, cloud segment, maturity, effort vs 0.5 FTE, technology (mainframe vs distributed), and DB. | wave advisor page | confirmed |
| Custom segmentation | Portfolio Managers define their own point-based segmentations (template generator). Downloadable configurations are available on the marketplace. | custom segmentation, /extensions | confirmed |
| SCA / Open Source Safety | Safety = average of Security (CVE count weighted by severity), License (low/med/high risk counts), and Obsolescence (version gap to latest). Each scored 0–100. | /open-source-safety/ | confirmed |
| OSS detection | SHA-256 file fingerprints with temporal anteriority. Knowledge base described as 94M+ components / 9B+ fingerprints (marketing now says 100M+). Crawls GitHub, GitLab, Maven, npm, NuGet, PyPI, Packagist, RubyGems, crates.io. | SCA detection page | confirmed |
| SCA extras | SBOM import/generation, CISA KEV, OSSIDB weaknesses, license rulebooks and compatibility, safe-version recommender, transitive dependency graph, proprietary component governance, email alerts for new CVEs. | docs nav titles | confirmed (titles only) |
| Green Impact | Score = average(Green Scan, Green Survey). Scan = average across technologies, each a weighted mix of pattern occurrences and LOC. 21 patterns, 4 categories, 15 technologies. CO2 estimator (beta, SCI/ISO 21031). | green score page, /greenpatterns/ | confirmed |
| AI Opportunity / Agentic Readiness | AI code boosters and LLM service suggestions. Agentic Readiness uses 42 survey-style criteria in 7 categories with weighted answer choices. | /agenticreadiness, capabilities | confirmed |
| Ask CAST / MCP server | MCP server with 30+ meta-tools on top of the REST API. Uses an API key and domain ID. Example tools: `get_portfolio_summary`, `get_app_highlights`, `get_agentic_readiness`. In-app chat runs on it. Microsoft Teams via Copilot Studio. | /mcp, ask-cast page | confirmed |
| Benchmarks and trends | Benchmarks against 10,000+ apps. Snapshots over time (quarterly cadence recommended). | capabilities, /faq/ | confirmed |
| Extensions marketplace | GitHub/Bitbucket/Azure DevOps/Jira automation, Kiro Power, GitHub Action, segmentation configs, keyword scans, custom indicators. | /extensions | confirmed |
| Exports / API | REST API, plus XML/Excel export of raw data. | /faq/ | confirmed (API reference not read) |
| UI languages | English, French, Chinese, Japanese. | /faq/ | confirmed |

## End-to-end workflow
1. **Onboard:** a Portfolio Manager is activated by email and sets the password policy. They create domains (business or technical) and applications, and invite users with roles: Portfolio Manager, Domain Contributor, Application Contributor, Result Viewer.
2. **Campaign:** the manager defines a campaign scope (which apps, which contributors) and customizes the surveys.
3. **Connect/scan:** a contributor downloads the Code Reader (Windows GUI) or CLI/Docker (Windows/Linux/macOS, JDK 17+). The scan runs locally on a folder or Git URL and can exclude technologies or folders. The tool remembers exclusions for later scans. The resulting CSV is uploaded, or uploaded automatically from CI.
4. **Survey:** the contributor answers the Business Impact, Cloud, Green, and Agentic surveys.
5. **Analyze:** the portal computes health, cloud, SCA, green, AI, and debt metrics, and shows benchmarks and drilldowns down to individual files and code insights.
6. **Act:** the manager clicks "Compute" on the advisors (5R, waves, custom) and reviews blockers with fixes, effort estimates, and safe OSS versions. Tickets can be raised via Jira extensions (assumed via marketplace).
7. **Review/approve:** the manager overrides segments by hand and saves them (roll-back is available), exports to Excel, and briefs executives (Result Viewer role). Snapshots are repeated quarterly or per sprint to track trends.

## Agent/automation model
- The "agent" is a deterministic local static scanner, not an LLM agent. There is no planning or code modification.
- The only AI is Ask CAST. Its 2024 version was OpenAI GPT-3.5 with a CAST-provided key, configured by the Portfolio Manager. It is now an MCP server over the REST API, consumable by external agents (Claude, Gemini, Copilot, Kiro).
- Human-in-the-loop: advisors recommend, and humans override and save. All effort and segmentation models are editable templates.
- Memory: historical snapshots per application. Scan configuration is persisted per application.

## Integrations and supported technologies
- 40–50+ languages. Cloud scan covers 19 technologies. Green scan covers 15.
- Git: GitHub, GitLab, and on-prem Git via the CLI.
- CI: Azure DevOps, a GitHub Action, and Docker.
- Marketplace: GitHub, Bitbucket, Azure DevOps, Jira.
- IDE: VS Code extension. Browser extension for SCA.
- Cloud target catalogs: AWS, Azure, GCP, Oracle, IBM.
- AWS Transform "Portfolio Advisor" integration (docs title).
- Microsoft Cloud Accelerate Factory advisor.
- MCP clients. Microsoft Teams.

## Inferred architecture and tech stack (inferences labeled)
- Confirmed: multi-tenant SaaS with a client-reserved cloud hosted on AWS, Azure, or GCP, and EU/US data residency choice. ISO 27001. A Java-based scanner (jar) and a REST API.
- Inferred: the scanner uses per-technology analyzers with regex/AST pattern rules. It emits per-file pattern counts and LOC. Scores are recomputed server-side, which is why customizing the effort template triggers a portfolio-wide "Recompute".
- Inferred: segmentation is a rules engine (criteria → points per segment → argmax with tie-break order), configurable as JSON/Excel templates distributed through the marketplace.
- The docs site is WordPress (`wp--skip-link`, `/?s=` search, comment forms). I did not analyze bundles.

## Public APIs/CLI/SDK surface
- CLI: `java -jar HighlightAutomation.jar` with the flags listed above. Results upload to the SaaS unless `--skipUpload` is set.
- REST API: token-based. Technical debt is returned in minutes. Full reference not reviewed.
- MCP: env `HIGHLIGHT_API_KEY`, `HIGHLIGHT_DOMAIN`, `MCP_URL` (for example `https://demo.casthighlight.com/mcp`). 30+ meta-tools.

## Pricing and packaging (public page)
- Tiers are by number of applications: 25 / 100 / 250 / 500 / 1000 / >1000 (contact sales).
- Complete edition (Core, Ask CAST, AI, Cloud, SCA, Green, SBOM Manager): about $44k/€41k per year for 25 apps, up to about $475k/€440k for 1000 apps. These figures are read off a garbled price toggle and are approximate.
- Cloud Insights only and SCA Insights only: about $31k–$33k for 25 apps, up to about $332k–$356k for 1000 apps.
- Single application: $6.8k / €6.3k per year (Complete).
- One subscription per portfolio. Auto-renewal with 60-day notice. Concierge customer-success service included.
- 14-day trial with a pre-loaded sample portfolio (not used).

## Security, compliance and data handling claims
- ISO 27001.
- Source code is never uploaded. Only anonymized metric CSVs (file IDs such as `Id_123`, decoded in the portal) are sent, over HTTPS with 256-bit encryption in transit.
- Hosting region choice: Europe or USA.
- Account lockout after 3 failed logins.
- SaaS only, with no on-prem option for Highlight. CAST Imaging can be self-hosted.
- Data retention policy and notifications exist (docs title).

## UX patterns worth matching (in our own words)
- Portfolio bubble charts with selectable axes and bubble size (for example cloud effort vs FTEs) to find under-resourced apps.
- Segment distribution shown as a semicircle "seat" chart. Clicking a segment filters the bubble chart.
- Every recommendation is overridable with Save and Reset-to-computed. Every model has a "customized" badge plus Recompute.
- Red/orange/green thresholds on every index. Benchmark percentile against peers.
- Public, filterable pattern catalogs (blockers, boosters, green patterns, agentic criteria) with criticality and per-technology detail.
- Role-scoped views: executives get read-only portfolio views, contributors see only their own apps.
- Conversational Q&A over portfolio data, with suggested executive questions.

## Limitations and gaps
- Pattern-level static analysis only. There is no deep call graph or data flow (that is CAST Imaging). The FAQ admits that code insights are symptoms, not confirmed defects.
- No code changes or remediation automation. It produces recommendations only.
- Surveys need manual effort, and their subjectivity affects BI, Cloud, Green, and Agentic scores.
- No native SCM connector in the core product (FAQ). Integration relies on the CLI or marketplace extensions.
- SaaS only. The Code Reader GUI is Windows-only.
- Thresholds and weights are partly proprietary. The full methodology lives in a PPTX deck I did not open.
- Ask CAST depended on an OpenAI key supplied by CAST, and is slower on large portfolios.

## Build list (mapped to MASTER_SPEC modules)
1. Local/air-gapped scanner CLI and container that emits metrics only, never code, with anonymized file IDs. **M3, M14**
2. Per-technology pattern rule engine (code insights) with per-file decrement scoring. **M3, M4**
3. Health indices (Resiliency, Agility, Elegance, Health) with configurable thresholds. **M4**
4. Technical-debt engine: occurrences × editable per-rule effort, with Recompute. **M4**
5. Business-context survey builder (application and domain level, weighted answers, campaigns, bulk import/export). **M1, M4**
6. Risk composite (ROAR-like) that weights code risk by business impact. **M4**
7. Cloud blocker/booster catalog with criticality, exclusions, and effort-to-remediate. **M5, M7**
8. Cloud Maturity index = scan score combined with survey score. **M5**
9. Rule-based 5R/6R advisor (points per segment, tie-break, override, roll-back, export). **M7**
10. Migration wave planner (quick wins through modernize-first). **M7**
11. Custom segmentation designer with shareable templates. **M4, M7**
12. Target service recommender across AWS, Azure, GCP, OCI, and IBM. **M5, M6**
13. SCA: fingerprint/manifest detection, CVE/KEV, licenses, obsolescence, safe-version advice, SBOM import/export, transitive graph. **M14, M3**
14. Green score (pattern scan plus survey) and CO2 estimate per SCI. **M6, M4**
15. AI opportunity and agentic-readiness assessment (weighted criteria). **M4, M8**
16. Portfolio dashboards: bubble charts, segment charts, benchmarks, trends over snapshots. **M4**
17. RBAC (portfolio manager, domain/app contributor, viewer) and domain hierarchy. **M1, M14**
18. REST API plus MCP server exposing portfolio intelligence to agents. **M2, M9**
19. CI integrations (GitHub Action, Azure DevOps, Docker) and Jira ticketing. **M2, M13**
20. Our differentiator beyond Highlight: connect findings to agentic remediation (fix blockers and upgrade OSS automatically, in sandboxes). **M8, M9, M10**
