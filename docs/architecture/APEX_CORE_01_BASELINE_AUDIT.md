# APEX Core 0.1 — Baseline audit

**Date:** 2026-12-06  
**Target:** `main`  
**Working branch:** `feat/apex-core-01-baseline-audit`  
**Status:** Initial repository/PR audit; implementation not yet authorized by evidence

## 1. Purpose

Establish a current-main baseline before implementing APEX Core 0.1. This document records repository facts and the work required to qualify the existing agent runtime. It does not certify the draft implementation as secure or production-ready.

## 2. Current repository baseline

The repository is a modular Python/FastAPI application with an HTML/CSS/ES Modules frontend, an AI Gateway, local Ollama integration, cloud-provider adapters, SQLite migrations, and an existing Cargo workspace with Rust components.

The current README describes the existing application as implemented in several areas, including identity, audit, organization permissions, AI Gateway, agents, documents, and operations. Those statements describe repository functionality; deployment-specific operation still requires independent verification.

The proposed APEX architecture in PR #120 correctly establishes these boundaries:

- Python/FastAPI remains the control plane and policy decision point.
- Rust is limited to bounded, deterministic systems work.
- Local execution and local inference remain first-class; cloud is optional and policy-controlled.
- Linux is the primary host. Windows is initially a client/managed node.
- The first milestone is a user-space platform, not a new kernel or installable Linux distribution.
- Mutating, privileged, or external operations require explicit approval bound to the exact operation.

## 3. Existing work to reuse

| Work | Current observed status | Treatment |
|---|---|---|
| PR #93 — verified backend operation runtime | Open draft. Description reports project context, operation journal, restricted allowlist and recovery handling. Its description explicitly says the latest HEAD had no completed CI checks. | Candidate foundation only. Audit source and current HEAD before reuse. |
| PR #120 — APEX OS architecture | Open draft. Adds architecture baseline and ADR. | Keep as design reference; reconcile its base before treating it as current. |
| PR #112 — Rust PyO3 router adapter | Open draft. CI passed on the stated historical SHA, but advanced differential parity is not established. | Keep optional; do not activate as effective router. |
| PR #116 — Rust shadow mode | Open draft. Its description limits the comparison to the basic router. | Keep shadow-only pending advanced parity. |
| PR #118 — advanced differential harness | Open draft and stacked on #112. | Review results and dependency chain before relying on it. |
| PR #122 — Python/Rust benchmark | Open draft and stacked on #112. | Use as evidence only for the tested workloads and environment. |
| PR #128 — intelligent model failover ADR | Open draft, documentation-only. | Reconcile with the current AI Gateway before implementation. |

## 4. Staleness and integration risk

A comparison of `main` with `docs/apex-os-architecture-v1` reports:

- Architecture branch: 2 commits ahead and 47 commits behind.
- Merge base: `66d31afffcc6116323f714e34bfbd1f7a5d7264c`.
- Current main comparison base: `a9264a594b240d68eb9e0e1c732a56bdc7e8f23e`.

Therefore PR #120 must be reconciled with current `main` before implementation work is stacked on it. Do not merge the stale branch blindly.

The PR #93 description also records that its latest reported HEAD did not have completed CI checks. Treat all claims in that PR as unverified until the exact current head is inspected and CI is run against it.

## 5. APEX Core 0.1 implementation gates

### A0 — Baseline and reconciliation

- Record current `main` SHA and CI status.
- Identify the exact head branch and SHA for PR #93.
- Compare every changed file in PR #93 with current `main`.
- Review migrations, API routes, task lifecycle, tool allowlist, filesystem access, audit redaction, ownership checks and restart recovery.
- Resolve conflicts and stale assumptions without force-pushing or rewriting shared branches.
- Produce a file-by-file reuse/replace/defer decision.

### A1 — Contract freeze

Freeze versioned contracts for task commands, task events, approval requests, execution receipts and errors. Reuse existing Rust/Python contract crates and fixtures where they already cover the need. Do not create a second contract system.

### A2 — Runtime hardening

Require one authoritative lifecycle, owner isolation, idempotency, deadlines, cancellation, crash recovery without automatic side-effect replay, structured evidence and operation-digest-bound approvals.

### A3 — Python integration

Integrate the runtime through existing FastAPI identity, authorization, audit and AI Gateway foundations. Do not create a parallel identity or policy system.

### A4 — Verification

Add tests for authorization, malformed contracts, duplicate operations, expiry, cancellation, timeout, restart recovery, symlink/path traversal, secret redaction, and failure handling. Run the complete repository checks on the exact branch head.

### A5 — First vertical slice

Demonstrate a local read-only task: submit, plan, inspect an explicitly permitted workspace, record evidence, verify the result and retrieve its audit trail.

## 6. Initial security posture

Until the gates above pass:

- Keep arbitrary shell execution disabled.
- Keep untrusted code execution and pytest disabled in the API/backend process.
- Keep filesystem writes, commits, GitHub mutations, Docker control and external publication blocked.
- Do not let model output grant permissions or authorize tools.
- Do not enable cloud fallback by default.
- Do not activate Rust as the effective model router.
- Do not change production deployment, secrets, database schema or user data.

Any later executor for untrusted code must run in a separate sandbox with explicit CPU, memory, process, disk, time and network limits, and without access to application secrets or the primary database.

## 7. Acceptance criteria for APEX Core 0.1

- The implementation is reconciled against current `main`.
- Existing identity, policy, audit, gateway and contract foundations are reused.
- No unapproved write or external side effect is possible.
- Approvals are one-time, short-lived and bound to canonical operation parameters and target scope.
- Every operation has an owner, stable ID, journal entry and structured evidence.
- Restart recovery never silently replays side effects.
- Optional Rust components may be absent without breaking the existing API.
- Linux CI and supported Windows client/node checks pass on the exact release candidate SHA.
- A reproducible local read-only demonstration and its commands are documented.
- No production-readiness claim is made without a separate security and deployment review.

## 8. Next action

Complete A0 by inspecting the exact PR #93 head and reconciling its implementation with current `main`. Do not start a parallel runtime or make production changes before that review is complete.
