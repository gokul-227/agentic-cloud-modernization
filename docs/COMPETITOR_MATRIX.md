# Competitor matrix

Evidence: `docs/research/evidence/*.md` (collected 2026-12-05 from public pages and docs; OpenHands also from its MIT source). Technical layer: `docs/research/evidence/technical-reverse-engineering.md`.

Legend: ● confirmed strong · ◐ confirmed partial · ○ absent or not found · ? not researched. "Confirmed" means a public source states it; see the evidence file for the URL.

## Capability coverage

| Capability (spec module) | AWS Transform | GitHub Copilot | Devin | OpenHands | CAST Highlight | Starko | **Our target** |
|---|---|---|---|---|---|---|---|
| Multi-tenant org/workspace, RBAC (M1) | ● workspace RBAC, 4 roles | ● enterprise→org→repo policy | ● RBAC, SSO/SCIM, service users | ◐ enterprise control plane | ◐ portfolio roles | ◐ workspace RBAC | ● 12 roles, policy inheritance |
| SCM integrations (M2) | ◐ GitHub/GitLab/Bitbucket (continuous) | ● GitHub only | ● GH/GL/BB/ADO incl. self-hosted | ● GH/GL/BB | ○ no native connector | ◐ GitHub | ● GH first, then GL/BB/ADO |
| Cloud account connectors (M2) | ● AWS only, two-party approval | ○ | ○ | ○ | ○ | ○ | ● AWS, Azure, GCP |
| Ticket/chat integrations (M2) | ○ | ◐ issues, Slack/Teams via connectors | ● Slack, Teams, Linear, Jira | ● Slack, Jira, Linear | ◐ Jira | ● Slack, email, widget, social | ● |
| Repo indexing / knowledge graph (M3) | ◐ legacy code docs | ◐ Spaces, memory | ● DeepWiki with diagrams | ◐ skills/context | ◐ pattern scan, no graph | ◐ repo learnings | ● persistent graph + wiki |
| Application assessment & scoring (M4) | ◐ 7Rs, business case | ○ | ○ | ○ | ● health, debt, cloud maturity, 5R | ○ | ● original scoring model |
| Multi-cloud target architecture (M5) | ○ AWS only | ○ | ○ | ○ | ◐ service suggestions 5 clouds | ○ | ● 3 designs + comparison + IaC |
| FinOps / cost (M6) | ◐ TCO in assessment | ○ | ○ | ◐ LLM cost tracking | ◐ green/CO2 | ◐ per-run cost ledger | ● inventory, waste, forecast |
| Migration planning & waves (M7) | ● discovery→waves→rehost | ○ | ○ | ○ | ◐ wave sequencer | ○ | ● any-to-any, approval-gated |
| Issue → PR software factory (M8) | ◐ transformations → PR | ● cloud agent, draft PR | ● sessions → PR | ● automations | ○ | ● reproduce→fix→evidence→PR | ● |
| AI code review (M8) | ○ | ● effort levels | ● Devin Review | ◐ template | ○ | ● risk rubric + revise loop | ● |
| Multi-agent orchestration (M9) | ◐ job/plan/tasks | ◐ custom agents | ● modes, workflows | ● SDK, sub-agents, ACP | ○ | ● crews ≤5 | ● 18 specialist agents |
| Model choice / BYO model (M9) | ○ | ● BYOK, local | ◐ modes | ● any LiteLLM model | ○ | ◐ enterprise | ● provider gateway |
| Isolated sandbox per task (M10) | ◐ customer-side build | ● sandbox / Actions / self-hosted | ● VM snapshots | ● Docker/remote workspaces | n/a | ● per-run microVM (inferred) | ● container now, microVM later |
| Default-deny egress (M10/M14) | ? | ◐ bypassable, misses MCP | ● security profiles | ◐ | n/a | ◐ | ● enforced incl. MCP |
| Data-engineering intelligence (M11) | ◐ SQL Server→PG | ○ | ◐ Databricks integration | ○ | ○ | ○ | ● Spark/Airflow/dbt/Glue |
| Customer feedback → PR (M12) | ○ | ○ | ○ | ○ | ○ | ● full loop | ● same loop + infra/data |
| Incident / SRE agent (M13) | ◐ AWS Health deadlines | ○ | ◐ PagerDuty triage | ◐ CI-fix template | ○ | ◐ page errors | ● |
| SCA / OSS risk (M14) | ○ | ● dependency check | ◐ security scans | ○ | ● fingerprint SCA, licences | ○ | ● |
| HITL approvals (M14) | ● standard vs critical | ● no self-merge | ● approval cards | ● confirmation policy | n/a | ● owners merge only | ● tiered approvals everywhere |
| Self-hostable | ○ | ◐ runners only | ◐ devbox only | ● fully | ◐ local scanner | ◐ enterprise | ● control plane + execution |
| MCP server / public API | ● MCP 19 tools | ● | ● REST, WS, MCP, Terraform | ● SDK, REST/WS | ● REST, MCP | ● MCP OAuth | ● REST + MCP |

## Pricing reference (public, 2026-12-05)
| Product | Model |
|---|---|
| AWS Transform | Migration/Windows/mainframe agents free; custom and continuous $0.035 per agent-minute |
| GitHub Copilot | Free; Pro $10; Pro+ $39; Max $100; Business $19/seat; Enterprise $39/seat; AI credits |
| Devin | Free; Pro $20; Max $200; Teams $80 flat; Enterprise ACU by quote |
| OpenHands | OSS free; Teams $500/mo for 10 users; Enterprise custom |
| CAST Highlight | Per application, roughly $6.8k (1 app) to ~$475k (1,000 apps)/yr (approximate) |
| Starko | Free tier with $20/mo AI usage; paid tiers in-app only |

## Where nobody competes
No product closes the loop **signal → assessment → multi-cloud design → governed change (code, IaC, data) → PR → approval** across AWS, Azure and GCP. Each competitor owns one segment:
- AWS Transform: migration, AWS only.
- CAST: assessment, recommends but never changes code.
- Copilot, Devin, OpenHands: code changes, blind to cloud and cost.
- Starko: feedback to code, application code only.
