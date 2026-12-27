---
name: session-handoff
description: >-
  Use when wrapping up a feature, refactor, bug fix, or iteration in AgentFoundry
  to distill established facts, update docs/code-map/current.md, record hardening
  items, and run architecture and documentation integrity checks for future sessions.
---

# Session Handoff & Knowledge Distillation

Execute this checklist whenever wrapping up a substantive change or preparing to hand off work to a future session.

## 1. Review What Actually Changed

Run `git status -sb` and `git diff --stat` (or `git log -n 5 --stat`) to verify every changed module, interface, route, or migration. Do not rely on memory.

## 2. Distill Long-Lived Facts (Single Source of Truth)

Check each applicable row in `docs/workflow/agent-context.md`:

- **Module boundaries, new packages, or public contracts changed**:
  - Update `docs/architecture.md` and `docs/code-map.md`.
  - Add or tighten rules in `src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java` if a new dependency boundary was established.
- **Business rules, permissions, or ownership changed**:
  - Update `docs/business-rules.md` and the owning topic doc in `docs/design/`.
- **Major irreversible design choice made**:
  - Add a numbered ADR in `docs/decisions/` and register it in `docs/decisions/README.md`.
- **Frontend routes, shared UI abstractions, or API conventions changed**:
  - Update `docs/code-map.md` and `CONTRIBUTING.md#前端` if conventions changed.
- **Non-blocking issues discovered during work**:
  - Add concise, verifiable rows to `docs/iterations/hardening.md`.

Never copy field lists, full directory trees, or SQL DDL into docs—link to source files, tests, and Flyway scripts instead.

## 3. Update Dynamic Handoff (`docs/iterations/current.md`)

1. Update task statuses and handoff notes for any tasks touched in the current task table; remove completed tasks when closing an iteration (after confirming their durable rules are recorded in Step 2).
2. Prepend a single-line entry to the **近期演进摘要** table:
   `YYYY-MM-DD | 主题（分支或提交） | 确立的新事实与查阅入口`
3. Keep the rolling digest to **5–8 entries**. Before trimming an older entry, confirm any still-relevant convention already lives in `docs/code-map.md`, `docs/architecture.md`, `docs/business-rules.md`, or `docs/design/`.

## 4. Verify Guardrails Before Delivery

1. Run boundary and documentation integrity tests:
   `mvn -Dtest=ArchitectureBoundaryTest,DocumentationIntegrityTest test`
   (or full `mvn test` when backend code changed).
2. Run `git diff --check` to ensure clean whitespace and no stray temporary files staged from `.run/`.
3. Summarize the outcome, verification status, and any open blockers or follow-ups in the final response.
