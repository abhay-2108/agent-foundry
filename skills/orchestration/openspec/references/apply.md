# OpenSpec Phase: Apply (`@fullstack-engineer`)

Execute tracked tasks from `openspec/changes/<name>/tasks.md` cleanly and incrementally.

## Steps

1. **Load Instructions & Context**:
   - Call `openspec_instructions(target="apply", change_name="<name>")` or `python scripts/openspec_engine.py instructions apply --change "<name>" --json`.
   - Verify `state != "blocked"`. If required planning artifacts are missing, stop and complete them first.
   - Re-read every file listed in `contextFiles` (`proposal.md`, `specs/`, `design.md`, `tasks.md`) directly from disk.

2. **Execute Tasks Sequentially**:
   For each unchecked `- [ ]` task in `tasks.md`:
   - Route to relevant domain skills automatically (e.g., `backend-architecture`, `frontend-design`, `bug-hunter`, `mcp-tool-integrator`, `docx`/`pptx`).
   - Keep each change minimal and strictly scoped to the current task ($\le 100\text{--}150$ lines per slice; split if larger).
   - Run the task's verification command (`pytest`, `npm test`, `git diff --stat`, etc.) and confirm exit code `0`.
   - **Only after verification passes**, tick the exact checkbox line in `tasks.md`: `- [ ]` $\to$ `- [x]`.

3. **Pause & Surface Conditions**:
   - Pause immediately if a task conflicts with `specs/` or `design.md`, introduces unapproved scope, or fails tests repeatedly. Suggest updating the change artifacts (`update`) rather than silently deviating from the spec.

4. **Completion Handoff**:
   - When all checkboxes are `- [x]`, report progress (`N/N tasks complete`) and immediately proceed to (or offer) the `verify` gate before archiving.
