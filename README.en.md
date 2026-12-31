# AI Security Gateway

[Русский](README.md) | **English**

AI Security Gateway is a local, OpenAI-compatible security proxy that sits between client applications and an LLM.
It is a single entry point that checks requests against security policies (DLP), reversibly masks personal data (PII), blocks secrets, protects against prompt injection, forwards requests to an external LLM, checks and unmasks responses, and keeps an audit log.

Horizon 1 (H1) is a local MVP on a single laptop (Windows, no Docker, no GPU, synthetic data only). LLMs are called only through an external API.

**Status: implementation in progress.** The repository currently contains design documents only. Run instructions, sample calls and the code structure will be added together with the code.

<img width="1536" height="1024" alt="AI Security Gateway UI concept" src="https://github.com/user-attachments/assets/f2d8ac72-e607-43b2-9cb8-f76958a415a9" />

*UI concept, H1 + H2*

## Key features of the H1 MVP

- **PII and secret detection.** Regex with checksum validation (SNILS and INN, the Russian insurance and taxpayer numbers; bank cards, Luhn algorithm) and a lightweight Russian-language NER (Natasha). Runs on CPU only, without heavy ML models.
- **Reversible PII masking.** Placeholders in the `<TYPE_N>` format replace personal data before the request goes to the external LLM. The "placeholder ↔ original value" map lives in memory only, inside the `PipelineContext` of a single request, and is reused for repeated fragments. Secrets (keys, passwords, tokens) are not masked: they block the request.
- **In-memory masking map.** The map is never written to the database, files or logs. In a multi-turn dialogue the client sends the full history, and the Gateway masks it again on every request.
- **Prompt injection protection.** Rules and heuristics: key phrases, nested JSON/XML markup structure, entropy anomalies. No ML classifier, so decisions stay transparent and explainable.
- **Flexible policies and RBAC.** Rule actions are `mask` / `block` / `pass`, with priority `block > mask > pass`. The API server enforces the roles `client` (service token), `policy_admin` and `auditor`; the console is a thin client.
- **Fail-closed policy.** If a detector fails, the database is unavailable or the audit record cannot be written, the request does not reach the LLM and the client gets HTTP 503 with `decision = "error"`. If the external LLM is unavailable, the client gets HTTP 503 with `decision = "unavailable"` and no raw diagnostics (a service outage, not a policy block).
- **Mandatory audit.** Every decision (`pass` / `masked` / `blocked` / `unavailable` / `error`) is recorded in `audit_events`. Records are kept for 90 days and rotated by a separate script. Request content and original values are never logged.

## Architecture and tech stack

C4 container diagram (Level 2), translated from `docs/03_architecture_adr.md` (section 1.3).

```mermaid
C4Container
    title Container diagram (C4 Level 2) - AI Security Gateway, H1

    Person(end_user, "End user", "Sends requests to the LLM")
    Person(admin, "Security admin / auditor", "Manages policies,<br/>reads the audit log")

    System_Ext(client_app, "Client application", "External LLM client,<br/>OpenAI-compatible call")
    System_Ext(llm, "External LLM API", "LLM provider,<br/>OpenAI-compatible HTTP API")

    Container_Boundary(gw, "AI Security Gateway (single host, Windows, <= 4 GB RAM)") {
        Container(console, "Admin Console", "Python 3.12, Streamlit", "Thin admin client:<br/>policies, audit log,<br/>incidents")
        Container(webchat, "Web Chat", "HTML/CSS/JS (no build step)", "Built-in H1 client:<br/>POST /v1/chat/completions (API-01),<br/>GET /health (API-10)")
        Container(api, "API Gateway", "Python 3.12, FastAPI, uvicorn", "Single entry point:<br/>authentication, RBAC, session,<br/>check pipeline")
        ContainerDb(db, "Database", "PostgreSQL 16, SQLAlchemy 2.x, Alembic", "6 tables: clients, policy profile,<br/>policies, detection types,<br/>sessions and audit")
    }

    Rel(end_user, client_app, "Request", "UI")
    Rel(end_user, webchat, "Chat", "browser")
    Rel(admin, console, "Management", "HTTP :8501")
    Rel(client_app, api, "POST /v1/chat/completions", "HTTP/JSON :8000")
    Rel(webchat, api, "API-01, API-10", "HTTP/JSON :8000")
    Rel(console, api, "GET/PUT /admin/*", "HTTP/JSON :8000")
    Rel(api, db, "Policies, sessions<br/>and audit", "SQL :5432")
    Rel(api, llm, "Masked request<br/>and model response", "HTTPS (httpx)")

    UpdateRelStyle(end_user, client_app, $textColor="#FFFFFF", $lineColor="#CCCCCC")
    UpdateRelStyle(end_user, webchat, $textColor="#FFFFFF", $lineColor="#CCCCCC")
    UpdateRelStyle(admin, console, $textColor="#FFFFFF", $lineColor="#CCCCCC", $offsetX="-30")
    UpdateRelStyle(client_app, api, $textColor="#FFFFFF", $lineColor="#CCCCCC", $offsetX="-55", $offsetY="-10")
    UpdateRelStyle(webchat, api, $textColor="#FFFFFF", $lineColor="#CCCCCC", $offsetX="55", $offsetY="-10")
    UpdateRelStyle(console, api, $textColor="#FFFFFF", $lineColor="#CCCCCC", $offsetX="-35", $offsetY="22")
    UpdateRelStyle(api, db, $textColor="#FFFFFF", $lineColor="#CCCCCC", $offsetX="-35", $offsetY="22")
    UpdateRelStyle(api, llm, $textColor="#FFFFFF", $lineColor="#CCCCCC", $offsetX="45", $offsetY="-15")

    UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="1")
```

| Component | Technology | Role in H1 |
|---|---|---|
| API Gateway | Python 3.12, FastAPI, uvicorn | Single entry point: authentication, RBAC, session, pipeline |
| Admin console | Streamlit | Client for admin and auditor; permissions are checked by the API |
| Web chat | HTML/CSS/JS (no build step), served by FastAPI | Built-in demo client: only API-01 (`POST /v1/chat/completions`) and API-10 (`GET /health`) |
| Storage | PostgreSQL 16, SQLAlchemy 2.x, psycopg, Alembic | Policies, sessions, audit log |
| PII detection | Natasha (NER) + compiled regex | Names and addresses, structured PII with checksums |
| Attack detection | Rules and heuristics | Prompt injection and prohibited content categories |
| Access | bcrypt, pyjwt | Console passwords and JWT tokens (the masking map is held in memory, unencrypted) |
| External LLM | httpx to an OpenAI-compatible API (ProxyAPI) | Model `deepseek/deepseek-v4.1-flash`; the key is stored only in `.env` |

### Processing pipeline

As described in `docs/03_architecture_adr.md`, section 1.5:

1. Input check: prompt injection and prohibited categories → block on match.
2. PII and secret detection: PII is masked with placeholders, secrets block the request.
3. Call to the external LLM via httpx with the masked request.
4. Response check: categories and leakage → safe replacement on match.
5. Masking of new PII that appears in the response.
6. Unmasking of the current session's placeholders.
7. Response returned to the client and the decision written to the audit log.

### Architecture decisions

| ADR | Decision |
|---|---|
| ADR-001 | Orchestration: a sequential pipeline in plain Python; LangGraph is not used in H1 |
| ADR-002 | Detectors: Natasha + regex + heuristics, CPU only; recall ≥ 95% for secrets, FPR ≤ 5% |
| ADR-003 | The masking map is kept only in memory, in the `PipelineContext` of one request |
| ADR-004 | Simplified DB schema: policy rules in JSONB, static admin tokens, manual audit rotation |
| ADR-005 | Fail-closed at every stage: `decision = "error"` and `decision = "unavailable"` → HTTP 503 without diagnostics |

**Trust boundary:** sensitive values exist in plain text only in the Gateway's memory; the external LLM receives placeholders only.

Inside the API Gateway (C4 Level 3): Proxy Router, Auth & RBAC, Admin Router, Pipeline Engine, Detection, Policy, Masking, Audit, Settings.

**H1 local environment budgets:** Gateway RAM ≤ 4 GB, disk 20–30 GB, latency p95 ≤ 300 ms excluding LLM response time.

The planned directory structure (including `src/web/`, the static files of the web chat) and the run procedure are defined in `docs/03_architecture_adr.md` (sections 2 and 6) and will appear here after implementation.

## Design documents

The documents are written in Russian.

| Document | Content | Status |
|---|---|---|
| `docs/01_brd.md` | Business requirements: goals, roles, use cases UC-01…UC-04, business rules BR-01…BR-14 | Approved 29 Dec 2026 |
| `docs/02_srs.md` | System specification: FR-01…FR-12, API-01…API-11, pipeline, data model, NFR-01…NFR-13 (ФТ and НФТ in the Russian text) | Approved 29 Dec 2026 |
| `docs/03_architecture_adr.md` | C4 architecture, ADR-001…ADR-005, project structure, H1 deployment | Approved 29 Dec 2026 |

These documents are the source of truth for requirements and decisions; this README does not replace them.

`.drawio` diagrams are added to `docs/diagrams/` on request; review logs are in `docs/reviews/`.

## Status and roadmap

The design phase is complete: the BRD, SRS and architecture with ADRs were approved on 29 Dec 2026 and are consistent with each other. H1 code is in progress, in this order:

1. **Database and migrations:** 6 PostgreSQL tables, Alembic, seeding of `detection_types` and the `default` policy profile.
2. **API and pipeline:** endpoints API-01…API-09, pipeline handlers, detectors, RBAC and JWT.
3. **Web chat:** a custom HTML/CSS/JS page in `src/web/`, served by FastAPI, acting as a regular Gateway client (API-01 and API-10); manual testing of each response type: `pass` / `masked` / `blocked` / `unavailable` / `error`.
4. **Console:** a Streamlit client for policy management and the audit log.
5. **Tests and measurements:** pytest + httpx with a mocked LLM, reference and negative test sets, latency measurement; acceptance: FPR ≤ 5%, ≥ 5 requests/s.
6. **H2 outlook:** a RAG service as a regular Gateway client, multi-turn sessions, per-client policy profiles.
7. **H2 infrastructure:** storage moved to Docker with the `pgvector` extension, switched via `DATABASE_URL`.

There are no open questions blocking implementation: assumptions about numeric values are collected in section 13 of `01_brd.md` and appendix V.1 of `02_srs.md`.
