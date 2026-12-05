# Feature prioritization

Scoring: customer value (V), feasibility (F), differentiation (D), security risk (R, lower is better), business impact (B); 1–5 each. Priority = V+F+D+B−R.

| Feature | V | F | D | R | B | Score | Phase |
|---|---|---|---|---|---|---|---|
| Tenancy, RBAC, audit log | 5 | 5 | 1 | 2 | 5 | 14 | 1 |
| GitHub App integration | 5 | 4 | 1 | 3 | 5 | 12 | 2 |
| Repo intelligence + wiki/graph | 5 | 4 | 3 | 2 | 5 | 15 | 3 |
| Assessment scoring + 7R advisor | 4 | 4 | 3 | 1 | 4 | 14 | 4 |
| AWS read-only inventory | 4 | 4 | 3 | 3 | 4 | 12 | 2/4 |
| 3-cloud architecture designs + cost | 5 | 3 | 5 | 1 | 5 | 17 | 5 |
| Agent runtime (event log, gateway, approvals) | 5 | 3 | 2 | 4 | 5 | 11 | 6 |
| Sandboxed execution with egress policy | 5 | 3 | 4 | 5 | 5 | 12 | 7 |
| Task → PR factory with evidence | 5 | 3 | 3 | 4 | 5 | 12 | 8 |
| Migration waves + IaC generation | 4 | 3 | 4 | 3 | 4 | 12 | 9 |
| Data-engineering intelligence | 4 | 3 | 5 | 2 | 4 | 14 | 10 |
| Feedback → PR loop | 4 | 3 | 3 | 3 | 4 | 11 | 11 |
| Incident → corrective PR | 4 | 2 | 4 | 4 | 4 | 10 | 12 |
| SSO/SCIM, billing, compliance reports | 4 | 4 | 1 | 2 | 5 | 12 | 13 |

Phase order follows the spec; scores decide ordering inside a phase.
