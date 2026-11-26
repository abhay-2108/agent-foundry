# OpenSpec Phase: Propose (`@lead-orchestrator`)

Generate all required planning artifacts (`proposal.md`, `specs/<cap>/spec.md`, optional `design.md`, `tasks.md`) in dependency order and STOP for user review.

## Steps

1. **Derive Name & Check Root**:
   - Convert the request into a concise kebab-case change name (e.g., `add-oauth-login`).
   - Run `openspec_status` / `openspec_engine.py list --json`. If `"root": null`, confirm with the user before running `init`.

2. **Scaffold Change**:
   - Call `openspec_new_change` or `python scripts/openspec_engine.py new "<name>"`.
   - Pass `--skip-specs` ONLY for pure refactors, tooling, or documentation changes where externally observable behavior does not change.

3. **Build Artifacts in Dependency Order**:
   Follow `openspec_status --change "<name>" --json`:
   - **`proposal.md`** (`requires: []`): Call `openspec_instructions` for `proposal`. Research existing specs (`list --specs`) so existing capability paths are reused verbatim. Fill `Why`, `What Changes`, `Capabilities` (`New` / `Modified`), and `Impact`.
   - **`specs/<capability-path>/spec.md`** (`requires: [proposal]`): One file per listed capability. Follow strict delta rules (`## Purpose` only on new capabilities, `### Requirement:` with `SHALL`/`MUST` $\le 500$ chars, `#### Scenario:` with `WHEN`/`THEN`). For `MODIFIED`, copy the full baseline requirement block from `openspec/specs/`.
   - **`design.md`** (`requires: [proposal]`): Create when cross-cutting changes, new dependencies, data models, security, or performance trade-offs exist. Resolve any spec-altering open questions with the user before continuing.
   - **`tasks.md`** (`requires: [specs, design]`): Break work into small, vertical slices ($\le 100\text{--}150$ lines per task). Every checkbox `- [ ] X.Y ...` must name target files and a runnable verification command. Land tests alongside the group that introduces the behavior.

4. **Strict Validate & Hard Gate**:
   - Run `openspec_validate` (`validate "<name>" --strict --json`). Fix any errors or warnings.
   - **STOP-AFTER-SPEC**: Summarize the created artifacts and prompt: *"The OpenSpec plan is ready for review. Confirm when you're ready to apply it."* Do NOT modify implementation code in this turn.
