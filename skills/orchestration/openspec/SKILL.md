---
name: openspec
description: Use this skill when designing, specifying, implementing, verifying, or archiving software features using Spec-Driven Development (OpenSpec). Automatically triggers on requests to explore an architecture change, create a spec/proposal before coding, implement spec tasks, verify code against specs, or archive completed changes—and whenever an openspec/ directory exists in the workspace.
license: MIT
metadata:
  author: agent-foundry
  upstream: Fission-AI/OpenSpec
  version: "2.0.0"
---

# OpenSpec: Spec-Driven Development for Agent Foundry

OpenSpec prevents **vibe coding** and context drift by enforcing an explicit specification contract (`openspec/changes/<name>/`) between you and specialist agents before implementation begins, then syncing verified deltas into living system specs (`openspec/specs/`).

---

## Architecture & Agent Foundry Enhancements

This native implementation removes upstream Node.js dependencies and resolves four key limitations of vanilla OpenSpec:

1. **Zero-Dependency Python Engine**: [`scripts/openspec_engine.py`](scripts/openspec_engine.py) (and `openspec_*` MCP tools in `agent-foundry`) manage state, DAG dependencies, strict validation, and delta spec merging with Python 3.8+ standard library only.
2. **Graphify-First Context Discovery**: Whenever `graphify-out/graph.json` exists in the workspace, `explore` and `propose` MUST run `graphify query` / `graphify path` before reading raw files, avoiding context window bloat.
3. **Specialist Persona Integration**:
   - **Explore / Propose** $\to$ `@lead-orchestrator` & `@research-analyst` (consult `@llm-council` for high-stakes architectural trade-offs).
   - **Apply** $\to$ `@fullstack-engineer` (respects `<= 100-150` line diff slices and per-task test verification).
   - **Verify (Pre-Archive Gate)** $\to$ `@code-quality-auditor` (`code-reviewer`) + `@security-red-teamer` (`security-vulnerability-scanner`).
   - **Archive** $\to$ `@technical-writer-scribe` records durable architectural decisions into Tier 3 Semantic Memory (`memory_record_fact`) and updates `graphify update .`.
4. **Path & Merge Safety**: Enforces symlink/traversal boundaries on `changeRoot`/`specsRoot`, requires full `MODIFIED` requirement blocks to prevent silent scenario loss, and validates synced main specs *before* archiving `changeRoot`.

---

## Project Root & Auto-Selection Guardrail

Run `python scripts/openspec_engine.py list --json` (or `openspec_status` MCP tool) before writing any OpenSpec files:

- **If `openspec/` exists (`"root": "<path>"`)**: Follow the OpenSpec lifecycle naturally.
- **If `"root": null`**:
  - **Auto-selected** (you chose OpenSpec without the user naming it): Do NOT create `openspec/` silently. Proceed with `plan-and-execute` or normal task execution unless the user wants spec-driven tracking.
  - **Explicit OpenSpec request** (user named `openspec`, `/openspec-*`, or asked for spec-driven workflow): Ask whether to run `python scripts/openspec_engine.py init` first, then continue once confirmed.

---

## Sub-Command & Phase Routing

Load the matching reference guide before executing a specific phase:

| Intent / Trigger | Phase | Persona | Reference |
| :--- | :--- | :--- | :--- |
| Think through an idea, weigh options, inspect architecture | `explore` | `@research-analyst` | [`references/explore.md`](references/explore.md) |
| Create change folder + `proposal.md`, `specs/`, `design.md`, `tasks.md` | `propose` | `@lead-orchestrator` | [`references/propose.md`](references/propose.md) |
| Implement unchecked tasks in `tasks.md` with micro-diffs | `apply` | `@fullstack-engineer` | [`references/apply.md`](references/apply.md) |
| Check completeness, correctness, coherence, and security gate | `verify` | `@code-quality-auditor` | [`references/verify.md`](references/verify.md) |
| Merge delta specs into `openspec/specs/` and move to `archive/` | `archive` | `@technical-writer-scribe` | [`references/sync-and-archive.md`](references/sync-and-archive.md) |

---

## Core Lifecycle State Machine

```
  [Explore] ──► [Propose] ──► 🛑 STOP-AFTER-SPEC ──► [Apply] ──► [Verify Gate] ──► [Sync & Archive]
  (Read-only)   (Draft 4      (Wait for user         (Micro-     (Spec + Code       (Merge deltas,
                 artifacts)    approval)              slices)     + Security)        Memory, Graphify)
```

### Planning Boundary (Non-Negotiable)
`explore` and `propose` authorize **planning artifacts only**. Never edit implementation code during exploration or proposal drafting. After generating the proposal, delta specs, design, and `tasks.md`, **STOP** and ask the user to review before running `apply`.

---

## Quick CLI & MCP Reference

Prefer calling the `agent-foundry` MCP tools (`openspec_status`, `openspec_init`, `openspec_new_change`, `openspec_instructions`, `openspec_validate`, `openspec_archive`) when available, or run [`scripts/openspec_engine.py`](scripts/openspec_engine.py) directly:

```bash
# Check active changes & specs
python scripts/openspec_engine.py list --json
python scripts/openspec_engine.py list --specs --json

# Initialize OpenSpec in a workspace (only on user request)
python scripts/openspec_engine.py init

# Create a new kebab-case change (use --skip-specs only for pure refactors/docs)
python scripts/openspec_engine.py new "<change-name>"

# Inspect artifact dependency graph & task progress
python scripts/openspec_engine.py status --change "<change-name>" --json

# Fetch template, project config context, and dependencies for an artifact or apply
python scripts/openspec_engine.py instructions <proposal|specs|design|tasks|apply|archive> --change "<change-name>" --json

# Validate schema, requirements, scenarios (WHEN/THEN), and task syntax
python scripts/openspec_engine.py validate "<change-name>" --strict --json

# Sync delta specs & archive completed change safely
python scripts/openspec_engine.py sync-specs --change "<change-name>" --json
python scripts/openspec_engine.py archive --change "<change-name>" --yes --json

# Run project health diagnostics
python scripts/openspec_engine.py doctor --json
```

---

## Spec & Delta Syntax Rules (Strict Contract)

1. **Delta Headers**: `## ADDED Requirements`, `## MODIFIED Requirements`, `## REMOVED Requirements`, `## RENAMED Requirements`.
2. **Requirements**: `### Requirement: <name>` using normative `SHALL`/`MUST` language ($\le 500$ chars per behavior description).
3. **Scenarios**: Exactly 4 hashes `#### Scenario: <name>` with `- **WHEN** ...` and `- **THEN** ...` lines.
4. **New Capabilities**: Include `## Purpose` ($\ge 50$ chars) at top of `specs/<capability-path>/spec.md`. Never add `## Purpose` to deltas modifying existing capabilities.
5. **MODIFIED Completeness**: Copy the *entire* existing requirement block (header + description + all scenarios) from `openspec/specs/` before editing so unmentioned scenarios are preserved.
6. **Tasks**: Group under `## N. Group Name` using `- [ ] N.M Description + verification command`. Only mark `- [x]` after fresh execution evidence passes.

---

## Common Rationalizations

| Rationalization | Rebuttal |
| :--- | :--- |
| *"I'll write the code now and generate the spec/tasks afterward."* | Breaks the STOP-after-spec gate and reintroduces vibe-coding drift. Draft and confirm specs first. |
| *"I can put partial text in `## MODIFIED Requirements`."* | Archiving replaces the full requirement block; missing scenarios will be lost. Always copy the full block. |
| *"Tasks are checked off, so I can skip `verify` and archive immediately."* | Checkboxes do not prove scenario coverage or security hygiene. Always run `verify` before `archive`. |
