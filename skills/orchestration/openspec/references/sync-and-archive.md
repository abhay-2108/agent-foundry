# OpenSpec Phase: Sync Specs & Archive (`@technical-writer-scribe`)

Safely merge validated delta specs into living specifications (`openspec/specs/`) and archive the completed change.

## Pre-Archive Checklist
1. Confirm `verify` passed with 0 CRITICAL issues (or user explicitly acknowledged warnings/incomplete items).
2. Confirm archive target `openspec/changes/archive/YYYY-MM-DD-<name>/` does not already exist (prevents silent collision).

## Safe Two-Phase Sync & Archive
1. **Sync Delta Specs First**:
   - Call `openspec_engine.py sync-specs --change "<name>" --json` (or `openspec_archive`, which runs sync + validation BEFORE moving `changeRoot`).
   - Delta rules enforced:
     - `## ADDED Requirements`: Creates new main spec (copying `## Purpose`) or appends/updates requirement in existing main spec.
     - `## MODIFIED Requirements`: Replaces the matching requirement block while leaving unmentioned requirements untouched.
     - `## REMOVED Requirements`: Deletes the requirement; retires the entire capability file only when `.openspec.yaml` declares `retire_capabilities: true` and no authored sections remain.
     - `## RENAMED Requirements`: Renames `FROM:` to `TO:`.
   - Validates all updated main specs (`validate --specs`) immediately. If validation fails, halts and leaves `changeRoot` untouched.

2. **Move to Archive**:
   - Moves `openspec/changes/<name>/` into `openspec/changes/archive/YYYY-MM-DD-<name>/` (preserving `.openspec.yaml`).

3. **Agent Foundry Post-Archive Hooks**:
   - **Semantic Memory**: Record enduring architectural decisions from `design.md` / `proposal.md` via `memory_record_fact` and log milestone via `memory_log_episode`.
   - **Knowledge Graph**: If `graphify-out/graph.json` exists in the workspace, run `graphify update .` so the codebase graph stays current.
