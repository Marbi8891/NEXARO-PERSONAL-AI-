# ADR-APEX-OS-001: NEXARO APEX OS as a Linux-first agentic platform

**Status:** Proposed  
**Date:** 2026-12-06  
**Decision owners:** NEXARO project owner

## Context

NEXARO currently runs as a modular Python/FastAPI application with a local-first AI Gateway. The repository now includes a Cargo workspace, shared contracts, a Rust router and circuit breaker, and optional PyO3 integration. A separate draft pull request contains a restricted agent execution runtime, project context and an operation journal.

The product direction is to evolve NEXARO into an agentic operating environment with controlled autonomy and hybrid local/cloud infrastructure.

## Decision

1. Build NEXARO APEX OS as a user-space platform on a supported Linux distribution. Do not build a new kernel in the initial product phases.
2. Keep Linux as the primary host. Support Windows first as a managed client/remote node.
3. Keep Python/FastAPI as the control plane and policy decision point.
4. Use Rust for bounded, deterministic systems execution, supervision and resource-aware components where justified by measurable requirements.
5. Keep local inference and local execution first-class. Cloud models and remote compute are optional and governed by explicit policy.
6. Reuse existing identity, organization permissions, AI Gateway, audit, contracts and agent-runtime work. Do not create parallel implementations.
7. Use controlled autonomy: read and plan within granted capabilities; require explicit, operation-bound approval for mutation, external side effects or privileged work.
8. Keep the existing web frontend during the core milestones. A dedicated desktop shell and Linux distribution are later milestones.

## Consequences

- The first milestone focuses on qualifying the existing agent runtime, freezing task/event contracts, hardening approval and lifecycle semantics, and proving a local read-only vertical slice.
- The current Python router remains authoritative. Rust router activation requires advanced parity, reproducible benchmarks and explicit approval.
- Arbitrary code execution remains disabled until a separate sandbox boundary is implemented and reviewed.
- No cloud infrastructure, production deployment, database migration or merge to `main` is authorized by this decision.
- Future components must expose versioned contracts, auditable state transitions, cancellation and rollback/disable mechanisms.

## Alternatives considered

- **New Linux kernel:** rejected for the initial phases because it would delay product validation and duplicate a mature host operating system.
- **Immediate microservice decomposition:** rejected until separate process boundaries are justified by isolation, lifecycle or scale requirements.
- **Rust-only platform:** rejected because current provider, agent, policy and application capabilities are implemented in Python and should be reused.
- **Cloud-first orchestration:** rejected because local-first execution and data control are product requirements.
