# Product gap analysis

| Gap in market | Who leaves it open | Our answer | Module |
|---|---|---|---|
| Multi-cloud target designs with honest trade-offs | AWS Transform (AWS-only), everyone else absent | Three parallel designs (AWS/Azure/GCP), service-mapping KB with non-equivalence notes, cost from official price APIs | M5, M6 |
| Assessment that ends in a change, not a slide | CAST recommends only | Every finding can become a task → sandboxed fix → PR | M4 → M8 |
| Infra / IaC / data changes from the same agent loop | Starko, Copilot, Devin are app-code only | One task model for app code, Terraform, SQL/Spark/dbt | M8, M11, M5 |
| Cost visibility per agent task | Devin ACUs opaque | Per-run cost ledger shown before and after each run, budgets | M6, M9 |
| Enforced egress control incl. MCP/tool processes | Copilot's firewall bypassable by its own docs | Network policy at sandbox boundary, not in-process | M10, M14 |
| Fully self-hostable control plane + execution | Devin brain is SaaS-only; Copilot GitHub-only | Same images deploy to customer VPC | M10, M14 |
| Incident → corrective PR across cloud + code | partial everywhere | Monitoring connectors + incident agent + IaC/code PRs | M13 |
| Data engineering modernization | absent (AWS Transform: SQL Server→PG only) | Pipeline discovery, lineage, Spark/SQL optimization PRs | M11 |

Gaps where we are behind and must not overclaim: mainframe transformation (AWS Transform), 94M-component SCA fingerprint DB (CAST), IDE products (Copilot/Devin), session replay capture (Starko), certifications (all hold SOC 2 or similar; we hold none).
