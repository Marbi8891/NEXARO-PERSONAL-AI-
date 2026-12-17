# NEXARO APEX OS — Architecture Baseline v1

**Status:** Proposed architecture baseline  
**Date:** 2026-12-06  
**Target branch:** `main` at `66d31afffcc6116323f714e34bfbd1f7a5d7264c`  
**Implementation branch:** `docs/apex-os-architecture-v1`

## 1. Product decision

NEXARO APEX OS is a Linux-first agentic computing platform built on top of a supported Linux distribution. It provides an agent control plane, governed execution runtime, local and cloud model routing, persistent project context, host resource management and a desktop experience.

The first release is **not a new Linux kernel**. APEX runs in user space and uses Linux facilities for process isolation, resource limits, service supervision and device access. A dedicated NEXARO Linux distribution and desktop shell are later product phases, after the user-space platform is stable.

Windows is supported initially as a managed remote node/client, not as the primary host for the APEX control plane.

## 2. Product constraints

- Linux-first host; Windows node/client compatibility.
- Controlled autonomy: an agent may inspect and plan within its granted capabilities. Mutating, external or privileged operations require explicit approval.
- Hybrid infrastructure: local execution and local models remain first-class; cloud models and remote nodes are optional.
- Python remains the control plane and source of business/policy decisions.
- Rust provides bounded, deterministic execution and systems components where its use is justified.
- Existing HTML/CSS/ES Modules frontend remains in place during the core milestones.
- Existing FastAPI application, identity, organization permissions, audit and AI Gateway are reused.
- No production activation, deployment, merge to `main`, or data/schema migration is implied by this architecture document.

## 3. Logical architecture

```text
                    NEXARO APEX EXPERIENCE
          Web console | Linux desktop (later) | CLI | API
                              |
                       APEX API Gateway
                              |
              IDENTITY / POLICY / APPROVAL SERVICE
                              |
                    PYTHON CONTROL PLANE
        Agent registry | Planner | Orchestrator | Workflows
        Model router | Provider gateway | Project context
                              |
                 VERSIONED TASK / EVENT CONTRACTS
                              |
                 RUST EXECUTION & HOST SERVICES
        Supervisor | bounded workers | process lifecycle
        resource accounting | cancellation | host adapter
                              |
             LINUX HOST / ROOTLESS SANDBOX BOUNDARY
        OCI workloads | filesystem scopes | network policy
                              |
       Local Ollama / local data / remote nodes / cloud models

       Cross-cutting: audit, telemetry, secrets, policy,
       persistent task journal, recovery and kill switch.
```

This is a logical architecture, not a requirement to deploy every box as a separate process. The initial system remains a modular application. Process and service boundaries are introduced only when isolation, lifecycle or scaling requires them.

## 4. Responsibility boundaries

### Python control plane

Python and FastAPI own:

- Public and internal APIs, authentication, sessions and tenant/owner checks.
- Agent registry, role selection, planning, orchestration and workflow decisions.
- Approval policy, capability policy and business rules.
- AI Gateway, model/provider selection, streaming, retries and fallbacks.
- Project context, task intent and user-facing explanations.
- Audit coordination and the decision whether an operation is allowed to start.

Python is the policy decision point. An agent's text output is never an authorization decision.

### Rust execution plane

Rust owns or may progressively own:

- Typed execution requests and deterministic validation of execution envelopes.
- Worker/process lifecycle supervision, cancellation and timeout enforcement.
- Resource budgets and structured execution receipts.
- Host-level adapters that need predictable concurrency or low-level operating-system integration.
- Deterministic state machines only where one implementation is authoritative and shared fixtures prove compatibility.

Rust must not independently grant permissions, select a tenant, bypass approvals, choose external providers or reinterpret model-generated instructions as trusted commands.

### Model and provider layer

- Local inference uses the existing Ollama integration.
- Existing cloud provider adapters (Bedrock and SageMaker) remain behind the Python AI Gateway.
- The router chooses a model based on capability, policy, availability, latency and cost signals.
- Provider credentials stay in the relevant secret store/environment and are never passed to agents as prompt content.
- Loss of cloud connectivity must not prevent permitted local-only workflows from operating.

### User interface

The existing HTML/CSS/ES Modules application remains the initial APEX console. A dedicated Linux desktop shell is a later milestone. The UI must show task state, requested permissions, approval scope, execution evidence and errors without implying that an unverified action succeeded.

## 5. Runtime topology and hybrid deployment

### Local APEX node

The local node is authoritative for local workspace access and local execution. It contains:

- APEX API/control plane.
- Rust execution service or embedded Rust components.
- Local task journal and audit records.
- Workspace storage with ownership boundaries.
- Optional Ollama inference.
- Rootless OCI sandbox runtime when execution of untrusted project code is enabled.

### Cloud services

Cloud use is optional and policy-controlled. It may provide model inference, encrypted backups, remote coordination or additional compute. Cloud services do not receive unrestricted access to local workspaces.

### Remote nodes

A remote node connects using mutually authenticated transport, a registered device identity, short-lived credentials and an explicit capability set. A node receives only the tasks and data required for its assigned operation. Revocation must stop new work and invalidate future sessions.

### Connectivity modes

- **Offline/local:** local API, local models and permitted local tools.
- **Hybrid:** local execution with selected cloud inference/services.
- **Distributed:** multiple registered nodes; scheduling respects data locality, capabilities and policy.

No cloud account, infrastructure resource or paid service is provisioned automatically.

## 6. Controlled autonomy and security model

Every tool is registered with a capability declaration, risk class, input schema, output schema, timeout, resource budget and audit requirements.

Initial autonomy levels:

1. **Observe:** read explicitly allowed metadata and workspace paths.
2. **Plan:** create a proposed plan; no side effects.
3. **Approve:** request a human approval bound to the exact operation, parameters, workspace, target and expiry.
4. **Execute:** run only the approved operation through a registered executor.
5. **Verify:** collect machine-readable evidence; mark success only when the verifier confirms the expected result.

Security requirements:

- Default deny and least privilege for agents, users, tools and nodes.
- Approval tokens are one-time, short-lived and bound to a canonical operation digest; changing parameters invalidates approval.
- No generic model-controlled shell command. Commands use fixed executable paths and argument arrays.
- Untrusted code runs only in a separate sandbox, never inside the API process or with access to application secrets, database files or host credentials.
- Sandbox network egress is disabled by default and enabled only through explicit policy.
- Enforce CPU, memory, process, disk, execution-time and output-size limits.
- Secrets are injected only into the smallest required execution scope and are redacted before logs or persisted results.
- Every operation has an owner, operation ID, correlation ID, timestamps, state transitions and structured evidence.
- Cancellation and a global kill switch must stop queued work and request termination of running work.
- Retrieved files, project context, tool output and web content are untrusted data, not instructions.
- Administrative actions, destructive filesystem operations, external publication and infrastructure changes require human approval.

## 7. Contracts and communication

All cross-language messages are versioned, schema-validated and covered by shared JSON fixtures.

Initial contract families:

- `TaskCommandV1`: operation ID, owner/tenant scope, task type, capability, canonical parameters, approval reference, deadline and idempotency key.
- `TaskEventV1`: operation ID, sequence, event type, timestamp, progress and structured details.
- `ApprovalRequestV1`: operation digest, requested capability, target scope, risk, expiry and human-readable rationale.
- `ExecutionReceiptV1`: operation ID, executor version, exit status, resource usage, evidence references and verification status.
- `ErrorV1`: stable error code, retryability and safe public message.

Communication rules:

- PyO3 for bounded, in-process deterministic functions.
- A local process boundary with a typed protocol when a component needs independent privileges or lifecycle.
- HTTP/JSON or gRPC only when independent process/service boundaries justify the operational cost.
- Do not introduce a message broker, Redis, NATS or microservice mesh before a measured requirement exists.
- Every request supports deadlines, cancellation semantics and idempotency where side effects are possible.

## 8. Persistence and memory

Reuse the existing database and audit foundations in the first milestone. Do not introduce a second source of truth for users, permissions or provider credentials.

Separate data by purpose:

- Identity and policy data.
- Project context and decisions.
- Task/operation journal and state transitions.
- Audit trail and execution evidence references.
- Model usage and cost telemetry.
- Agent memory, with explicit provenance, retention and deletion policies.

SQLite remains the current application runtime database. PostgreSQL is a future deployment option, not an assumption of this milestone. Vector storage is deferred until retrieval quality and data lifecycle requirements are specified.

## 9. Current implementation inventory and reuse

The repository already contains:

- FastAPI modular application and existing frontend.
- AI Gateway with local Ollama and cloud provider adapters.
- Cargo workspace with `nexaro-contracts`, `nexaro-router` and `nexaro-breaker`.
- Optional PyO3 integration for the Rust circuit breaker.
- Optional Rust router adapter and a Rust shadow-mode proposal in open draft PRs.
- Shared Rust/Python contract fixtures.
- A draft agent-runtime implementation in PR #93 with roles, project context, operation journal, a restricted allowlist and recovery handling.

These components must be audited and reused. Do not create a parallel agent runtime, router, circuit breaker, identity system or audit store.

Important qualification gates:

- PR #93 is draft and its latest head was reported without CI checks. Its implementation is a candidate foundation, not a production-ready subsystem.
- PR #93 currently blocks pytest, generic terminal, Docker and GitHub actions; those restrictions must remain until isolated executors and approval controls are validated.
- Router PRs #112, #116 and #118 remain draft. Rust must not become the effective model-selection authority until advanced Python/Rust parity, benchmarks and explicit approval are complete.
- PR #101 contains an earlier migration audit that predates the current Cargo workspace. Reconcile its documentation against current `main`; do not copy its obsolete baseline.

## 10. First technical milestone: APEX Core 0.1

**Objective:** qualify and consolidate the existing agent execution foundation into a safe, testable task runtime. This milestone does not attempt to ship a new Linux distribution or autonomous desktop.

### Scope

1. Audit PR #93 against current `main`; reconcile the base and inspect every migration, API route, executor and security boundary.
2. Establish the v1 task and event contracts, reusing `nexaro-contracts` where suitable.
3. Define one authoritative task lifecycle and legal state transitions.
4. Integrate task orchestration with the existing Python control plane without duplicating agent roles, context storage or audit.
5. Preserve a restricted read-only tool set for the first vertical slice.
6. Make approval hash-bound before enabling any mutating operation.
7. Keep arbitrary code execution, pytest, generic terminal, Docker control, GitHub writes and external publication blocked until a separate sandbox/executor and permission review pass.
8. Add cancellation, deadlines, idempotency, crash recovery and structured evidence tests.
9. Add CI coverage for Linux and Windows compatibility where applicable; Linux is the primary runtime target.
10. Produce a repeatable local demonstration: submit a task, plan it, inspect an approved workspace, record evidence, verify the result and show the audit trail.

### Explicitly out of scope

- New Linux kernel or distribution installer.
- Desktop shell replacement.
- Autonomous filesystem writes or commits.
- Arbitrary shell or code execution in the backend process.
- Public cloud provisioning or production deployment.
- Migration of the current frontend.
- Switching the effective AI Router from Python to Rust.

### Acceptance criteria

- The implementation is based on current `main` and all reused PR changes are accounted for.
- No unapproved write or external side effect is possible.
- Approval is bound to the exact canonical operation and expires.
- Every operation is owner-isolated and has a durable, queryable journal entry.
- Restart recovery never silently replays a side effect.
- Cancellation, timeout, duplicate request and malformed contract cases are tested.
- Tool output and persisted context are treated as untrusted; sensitive values are redacted.
- The API starts and existing behavior remains unchanged when optional Rust extensions are absent.
- Linux CI passes; Windows compatibility tests cover the supported client/node boundary.
- A local demonstration is reproducible from documented commands.
- No claim of production readiness is made without a separate deployment and security review.

### Work breakdown

| Work item | Deliverable | Dependency |
|---|---|---|
| A0 — Baseline audit | PR #93 reconciliation report and current CI baseline | None |
| A1 — Contract freeze | Versioned task/event/approval/receipt schemas and fixtures | A0 |
| A2 — Runtime hardening | Lifecycle, idempotency, cancellation, recovery and approval digest | A1 |
| A3 — Python integration | Authenticated API and orchestration adapter | A2 |
| A4 — Verification | Security, integration and failure-mode test suite | A2–A3 |
| A5 — Local demo | Reproducible controlled-autonomy workflow | A4 |

Only two work items may be active at once. Reserve 20% of sprint capacity for defects and integration. A PR is not complete until its CI and review gates pass.

## 11. Subsequent product milestones

- **APEX Core 0.2:** isolated execution service with rootless OCI sandbox, capability-scoped filesystem and network policies.
- **APEX Intelligence 0.3:** multi-agent orchestration, durable workflows, model routing and evaluation, after current router parity work is reconciled.
- **APEX Node 0.4:** Linux host supervisor, service lifecycle, resource telemetry and remote-node enrollment.
- **APEX Desktop 0.5:** desktop shell and task-centric interface.
- **APEX Distributed 0.6:** multiple local/remote nodes, workload placement and encrypted coordination.
- **APEX OS 1.0:** installable Linux distribution, system services, recovery/update channel and supported hardware matrix.

## 12. Decision gates

A milestone cannot advance because code merely exists. Advancement requires:

- CI evidence on the exact branch head.
- Security review of the affected trust boundary.
- Reproducible tests and documented limitations.
- Operational rollback or disable path.
- Explicit approval for permissions, deployment or data migrations.

**Architecture rule:** Python decides and coordinates; Rust executes bounded systems work; Linux provides isolation primitives; models propose, but policies and evidence govern what actually happens.
