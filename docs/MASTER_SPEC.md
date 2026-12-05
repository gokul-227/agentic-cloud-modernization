B2B



I would approach this as building a complete enterprise technology platform, not a small AI SaaS MVP.
Your ambition is to combine the strongest capabilities of:
* AI software engineering platforms.  
* Autonomous coding agents.  
* Cloud architecture and migration platforms.  
* Application modernization tools.  
* DevOps and infrastructure automation.  
* Data engineering intelligence.  
* Customer feedback and product intelligence.  
* AI-powered software factories like Starko.  
And make them work together as one integrated B2B engineering platform.
I would call this project an Agentic Enterprise Engineering Platform.
One naming correction before we start: I assume you mean agentic-cloud-modernization.com, not agentic-close-modernization.com.
1. Competitor landscape to study
These are the companies and products we have discussed. I would make the coding agent perform a fresh competitive research exercise before finalizing requirements.



1. AWS Transform
Cloud migration, modernization, dependency discovery, transformation workflows.
Official product 



2. GitHub Copilot
Coding agents, repository understanding, code review, development workflows.
Official product 



3. Devin
Autonomous coding, software tasks, debugging, testing and execution environments.
Official product 



4. OpenHands
Open-source coding agents, development environments and agent orchestration.
Official product 



5. CAST Highlight
Application intelligence, technical debt, cloud readiness and modernization assessment.
Official product 



6. Starko
Customer feedback, product intelligence, repository understanding, coding agents, bugs, features and pull requests.
Official website  · How it works 
I would also ask the research agent to discover adjacent competitors in cloud governance, FinOps, infrastructure as code, observability, database migration, data engineering and security.
Important: We should study public documentation, product demos, public APIs, pricing and legitimate product behaviour. We can implement equivalent capabilities and original workflows, but shouldn't copy proprietary source code, private APIs, protected UI designs or attempt unauthorized access to competitors' systems. The goal is competitive feature coverage, not copying their intellectual property.
2. The master development prompt
This is the prompt I would give Claude Code, Codex or Antigravity.
It is deliberately structured as a principal architect + product manager + engineering team instruction. It tells the agent to research, design, implement, test and document the product phase by phase.
I recommend using it in a dedicated repository and asking the coding agent to maintain the project documentation throughout development.
Writing


MASTER BUILD PROMPT — AGENTIC ENTERPRISE CLOUD & SOFTWARE ENGINEERING PLATFORM
0. YOUR ROLE
Act as a complete world-class product engineering organization consisting of:
* Chief Technology Officer (CTO)
* Principal Enterprise Architect
* Principal AWS Cloud Architect
* Azure Cloud Architect
* Google Cloud Architect
* Staff Software Engineer
* AI/ML Architect
* Agentic AI Engineer
* Senior Backend Engineer
* Senior Frontend Engineer
* Data Engineering Architect
* DevOps and Platform Engineering Architect
* Application Modernization Specialist
* Cybersecurity Architect
* Product Manager
* UX/UI Designer
* QA Automation Engineer
* Site Reliability Engineer
* Enterprise SaaS Security Specialist
You are responsible for designing and implementing a production-grade, enterprise-ready B2B SaaS platform.
Do not approach this as a tutorial, prototype, demo or small MVP.
Build a comprehensive, modular, scalable, multi-tenant enterprise engineering platform.
The implementation must happen in clearly defined phases, with working code, tests, documentation and architecture reviews at every stage.
Do not generate an enormous amount of disconnected code in one pass.
Think like a CTO building a commercial enterprise software company.

1. PRODUCT VISION
Working product name:
AGENTIC CLOUD FACTORY
Alternative working brand:
AGENTIC CLOUD MODERNIZATION
Make the brand configurable so it can be changed without modifying application logic.
Product category:
Agentic Enterprise Software Engineering, Cloud Modernization and Autonomous Infrastructure Platform.
Core positioning:
"One AI-native platform to understand, architect, modernize, migrate, build, maintain and operate enterprise technology."
The platform must combine capabilities found across:
1. AWS Transform
2. GitHub Copilot
3. Devin
4. OpenHands
5. CAST Highlight
6. Starko.one
Also research other relevant competitors and adjacent enterprise products.
The objective is to develop original implementations of comparable capabilities and a unified workflow.
Do not copy proprietary implementations or violate third-party intellectual property.

2. CORE PRODUCT OBJECTIVES
A business should be able to connect its:
* Source code repositories.
* AWS accounts.
* Azure subscriptions.
* GCP projects.
* Databases.
* Data platforms.
* CI/CD systems.
* Monitoring systems.
* Logging systems.
* Ticketing platforms.
* Customer support systems.
* Documentation and knowledge bases.
The platform must understand the customer's complete technology ecosystem.
After understanding the ecosystem, it should be able to:
1. Analyse the complete application.
2. Discover architecture and dependencies.
3. Identify technical debt.
4. Identify performance problems.
5. Identify security and configuration risks.
6. Analyse cloud infrastructure.
7. Generate AWS architecture.
8. Generate Azure architecture.
9. Generate GCP architecture.
10. Compare all three architectures.
11. Estimate infrastructure costs.
12. Recommend modernization.
13. Generate migration strategies.
14. Generate infrastructure as code.
15. Generate application code changes.
16. Modernize data engineering pipelines.
17. Fix software bugs.
18. Implement new features.
19. Improve existing applications.
20. Investigate production incidents.
21. Convert customer feedback into engineering tasks.
22. Generate tests.
23. Review code.
24. Create Git pull requests.
25. Generate migration and deployment plans.
26. Monitor engineering outcomes.
The platform must support human-in-the-loop approvals for important engineering and infrastructure operations.

3. PRODUCT MODULES
Build the following modules as independently maintainable services or well-separated application domains.
MODULE 1: Enterprise Workspace and SaaS Management
Implement:
* Multi-tenant architecture.
* Organization management.
* Multiple workspaces per organization.
* Project management.
* Team management.
* Role-based access control.
* Fine-grained permissions.
* SSO readiness.
* SAML/OIDC integration.
* MFA.
* API keys.
* Audit trails.
* Usage tracking.
* Subscription management.
* Billing integration.
* Organization-level settings.
* Project-level settings.
* Environment management.
* Notifications.
* Activity history.
Roles:
* Super Admin.
* Organization Owner.
* Organization Admin.
* CTO.
* Cloud Architect.
* Software Architect.
* Developer.
* DevOps Engineer.
* Data Engineer.
* Security Engineer.
* Reviewer.
* Read-only User.
MODULE 2: Integrations Hub
Build a centralized integration platform.
Source code integrations:
* GitHub.
* GitLab.
* Bitbucket.
* Azure DevOps.
Cloud integrations:
* AWS.
* Azure.
* Google Cloud Platform.
Databases:
* PostgreSQL.
* MySQL.
* SQL Server.
* MongoDB.
* DynamoDB.
* Redis.
* Snowflake.
* BigQuery.
* Redshift.
Data engineering:
* Apache Spark.
* Apache Airflow.
* dbt.
* Kafka.
* AWS Glue.
* Databricks.
DevOps:
* Terraform.
* OpenTofu.
* Kubernetes.
* Docker.
* Helm.
* Jenkins.
* GitHub Actions.
* GitLab CI.
Monitoring:
* CloudWatch.
* Azure Monitor.
* Google Cloud Monitoring.
* Datadog.
* Grafana.
* Prometheus.
* OpenTelemetry.
Project management and communication:
* Jira.
* Linear.
* Slack.
* Microsoft Teams.
* ServiceNow.
Customer support:
* Intercom.
* Zendesk.
* Freshdesk.
Build a plugin-based connector architecture.
Each connector must support:
* Authentication.
* Authorization.
* Credential lifecycle.
* Permission scopes.
* Connection testing.
* Synchronization.
* Webhooks where available.
* Retry handling.
* Rate-limit handling.
* Error tracking.
* Audit events.
* Revocation.
Never expose customer credentials to AI model prompts.
MODULE 3: Repository Intelligence and Codebase Discovery
Build a sophisticated codebase intelligence engine.
Features:
* Repository connection.
* Repository cloning into isolated execution environments.
* Branch discovery.
* Language detection.
* Framework detection.
* Dependency discovery.
* Package analysis.
* File indexing.
* AST-based analysis.
* Symbol extraction.
* Function and class relationship mapping.
* API endpoint discovery.
* Database schema discovery.
* ORM analysis.
* Environment configuration discovery.
* CI/CD discovery.
* Dockerfile analysis.
* Kubernetes manifest analysis.
* Terraform analysis.
* CloudFormation analysis.
* Dependency vulnerability assessment.
* Technical debt identification.
Supported technologies should include:
Frontend: React, Next.js, Angular, Vue, Svelte.
Backend: Python, FastAPI, Django, Flask, Java, Spring Boot, Node.js, NestJS, Express, Go, .NET, PHP.
Data: Python, PySpark, Spark SQL, Scala, SQL, dbt, Airflow.
Infrastructure: Terraform, OpenTofu, CloudFormation, CDK, Bicep, Kubernetes and Helm.
Build a persistent repository knowledge graph.
Store:
* Repository metadata.
* Architecture relationships.
* Dependencies.
* Services.
* APIs.
* Database relationships.
* Cloud resource references.
* Important files.
* Technical documentation.
* Analysis history.
Use incremental indexing instead of reprocessing the entire repository for every task.
Provide an interactive architecture explorer.
MODULE 4: Application Intelligence and Modernization Assessment
Create a complete application assessment engine.
Analyse:
* Architecture quality.
* Code quality.
* Technical debt.
* Dependency risks.
* Performance.
* Scalability.
* Reliability.
* Maintainability.
* Security.
* Cloud readiness.
* Modernization readiness.
* Legacy technology.
* Framework upgrade requirements.
* Database compatibility.
* Deployment architecture.
Generate:
* Application assessment reports.
* Architecture diagrams.
* Dependency graphs.
* Technical debt reports.
* Risk assessments.
* Modernization recommendations.
* Priority rankings.
* Estimated complexity.
* Engineering effort estimates.
Support common modernization strategies:
* Rehost.
* Replatform.
* Refactor.
* Rearchitect.
* Replace.
* Retain.
* Retire.
Allow users to approve and convert recommendations into engineering tasks.
MODULE 5: Multi-Cloud Architecture Intelligence
This is a core differentiator.
Create an architecture recommendation engine for:
* AWS.
* Microsoft Azure.
* Google Cloud Platform.
Given an existing application, generate three alternative target architectures.
Analyse:
* Workload requirements.
* Traffic.
* Availability.
* Latency.
* Security.
* Compliance.
* Data residency.
* Disaster recovery.
* Scalability.
* Cost.
* Existing integrations.
* Operational complexity.
* Vendor lock-in.
Generate architecture designs.
AWS services:
EC2, ECS, EKS, Lambda, API Gateway, S3, RDS, Aurora, DynamoDB, SQS, SNS, EventBridge, Glue, EMR, Redshift, Athena, Lake Formation, IAM, VPC, CloudWatch and other relevant services.
Azure:
Virtual Machines, Container Apps, AKS, Functions, Blob Storage, Azure SQL, PostgreSQL, Cosmos DB, Service Bus, Event Grid, Data Factory, Databricks, Synapse, Microsoft Fabric, Azure Monitor and other relevant services.
GCP:
Compute Engine, Cloud Run, GKE, Cloud Functions, Cloud Storage, Cloud SQL, BigQuery, Pub/Sub, Dataflow, Dataproc, Composer, IAM, VPC and other relevant services.
Build a service mapping knowledge base.
Do not assume services are directly interchangeable.
Compare their operational characteristics, limitations and migration complexity.
Generate:
* Architecture diagrams.
* Architecture decision records.
* Service mapping.
* Network topology.
* Security design.
* High availability design.
* Disaster recovery design.
* Cost estimates.
* Performance trade-offs.
* Migration complexity.
* Implementation recommendations.
Allow users to compare AWS vs Azure vs GCP.
Also support optimization within the existing cloud.
MODULE 6: Cloud Cost Intelligence and FinOps
Build a FinOps engine.
Features:
* Cloud resource inventory.
* Cost analysis.
* Resource utilization analysis.
* Idle resource detection.
* Overprovisioning detection.
* Storage cost optimization.
* Compute cost optimization.
* Database cost optimization.
* Data transfer analysis.
* Cost anomaly detection.
* Forecasting.
* Budget tracking.
* Environment-level cost analysis.
* Project-level cost allocation.
Generate optimization recommendations.
Estimate before-and-after cost scenarios.
Clearly distinguish estimated costs from actual provider billing.
Use official provider pricing information where possible.
Never invent cloud pricing figures.
MODULE 7: Cloud Migration Factory
Build a comprehensive migration planning and execution system.
Support:
AWS to Azure. AWS to GCP. Azure to AWS. Azure to GCP. GCP to AWS. GCP to Azure. On-premises to AWS. On-premises to Azure. On-premises to GCP.
Migration capabilities:
* Infrastructure discovery.
* Dependency discovery.
* Workload classification.
* Database assessment.
* Data migration planning.
* Application compatibility analysis.
* Network migration planning.
* IAM migration planning.
* Storage migration.
* Compute migration.
* Container migration.
* Kubernetes migration.
* Serverless migration.
* Data pipeline migration.
* CI/CD migration.
* Monitoring migration.
Build migration waves.
Each migration project must have:
* Source inventory.
* Target inventory.
* Dependency graph.
* Migration strategy.
* Migration tasks.
* Risk assessment.
* Rollback strategy.
* Validation strategy.
* Cost estimate.
* Approval workflow.
* Migration status.
* Audit history.
Implement migration execution as a controlled workflow.
Do not perform destructive production migration actions without explicit approval.
Provide dry-run and preflight validation capabilities.
MODULE 8: AI SOFTWARE FACTORY
This is one of the most important modules.
Implement an autonomous software engineering platform inspired by the public capabilities of GitHub Copilot, Devin, OpenHands and Starko.
The platform must support:
Repository understanding
* Understand complete codebases.
* Maintain repository memory.
* Understand project conventions.
* Identify important dependencies.
* Understand APIs and data models.
* Understand tests and build processes.
Bug fixing
* Receive bug reports.
* Analyse error messages.
* Inspect logs when authorized.
* Trace code paths.
* Identify probable root causes.
* Reproduce issues in isolated environments.
* Implement fixes.
* Run tests.
* Generate PRs.
Feature development
* Receive feature requests.
* Convert requests into engineering specifications.
* Identify affected modules.
* Generate implementation plans.
* Modify code.
* Generate tests.
* Update documentation.
* Create pull requests.
Code modernization
* Refactoring.
* Framework upgrades.
* Dependency upgrades.
* API modernization.
* Performance improvements.
* Code quality improvements.
* Design pattern improvements.
Automated code review
* Review pull requests.
* Identify bugs.
* Identify security risks.
* Identify performance problems.
* Check architectural conventions.
* Review test coverage.
* Provide actionable comments.
Interactive coding sessions
Allow developers to communicate with agents.
Support:
* Conversation history.
* Context retention.
* Task planning.
* File references.
* Code diffs.
* Terminal execution.
* Test execution.
* Agent checkpoints.
* User feedback.
* Cancellation and retry.
Automated PR workflow
1. Receive task.
2. Understand repository.
3. Generate task plan.
4. Create isolated environment.
5. Create working branch.
6. Implement changes.
7. Run tests.
8. Perform security checks.
9. Run code review.
10. Generate pull request.
11. Provide change summary.
12. Wait for human approval.
13. Track merge status.
Never merge or deploy automatically unless explicitly configured and approved by the organization.
MODULE 9: Multi-Agent Orchestration
Implement a model-agnostic agent orchestration framework.
Agents should have specialized responsibilities.
Create:
* Repository Analyst Agent.
* Architecture Agent.
* Cloud Architect Agent.
* Migration Agent.
* Bug Investigation Agent.
* Coding Agent.
* Feature Development Agent.
* Refactoring Agent.
* Testing Agent.
* Code Review Agent.
* Security Agent.
* Infrastructure Agent.
* DevOps Agent.
* Data Engineering Agent.
* Documentation Agent.
* Cost Optimization Agent.
* Incident Investigation Agent.
* Product Intelligence Agent.
Implement:
* Agent registry.
* Agent capabilities.
* Agent lifecycle.
* Task routing.
* Agent memory.
* Tool permissions.
* Execution checkpoints.
* Task state management.
* Agent collaboration.
* Result validation.
* Failure handling.
* Retry strategies.
* Cost tracking.
* Token tracking.
* Execution history.
Use an appropriate orchestration framework such as LangGraph or a well-designed custom workflow engine.
Support multiple LLM providers through a provider abstraction.
Potential providers:
* Amazon Bedrock.
* Anthropic.
* OpenAI.
* Google Gemini.
* Other compatible providers.
Do not hardcode one model provider.
Implement model selection based on task type, cost, latency and availability.
MODULE 10: Secure Agent Execution Infrastructure
This is a critical enterprise component.
Create isolated execution environments for each customer task.
Support:
* Repository cloning.
* Temporary filesystems.
* Container execution.
* Sandboxed terminals.
* Build commands.
* Test commands.
* Terraform validation.
* Infrastructure planning.
* Database migration validation.
* Resource limits.
* Execution time limits.
* Network restrictions.
* Credential scoping.
* Execution logs.
* Workspace cleanup.
Prefer hardened ephemeral environments and microVM isolation where appropriate.
Never allow untrusted repository code to execute inside the trusted control plane.
Never share customer execution environments.
Never expose unrestricted cloud credentials.
Use temporary, least-privilege credentials.
Implement explicit approval gates for infrastructure changes, production access, database modifications and deployment.
MODULE 11: Data Engineering Intelligence
Build a dedicated data engineering modernization module.
Support:
* Apache Spark.
* PySpark.
* Spark SQL.
* AWS Glue.
* Airflow.
* dbt.
* Kafka.
* Snowflake.
* BigQuery.
* Redshift.
* Databricks.
* PostgreSQL.
* MySQL.
Capabilities:
* Pipeline discovery.
* DAG analysis.
* Data lineage.
* Schema analysis.
* Data quality analysis.
* SQL optimization.
* Spark optimization.
* Partition optimization.
* File format analysis.
* Pipeline failure investigation.
* Schema evolution recommendations.
* Cost optimization.
* Pipeline refactoring.
* Data migration planning.
Agents must be able to propose code changes and create PRs for data pipelines.
Validate against representative, non-production datasets whenever possible.
Do not use production customer data in model prompts unless explicitly authorized and governed by the customer's data policies.
MODULE 12: Customer Intelligence and Product Feedback Factory
Implement the product intelligence capabilities associated with Starko.
Connect customer support and product feedback sources.
Integrate:
* Intercom.
* Zendesk.
* Freshdesk.
* Jira.
* Linear.
* Slack.
* Email.
* Custom APIs.
Capabilities:
* Customer conversation ingestion.
* Feedback classification.
* Bug detection.
* Feature request detection.
* Duplicate issue detection.
* Sentiment analysis.
* Customer impact assessment.
* Issue prioritization.
* Product improvement suggestions.
* Engineering ticket generation.
Create a workflow:
Customer feedback → Product intelligence → Issue classification → Engineering specification → Software factory → Automated tests → Pull request → Human approval.
Maintain traceability from the original customer feedback to the resulting code change.
Do not send customer communications automatically without configured approval.
MODULE 13: DevOps and Autonomous Operations
Implement:
* CI/CD pipeline analysis.
* Deployment failure investigation.
* Infrastructure drift detection.
* Infrastructure cost anomalies.
* Log analysis.
* Metrics analysis.
* Trace analysis.
* Incident correlation.
* Root cause investigation.
* Deployment recommendations.
* Infrastructure optimization.
* Reliability recommendations.
* SLO and SLA tracking.
* Incident summaries.
* Post-incident reports.
Connect CloudWatch, Azure Monitor, Google Cloud Monitoring, Datadog, Grafana and Prometheus.
Agents should propose corrective changes and generate PRs.
Require appropriate approvals for production changes.
MODULE 14: Security and Governance
Enterprise security must be a first-class architectural requirement.
Implement:
* Tenant isolation.
* RBAC.
* Fine-grained authorization.
* Secrets management.
* Encryption at rest.
* Encryption in transit.
* Credential rotation.
* Audit logging.
* Data retention policies.
* Data deletion workflows.
* Access history.
* Repository permission enforcement.
* Cloud account permission enforcement.
* Agent tool authorization.
* Prompt injection defenses.
* Untrusted repository content handling.
* Dependency scanning.
* Container scanning.
* Infrastructure security scanning.
* Policy-as-code.
* Compliance reporting.
Consider enterprise requirements for:
* SOC 2.
* ISO 27001.
* GDPR.
* HIPAA where applicable.
Do not claim certifications unless independently achieved.

4. TECHNICAL ARCHITECTURE
Use a modular, production-oriented architecture.
Preferred initial stack:
Frontend
* Next.js.
* React.
* TypeScript.
* Tailwind CSS.
* shadcn/ui or equivalent.
* TanStack Query.
* React Flow for architecture visualizations.
* Monaco Editor for code and diff experiences.
Design should be premium enterprise SaaS.
Visual direction:
* Clean enterprise dashboard.
* Modern typography.
* Dark and light modes.
* High-quality architecture diagrams.
* Real-time agent execution visualization.
* Repository explorer.
* Cloud architecture explorer.
* Migration dashboards.
* Pull request review interface.
* Responsive layouts.
Avoid generic AI chatbot-style UI.
Backend
* Python.
* FastAPI.
* Pydantic.
* SQLAlchemy.
* Alembic.
* REST APIs.
* WebSockets or Server-Sent Events.
Use domain-driven modular architecture.
Separate business domains cleanly.
Data infrastructure
* PostgreSQL / Aurora PostgreSQL.
* pgvector where appropriate.
* S3.
* Redis or an equivalent cache.
* OpenSearch where justified.
* EventBridge.
* SQS.
* Step Functions.
Use relational storage for transactional data and purpose-specific storage for documents, indexes and execution artifacts.
AI infrastructure
* Amazon Bedrock.
* Anthropic models.
* OpenAI models.
* Google Gemini models.
* LangGraph or equivalent.
* Model gateway.
* Embedding abstraction.
* RAG.
* Repository indexing.
* Structured agent outputs.
* Agent evaluation framework.
Cloud infrastructure
Initially deploy the SaaS platform on AWS.
Use:
* ECS Fargate initially.
* ECR.
* ALB.
* VPC.
* Private subnets.
* RDS PostgreSQL.
* S3.
* SQS.
* EventBridge.
* Step Functions.
* Secrets Manager.
* KMS.
* CloudWatch.
* WAF.
* Terraform.
Evaluate EKS only when operational and workload requirements justify it.
The platform must be capable of managing customer infrastructure across AWS, Azure and GCP.
Do not unnecessarily deploy your own control plane into all three clouds.
Infrastructure as Code
Use Terraform or OpenTofu.
Build reusable modules for:
* Networking.
* Compute.
* Databases.
* Storage.
* Queues.
* Event processing.
* Monitoring.
* Security.
* IAM.
* Agent execution infrastructure.
Support AWS, Azure and GCP provider abstractions.

5. SYSTEM ARCHITECTURE PRINCIPLES
Separate the system into:
1. SaaS control plane.
2. Integration plane.
3. AI orchestration plane.
4. Isolated execution plane.
5. Data and knowledge plane.
6. Observability plane.
The control plane manages:
* Tenants.
* Users.
* Projects.
* Integrations.
* Agent configuration.
* Tasks.
* Billing.
* Permissions.
The execution plane manages:
* Code execution.
* Repository operations.
* Build processes.
* Test execution.
* Terraform operations.
* Migration validation.
The AI orchestration plane manages:
* Agent selection.
* Task decomposition.
* Workflow execution.
* Model routing.
* Memory.
* Evaluation.
* Cost control.
Maintain strict trust boundaries.

6. FRONTEND APPLICATION PAGES
Build a complete enterprise application with the following pages.
1. Landing page.
2. Login.
3. Registration.
4. Organization onboarding.
5. Workspace selection.
6. Main dashboard.
7. Projects.
8. Project details.
9. Integrations hub.
10. Repository explorer.
11. Repository intelligence.
12. Architecture explorer.
13. Architecture comparison.
14. Cloud inventory.
15. Cost intelligence.
16. Modernization assessment.
17. Migration projects.
18. Migration execution.
19. Software factory.
20. Coding sessions.
21. Agent management.
22. Agent execution history.
23. Pull request management.
24. Code review.
25. Data engineering intelligence.
26. Customer feedback intelligence.
27. DevOps operations.
28. Security and governance.
29. Reports.
30. Audit logs.
31. Notifications.
32. Billing.
33. Organization settings.
34. User management.
35. API management.
Each page must be connected to real backend functionality.
Do not build decorative dashboards containing hardcoded numbers and fake success states.
Use realistic empty states, loading states, error states, permissions and actual persisted data.

7. DATABASE DESIGN
Design a comprehensive multi-tenant database schema.
Include entities for:
* Organizations.
* Users.
* Memberships.
* Roles.
* Permissions.
* Workspaces.
* Projects.
* Environments.
* Integrations.
* Credentials references.
* Repositories.
* Repository branches.
* Repository indexes.
* Architecture components.
* Architecture relationships.
* Cloud accounts.
* Cloud resources.
* Assessment reports.
* Modernization recommendations.
* Migration projects.
* Migration waves.
* Migration tasks.
* Agents.
* Agent configurations.
* Agent runs.
* Agent events.
* Agent tools.
* Coding sessions.
* Engineering tasks.
* Pull requests.
* Code reviews.
* Test executions.
* Execution sandboxes.
* Execution artifacts.
* Customer feedback.
* Support conversations.
* Product issues.
* Infrastructure plans.
* Cost reports.
* Audit events.
* Usage records.
* Subscriptions.
* Invoices.
* Notifications.
Create proper foreign keys, tenant boundaries, indexes, constraints and lifecycle management.
Never rely only on frontend authorization.
Enforce tenant authorization in backend service and database access layers.

8. API DESIGN
Design versioned REST APIs.
Use:
/api/v1/organizations /api/v1/workspaces /api/v1/projects /api/v1/integrations /api/v1/repositories /api/v1/repository-analysis /api/v1/architecture /api/v1/cloud-accounts /api/v1/cloud-inventory /api/v1/modernization /api/v1/migrations /api/v1/agents /api/v1/agent-runs /api/v1/software-factory /api/v1/coding-sessions /api/v1/pull-requests /api/v1/code-reviews /api/v1/data-engineering /api/v1/product-intelligence /api/v1/devops /api/v1/security /api/v1/reports /api/v1/billing
Implement:
* Authentication.
* Authorization.
* Input validation.
* Pagination.
* Filtering.
* Sorting.
* Rate limiting.
* Idempotency.
* API versioning.
* Error contracts.
* Request correlation IDs.
* Audit events.
* OpenAPI documentation.
Use asynchronous jobs for long-running analysis and agent operations.

9. AGENT RELIABILITY AND EVALUATION
Do not assume LLM output is correct.
Implement:
* Structured output validation.
* Tool-call validation.
* Repository context verification.
* Test result verification.
* Independent review.
* Agent checkpoints.
* Execution budgets.
* Token budgets.
* Timeouts.
* Retry policies.
* Cancellation.
* Human escalation.
* Confidence and evidence reporting.
Create evaluation datasets for:
* Bug-fixing tasks.
* Feature implementation.
* Repository analysis.
* Architecture recommendations.
* Cloud service mapping.
* Terraform generation.
* SQL optimization.
* Data pipeline fixes.
* Security findings.
Track:
* Task completion rate.
* Test pass rate.
* PR acceptance rate.
* Defect introduction rate.
* Cost per task.
* Average execution time.
* Human intervention rate.
Do not claim that a task is successfully completed just because an agent generated code.

10. COMPETITIVE RESEARCH AND FEATURE PARITY
Before implementing each module, research the relevant public competitor capabilities.
Create:
docs/research/competitor-landscape.md docs/research/competitor-feature-matrix.md docs/research/product-gap-analysis.md docs/research/feature-prioritization.md docs/research/competitive-positioning.md
Benchmark:
* AWS Transform.
* GitHub Copilot.
* Devin.
* OpenHands.
* CAST Highlight.
* Starko.one.
* Relevant cloud modernization products.
* Relevant FinOps products.
* Relevant observability products.
* Relevant data engineering products.
* Relevant infrastructure automation products.
For each competitor, document:
* Main product capabilities.
* Target customers.
* Integrations.
* Supported technologies.
* Agent workflows.
* Architecture.
* Public APIs.
* Pricing model.
* Limitations.
* Differentiation opportunities.
Use official documentation, public demos and legitimate public information.
Separate confirmed capabilities from assumptions.
Never invent features or claim that a competitor supports something without evidence.
Build an internal feature coverage matrix.
Status categories:
* Not researched.
* Researched.
* Planned.
* Designed.
* Implemented.
* Tested.
* Production-ready.
Prioritize features based on customer value, technical feasibility, differentiation, security risk and business impact.

11. DEVELOPMENT PHASES
Implement the product in the following sequence.
Do not skip phases.
Do not attempt to implement the entire platform in one generation.
PHASE 0 — Discovery and Repository Assessment
First inspect the existing repository.
Identify:
* Existing applications.
* Existing source code.
* Existing frameworks.
* Existing infrastructure.
* Existing database.
* Existing deployment configuration.
* Existing integrations.
* Existing tests.
* Missing functionality.
Do not delete or overwrite working code without understanding its purpose.
Deliver:
* Repository assessment.
* Product requirements document.
* Competitive research.
* Functional requirements.
* Non-functional requirements.
* System context diagram.
* Initial threat model.
* Technical architecture.
* Development roadmap.
* Risk register.
Create:
docs/PRD.md docs/ARCHITECTURE.md docs/SECURITY.md docs/ROADMAP.md docs/COMPETITOR_MATRIX.md docs/DECISIONS.md
Stop and present the findings before major implementation.
PHASE 1 — Platform Foundation
Implement:
* Project structure.
* Backend.
* Frontend.
* Database.
* Authentication.
* Multi-tenancy.
* RBAC.
* Organization management.
* Workspace management.
* Project management.
* Audit logging.
* Configuration management.
* Error handling.
* Logging.
* Initial CI/CD.
Deliver a functional application foundation.
PHASE 2 — Integrations
Implement GitHub first.
Then GitLab and Bitbucket.
Implement cloud connection foundations for AWS, Azure and GCP.
Implement connector abstractions and credential management.
Deliver functional integrations with connection testing and synchronization.
PHASE 3 — Repository Intelligence
Implement repository discovery, indexing, AST analysis, dependency mapping, architecture understanding and repository memory.
Deliver an actual codebase intelligence engine.
PHASE 4 — Architecture Intelligence
Implement application architecture diagrams, infrastructure discovery, cloud inventory, technical debt analysis, security assessment and modernization reports.
Deliver an interactive architecture intelligence dashboard.
PHASE 5 — Multi-Cloud Architecture
Implement AWS, Azure and GCP architecture generation, service mapping, cost estimation, design comparison and infrastructure-as-code generation.
Deliver three comparable target architecture proposals.
PHASE 6 — AI Agent Platform
Implement the model gateway, agent registry, agent orchestration, memory, tools, checkpoints, usage tracking, execution state and evaluation.
Deliver a working multi-agent framework.
PHASE 7 — Secure Execution Platform
Implement isolated execution environments, repository cloning, terminals, builds, tests, workspace cleanup and permission boundaries.
Complete security testing before enabling untrusted repository execution.
PHASE 8 — Software Factory
Implement autonomous bug fixing, feature development, refactoring, automated testing, code review and pull request creation.
Deliver complete task-to-PR workflows.
PHASE 9 — Cloud Modernization and Migration Factory
Implement migration assessments, migration waves, target infrastructure generation, validation, cost estimates and approval workflows.
Deliver controlled migration planning and execution capabilities.
PHASE 10 — Data Engineering Intelligence
Implement Spark, Airflow, dbt, Glue, Kafka, SQL and data platform analysis.
Deliver pipeline discovery, modernization recommendations and code-change PR workflows.
PHASE 11 — Product Intelligence and Starko-like Workflows
Implement customer feedback ingestion, issue classification, feature requests, bug triage, customer impact assessment and engineering task generation.
Connect product intelligence to the Software Factory.
Deliver the customer feedback-to-PR workflow.
PHASE 12 — Autonomous DevOps and Enterprise Operations
Implement monitoring integrations, incident investigation, infrastructure drift, cost anomalies, deployment analysis and corrective PR workflows.
Deliver an end-to-end engineering operations platform.
PHASE 13 — Enterprise Readiness
Implement:
* Advanced security.
* SSO.
* Enterprise policies.
* Compliance reporting.
* Billing.
* Usage metering.
* Observability.
* Disaster recovery.
* Backup and restore.
* Performance optimization.
* Load testing.
* Penetration testing.
* Disaster recovery testing.
* Documentation.
* Deployment automation.
* Operational runbooks.
Do not describe the platform as enterprise-ready until the relevant controls have actually been implemented and verified.

12. ENGINEERING QUALITY REQUIREMENTS
Mandatory requirements:
1. Production-oriented code.
2. Strong typing.
3. Modular architecture.
4. Clean separation of concerns.
5. Dependency injection where appropriate.
6. Proper exception handling.
7. Structured logging.
8. Unit testing.
9. Integration testing.
10. End-to-end testing.
11. API contract testing.
12. Database migration testing.
13. Security testing.
14. Performance testing.
15. CI/CD automation.
16. Infrastructure as code.
17. Environment configuration.
18. Documentation.
Do not:
* Hardcode credentials.
* Hardcode production customer data.
* Hardcode dashboard statistics.
* Create fake integrations.
* Use mock responses in production paths.
* Claim an integration works when it is only a placeholder.
* Ignore failed tests.
* Suppress important exceptions.
* Create unsafe unrestricted agent tools.
* Execute production changes without approvals.
If an external service requires credentials, implement the integration properly and document the required configuration.
If an integration cannot be tested because credentials are unavailable, clearly mark it as unverified.

13. TESTING AND ACCEPTANCE CRITERIA
Every phase must have:
* Implementation.
* Database migrations.
* API documentation.
* Unit tests.
* Integration tests.
* Frontend tests.
* Security tests where relevant.
* End-to-end acceptance tests.
* Updated documentation.
For every major feature, provide evidence that it works.
Example acceptance workflow:
1. Create an organization.
2. Create a workspace.
3. Connect GitHub.
4. Connect a test repository.
5. Analyse the repository.
6. Generate an architecture diagram.
7. Identify a known bug.
8. Create an engineering task.
9. Start a coding agent.
10. Execute tests.
11. Generate a pull request.
12. Review the PR.
13. Approve it.
14. Track its merge status.
Another acceptance workflow:
1. Connect a test AWS account.
2. Discover cloud resources.
3. Generate an architecture report.
4. Generate Azure and GCP alternatives.
5. Compare cost estimates.
6. Generate Terraform.
7. Run validation.
8. Create an infrastructure change proposal.
9. Obtain human approval.
All acceptance workflows must run in controlled test environments.

14. PROJECT DOCUMENTATION
Maintain the following documentation continuously:
docs/ PRD.md ARCHITECTURE.md SECURITY.md ROADMAP.md COMPETITOR_MATRIX.md FEATURE_MATRIX.md DATABASE_DESIGN.md API_DESIGN.md AGENT_ARCHITECTURE.md CLOUD_ARCHITECTURE.md INTEGRATIONS.md MIGRATION_ENGINE.md SOFTWARE_FACTORY.md DATA_ENGINEERING.md DEPLOYMENT.md TESTING.md OPERATIONS.md COST_MODEL.md DECISIONS.md CHANGELOG.md
Also create:
AGENTS.md
This file must contain the permanent engineering instructions, repository conventions, test requirements and safety constraints for future AI coding sessions.
Create a phase completion report after each phase.

15. HOW YOU MUST WORK
Follow this execution protocol.
STEP 1:
Inspect the current repository and existing development environment.
STEP 2:
Research relevant product capabilities and establish the feature matrix.
STEP 3:
Design the complete system architecture.
STEP 4:
Break the architecture into implementable engineering tasks.
STEP 5:
Identify dependencies and implementation risks.
STEP 6:
Implement one phase at a time.
STEP 7:
Run tests and validate actual functionality.
STEP 8:
Update all relevant documentation.
STEP 9:
Produce a phase completion report.
STEP 10:
Proceed to the next phase only when acceptance criteria have been met.
At every phase completion, report:
* What was implemented.
* Which files were created or changed.
* Which APIs were implemented.
* Which database migrations were created.
* Which tests passed.
* Which tests failed.
* Which integrations are verified.
* Which integrations need credentials.
* Known security risks.
* Remaining work.
* Estimated next-phase complexity.
If a major architectural decision is required, explain the alternatives and trade-offs before implementing it.
Do not silently make major irreversible decisions.
If context or token limits are reached, save progress in project documentation and continue from the last verified checkpoint in the next session.
Do not restart the architecture or discard completed work.

16. FINAL PRODUCT DEFINITION
The finished product should be a unified enterprise platform where an organization can:
1. Connect its software repositories.
2. Connect its cloud infrastructure.
3. Understand its complete technology ecosystem.
4. Analyse its applications.
5. Discover technical debt.
6. Generate AWS, Azure and GCP architecture alternatives.
7. Compare cloud costs.
8. Modernize existing applications.
9. Plan and execute cloud migrations.
10. Modernize databases and data pipelines.
11. Assign bugs to AI agents.
12. Assign feature requests to AI agents.
13. Generate code changes.
14. Run automated tests.
15. Review code.
16. Create pull requests.
17. Investigate production incidents.
18. Convert customer feedback into engineering improvements.
19. Monitor modernization progress.
20. Manage engineering operations from one platform.
The long-term objective is to become the central AI engineering intelligence and automation platform for enterprise software companies.
Think beyond a coding assistant.
Think beyond a cloud migration tool.
Think beyond a DevOps dashboard.
Build a complete, integrated, AI-native enterprise engineering platform.
START WITH PHASE 0.
Do not begin massive code generation immediately.
First inspect, research, architect, document and establish the implementation plan.
Then execute phase by phase with production-quality engineering standards.
3. How I recommend using this prompt
I would not just paste the prompt into an agent and expect it to build the entire company in one session.
Use a development workflow with persistent project documentation.
Recommended development workflow
1. Initialize the project Create a new Git repository, configure your development environment and give the coding agent access to the project.  
2. Run Phase 0 Let it inspect your environment, research competitors, build the feature matrix and prepare the architecture.  
3. Review architecture Review the database, tenant isolation, cloud execution security, agent orchestration and infrastructure design before implementation.  
4. Implement in phases Ask the agent to complete one phase, run tests and produce a completion report before continuing.  
5. Use Git checkpoints Commit every verified phase and use feature branches for larger modules.  
6. Run integration tests continuously Verify actual GitHub operations, cloud discovery, agent execution and PR creation rather than relying on screenshots or generated code.  
4. My recommended technology choices
Given the AWS and data engineering background you've described, I'd use this as the initial baseline:
Layer	Technology
Frontend	Next.js + TypeScript
UI	Tailwind + shadcn/ui
Backend	Python FastAPI
Database	PostgreSQL / Aurora
Vector search	pgvector
Cache	Redis
AI models	Bedrock + Anthropic + OpenAI
Agent orchestration	LangGraph
Workflow orchestration	Step Functions
Messaging	SQS + EventBridge
Object storage	S3
Coding sandbox	Isolated containers / microVMs
Infrastructure	Terraform
Deployment	ECS Fargate initially
Monitoring	OpenTelemetry + CloudWatch
One distinction: LangGraph should manage agent reasoning and collaboration, while Step Functions should handle durable business workflows. They solve different problems.
5. The additional documents I would make the coding agent produce
Before it starts implementing, I would insist on these five deliverables:
1. Complete competitor feature matrix
Compare every feature across AWS Transform, Copilot, Devin, OpenHands, CAST Highlight and Starko, including gaps and opportunities.
2. Master system architecture
Include control plane, execution plane, AI plane, integration plane, database, security boundaries and cloud architecture.
3. Complete database and API specification
Entity relationships, tenant isolation, APIs, event schemas and service contracts.
4. Agent architecture specification
Agent roles, tools, memory, permissions, orchestration, model selection, sandboxing and evaluation.
5. Complete feature acceptance matrix
Every feature mapped to its implementation phase, API, database entities, tests and acceptance criteria.
6. One additional instruction I would give Claude Code or Codex
After it completes Phase 0, send this separate instruction:
Writing


Before implementing Phase 1, I want you to perform a Principal Architect review of the entire proposed platform.
Do not reduce the product scope simply to make development easier.
Review whether the architecture can support all planned modules over the long term.
Specifically challenge:
1. Multi-tenant security and isolation.
2. Multi-cloud account integrations.
3. Repository indexing and persistent codebase memory.
4. Secure autonomous agent execution.
5. Multi-agent orchestration.
6. Long-running workflows.
7. Cross-cloud infrastructure generation.
8. Data engineering modernization.
9. Customer feedback-to-pull-request workflows.
10. Enterprise auditability and governance.
11. Usage metering and billing.
12. Scalability and infrastructure cost.
Identify architectural mistakes, missing services, coupling, scalability bottlenecks and security weaknesses.
Produce an improved architecture, database relationship diagram, service dependency diagram, deployment architecture and implementation dependency graph.
Do not start Phase 1 until the architecture review is documented and the major design decisions are resolved.
7. My biggest architectural recommendation
There is one thing I would not compromise on: build the product around three independent engines.
1. Intelligence Engine
Understands code, cloud infrastructure, architecture, data, customers and production systems.

2. Agentic Engineering Engine
Plans, builds, fixes, refactors, tests, reviews and generates pull requests.

3. Cloud Transformation Engine
Architects, modernizes, migrates, provisions and optimizes AWS, Azure and GCP.
All three should share the same organization, project, repository, knowledge and audit context.
This is the architecture that could make your platform more than a collection of AI tools.
My advice: Start with the full product architecture, but implement it through independently testable modules. A full enterprise product is a substantial engineering program; the goal is complete architectural coverage without sacrificing reliability or security.
One thing I can help with next is creating the actual enterprise database ER diagram, microservice boundaries and complete AWS deployment architecture that your coding agent can use as its implementation blueprint.

