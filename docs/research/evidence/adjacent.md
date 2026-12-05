# Adjacent competitors: brief evidence (Phase 0)

Researched 2026-12-05 from public sources only: vendor sites and web search results. Many of the search results are vendor-written or affiliate comparisons, so treat competitive claims and third-party prices as unverified. **[C]** means stated on the vendor's own page. **[3P]** means a third-party source.

## FinOps
**Vantage**: multi-cloud cost reporting, allocation without heavy tagging (vendor claim), and tiered plans by tracked spend. Third-party sources disagree on the entry price ($30 to $50 a month) [3P]. https://www.vantage.sh/blog/cloudzero-alternative
**CloudZero**: unit-cost allocation of cloud and AI spend to products, features and customers. No public pricing; each customer is quoted [3P]. https://www.cloudzero.com/blog/vantage-alternatives/
**Infracost**: cost estimates for Terraform before deployment, shown in PRs and CI. Free tier, a Cloud tier of about $50 a month, and Enterprise [3P]. https://toolradar.com/compare/cloudzero-vs-infracost
→ For us: cost-in-PR checks for IaC changes, unit-cost allocation, and showing agent runs as a cost line. (M6)

## IaC and governance
**Spacelift**: multi-IaC orchestration (Terraform, OpenTofu, Terragrunt, Pulumi, CloudFormation, Ansible, Kubernetes), OPA policies and drift detection. The legacy free plan ended 2026-03-31 [C]. https://spacelift.io/blog/env-zero-vs-spacelift
**env0 (env zero)**: IaC lifecycle control plane, an OPA policy catalog, cost governance, and codification of unmanaged resources. It partnered with CloudQuery, and AI features sit in its upper tier [C]. https://www.env0.com/solutions/env0-enterprise
**Firefly**: cloud asset inventory, IaC coverage mapping, unmanaged-resource detection, and drift remediation that generates IaC [C]. https://www.firefly.ai/terraform-cloud-vs-firefly-vs-env0-vs-spacelift
→ For us: policy-as-code gates on agent PRs, drift detection, and codifying ClickOps resources into IaC. (M5, M14, M13)

## Cloud architecture
**Cloudcraft (Datadog)**: live scans that auto-diagram AWS, Azure, GCP, OCI and vSphere (strongest on AWS and Azure), with cost/budget overlays and an infrastructure overlay [C]. https://docs.datadoghq.com/datadog_cloudcraft/
**Hava**: auto-generated diagrams for AWS, Azure, GCP and Kubernetes, with a security-group view, cost estimates, version history and drift alerts. Has an API/CLI, CI/CD integration and a self-hosted option [C]. https://www.hava.io/
→ For us: diagrams generated from discovered inventory, with cost and security overlays and history diffs. (M5)

## Migration
**AWS Migration Hub / Application Discovery Service**: Migration Hub has been closed to new customers since 2025-11-07. AWS points users to AWS Transform [3P/C]. https://technologymatch.com/blog/aws-migration-hub-azure-migrate-google-cloud-which-tool-to-use-in-2026
**Azure Migrate**: discovery, assessment and business cases, now with an Azure Copilot migration agent. Free for 180 days per machine [C/3P]. https://azure.microsoft.com/blog/introducing-the-new-azure-migrate-a-hub-for-your-migration-needs/
**Google Migration Center**: an AI-assisted platform for discovery, cost estimation and planning, free apart from the resources used [C]. https://cloud.google.com/products/cloud-migration
→ For us: agentless discovery, dependency mapping, a 6R/7R assessment, a business case with TCO, and wave planning, all cloud-neutral. (M4, M7)

## AI code review
**CodeRabbit**: AI PR reviews in the PR, CLI and IDE, learning from feedback, pre-merge checks and one-click fixes. Upper tiers add unit-test generation, blast-radius and architecture-impact review, and security merge blocking. Has an MCP server and API, and a coding agent at $1 per credit. Prices: $24, $48 and $72 per user per month (annual), plus Enterprise with self-hosting. Free for open source [C]. https://www.coderabbit.ai/pricing
→ For us: a reviewer agent with blast-radius and security gates, and learned review preferences. (M8, M14)

## Product feedback
**Productboard (Spark)**: a feedback hub plus an AI agent called Spark. Spark draws on feedback, strategy docs, competitive intel and the codebase to write specs and roadmaps, with credit-metered AI [C]. https://www.productboard.com/spark/
**Enterpret**: a feedback intelligence layer. It builds a unified taxonomy of themes tied to accounts and revenue, with no roadmap features. Not priced per seat; custom pricing [C, from a competitor's comparison page]. https://www.enterpret.com/vs/productboard
→ For us: a revenue-weighted feedback taxonomy that drives spec generation, feeding the Starko-style factory loop. (M12)

## SRE agents
**Datadog Bits AI SRE**: starts an investigation automatically when an alert fires. The Bits AI Dev Agent proposes code fixes, and one-click actions cover Slack and Jira [C]. https://www.datadoghq.com/blog/bits-ai-sre/
**Resolve.ai**: an agentic AI SRE that investigates across code, infra and telemetry and produces PRs and remediation. Customers include Coinbase, DoorDash and Zscaler. Enterprise pricing on request [3P]. https://betterstack.com/community/comparisons/bits-ai-vs-resolve-ai/
**AWS DevOps Agent**: GA. Autonomous incident investigation, learned investigation skills, and mitigation plans with validate and revert steps. Integrates with Datadog through MCP [C]. https://aws.amazon.com/devops-agent/features/
→ For us: alert-triggered investigation, RCA with evidence, a remediation PR with a rollback plan, and learned runbooks. (M13)

## Data
**Monte Carlo**: data and AI observability. The "Bayes" AI teammate detects and fixes issues, groups alerts into issues with a likely cause, monitors agents, and offers an MCP server and Agent Toolkit [C]. https://montecarlo.ai/
**Atlan**: an active metadata catalog and context layer for AI. Connectors to 80+ systems, lineage, governance and certification, context agents that auto-document, and an MCP server [C]. https://atlan.com/
→ For us: pipeline observability with RCA agents, and lineage and catalog as context for data-modernization agents through MCP. (M11)

## Cross-cutting takeaways
- Every category is converging on the same pattern: an "agent proposes, human approves" flow plus an MCP server plus credit-metered AI.
- None of these products covers the full loop from feedback or incident or cost signal through an infra or code change, verified evidence, and governed merge across cloud, IaC, data and application code. That full loop is our wedge.
