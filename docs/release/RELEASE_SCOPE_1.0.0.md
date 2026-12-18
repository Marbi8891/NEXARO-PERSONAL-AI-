# Release scope — NEXARO Personal AI 1.0.0

- Date: 2026-12-14
- Workstream: RLS-02 — scope and blocker triage
- Release baseline: `main`
- Baseline SHA: `9a9055b56f90eceb25e4f3653259766082b80e57`
- Status: **PROPOSED SCOPE — owner review required**
- This document defines a conservative first release from capabilities already documented on `main`. It does not authorize feature merges or deployment.

## 1. Release purpose

NEXARO Personal AI 1.0.0 is a self-hosted, local-first personal AI workspace. The supported reference deployment is a single local instance using Docker Compose, FastAPI, SQLite and Ollama. The application remains a modular monolith; the release must not imply that planned cloud or multi-instance infrastructure is production-ready.

## 2. Proposed included scope

The following existing capabilities form the proposed 1.0 product boundary. Each must pass the acceptance checks in section 4 on the exact release candidate.

| Area | Proposed 1.0 boundary |
|---|---|
| Local deployment | Docker Compose installation, configuration through documented environment variables, health endpoints and controlled shutdown/startup |
| Identity and access | Bootstrap first administrator, closed-by-default registration, login/logout, session lifecycle, approval and role-based administration |
| Personal AI chat | Persistent conversations, bounded history, streaming responses and configured Ollama model |
| AI Gateway | Existing provider abstraction, policy handling, fallback and circuit breaker behavior; Ollama is the supported live provider for the default local release |
| Agents | Existing documented chat agents and permission-checked tools; no promise of autonomous multi-agent orchestration |
| Documents | Text and text-based PDF ingestion, BM25 retrieval and source-grounded answers within documented limits |
| Organizations and Developer API | Existing organization/member/role model and scoped API keys with the documented chat and conversation endpoints |
| Administration | Control Center functions that are implemented on main: users, audit, security summary, model/usage visibility and operational status |
| Persistence and upgrades | SQLite, versioned migrations, checksum validation, verified pre-migration backup and fail-fast startup |
| Backup and recovery | Documented backup, integrity verification, restore and rollback procedures |
| Frontend | Existing HTML/CSS/ES Modules interface and PWA assets, with browser tests passing |
| Quality and security | CI quality, tests, security/dependency scans, Rust checks where applicable, frontend tests and Docker image checks |

The release notes must describe actual verified behavior, not every item in the table as automatically proven by CI.

## 3. Explicitly excluded from 1.0.0

These items remain outside the release boundary unless the owner changes the scope in writing:

- PostgreSQL as an application runtime. PostgreSQL DDL and schema tests do not mean the application supports PostgreSQL.
- AWS deployment, Terraform apply, Bedrock/SageMaker live inference or cloud data processing.
- Tailscale or other remote exposure. The default release remains local-only.
- Colibrì as an additional provider (#195).
- Enterprise multi-agent orchestration (#196), autonomous execution claims, and unverified agent-run workflows.
- LinUCB/Learning Engine expansion (#153) and other unfinished learning/feedback roadmap work.
- New embeddings or semantic-search claims. The documented release search behavior is BM25 unless a separate end-to-end feature is proven on main.
- Tasks/queues or other areas documented as schema-only or lacking a complete user-facing API.
- Any feature available only on an unmerged pull request.

Optional cloud code may remain in the repository, but it must stay disabled by default and must not be required for the local release.

## 4. Acceptance criteria

A release candidate cannot be marked ready until all applicable checks below are executed against the same candidate SHA and their evidence is recorded.

1. **Clean installation:** follow the documented installation procedure on a clean environment; no manual undocumented repair.
2. **Configuration and secrets:** start from the example environment file; verify required values, safe defaults, local binding and absence of committed secrets.
3. **Identity:** bootstrap the first administrator; verify login, logout, session revocation, closed registration by default, approval and role restrictions.
4. **Chat:** send a new prompt, continue a conversation, verify streaming and persisted history after backend restart.
5. **Real local inference:** use the configured Ollama instance and actual model; verify readiness and a successful response. Unit tests or mocks do not satisfy this gate.
6. **Gateway and breaker:** verify configured provider selection, fallback behavior and circuit-breaker transitions; verify Python/Rust parity only if the native Rust binding is part of the shipped runtime.
7. **Authorization:** verify organization boundaries, API-key scopes, document permissions and agent-tool permissions with both allowed and denied cases.
8. **Documents:** ingest text and a text-based PDF, retrieve relevant passages and verify that answers expose sources; test unsupported/scanned PDFs and configured size limits.
9. **Migrations:** upgrade a copy of a supported existing SQLite database through all pending migrations; verify data preservation, checksums, foreign keys and integrity. Verify startup aborts safely on an incompatible/newer schema.
10. **Backup and restore:** create a backup, verify integrity, restore into an isolated location and verify representative records. Do not use production data for CI evidence.
11. **Operations:** verify health endpoints, logs without prompt/secret leakage, restart behavior and rollback instructions.
12. **Frontend:** run the browser test suite and manually verify the critical login/chat/admin flows.
13. **Security and quality:** all required CI jobs green on the exact candidate SHA; review dependency audit findings and any accepted exceptions.
14. **Documentation:** install, configuration, supported capabilities, limitations, backup/restore and release notes match the candidate.

Any check not executed is **NOT TESTED**, not PASS. A failed or unsafe check is **BLOCKED**.

## 5. Migration baseline clarification

The current `main` migration registry in `packages/nexaro_core/database/migrations.py` enumerates SQLite migrations 2 through 36, with migration 1 supplied by the composition root. The SQLite and PostgreSQL SQL directories both contain migrations through 0036.

This supersedes historical references to schema v7, v10 or v13 in older documentation. It does **not** establish that every historical user database has been upgraded successfully. RLS-03 must test supported starting schemas against the exact release candidate and inspect the resulting data.

The application currently documents SQLite as its runtime database. PostgreSQL remains excluded from the 1.0 runtime scope.

## 6. Pull-request triage from the current inventory

| PR | Treatment for 1.0 | Reason / required next action |
|---|---|---|
| #183 | Candidate defect fix; not approved | Clock evaluation differs between the Rust PyO3 binding and Python reference. Rebase/update against current main and validate the full differential suite before consideration. |
| #185 | Candidate contract fix; depends on #183 | Defines threshold validation across Python and Rust. Review only after #183 is reconciled with current main. |
| #194 | Candidate follow-up; depends on #185 | Aligns PyO3 input validation, including bool/non-int/out-of-range behavior. Do not evaluate or merge independently of its dependency chain. |
| #190 | Security-tool maintenance candidate | pip-audit update. Validate on current main; the PR is not itself proof that dependency findings are resolved. |
| #189 | Stale-base dependency candidate | FastAPI and boto3 patch updates; its recorded base predates the current main merge. Rebase and run full CI before reconsideration. |
| #192 | Stale-base dependency candidate | python-hcl2 minor update; its recorded base predates the current main merge. Confirm CLI imports and CI after rebase. |
| #193 | Current-base dependency candidate | mypy update targets the current main SHA. Validate full type-check and CI before consideration. |
| #195, #196, #153 | Defer | Optional provider, enterprise orchestration and Learning Engine expansion are not required for the proposed local 1.0 boundary. |
| #197, #187 | Defer unless a release claim depends on them | Benchmark improvements are not user-facing requirements. |
| #79, #112, #116, #118 and related router work | Defer pending separate architecture decision | Do not merge parallel router/adapter/shadow-mode work into 1.0 without a proven dependency and production-mode decision. |

A PR marked mergeable or non-Draft is not thereby approved. No PR in this table is authorized to merge by this scope document.

## 7. Documentation discrepancies to resolve before release

- `README.md`, `ARCHITECTURE.md`, `docs/PRODUCT.md` and `docs/USER_GUIDE.md` do not describe exactly the same product boundary. In particular, some newer interface areas appear in the user guide but are absent or marked partial in the product summary.
- Historical deployment instructions contain migration numbers that are older than the current migration registry.
- Release checklist and release notes from November 2026 describe an earlier baseline and must not be reused as current evidence.
- The release documentation must distinguish implemented, tested, optional, schema-only and not-yet-validated capabilities.

Resolve these discrepancies by checking implementation and tests, then update documentation in a separate, reviewable increment. Do not silently promote a documented or planned feature to supported status.

## 8. Decision gates

- Owner review of this proposed scope: **PENDING**.
- RLS-02 PR/dependency triage: **IN PROGRESS**.
- RLS-03 candidate runtime validation: **NOT STARTED**.
- Tag and publication: **NOT AUTHORIZED / NOT STARTED**.

No release tag, deployment, production migration or merge to `main` is authorized by this document.
