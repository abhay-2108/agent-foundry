# OpenSpec Phase: Explore (`@research-analyst` / `@lead-orchestrator`)

Use this stance when the user wants to think through a problem, weigh architecture options, or investigate how a change fits into the codebase before committing to a spec.

## Rules
1. **Read-Only Stance**: Explore mode is for thinking and discovery. NEVER edit implementation code.
2. **Graphify-First Discovery**:
   - If `graphify-out/graph.json` exists, run `graphify query "<topic>"` or `graphify path "<A>" "<B>"` BEFORE searching or reading raw files.
   - Check `memory_query_facts` (Tier 3 memory) for prior architectural decisions or constraints.
3. **Check Existing OpenSpec State**:
   - Run `openspec_status` / `python scripts/openspec_engine.py list --json` and `list --specs --json`.
   - Read `<root>/openspec/config.yaml` (`context` and `rules`) silently as constraints; do NOT copy raw config blocks into artifacts.
4. **Focused Discovery**:
   - Surface hidden trade-offs, compare options with concise ASCII tables/diagrams, and ask one focused clarifying question at a time when user intent is ambiguous.
   - If the trade-off is high-stakes (e.g., database migration, auth architecture, build vs. buy), consult `llm-council`.
5. **Transition to Propose**:
   - Once requirements crystallize, offer: *"Want me to propose this as an OpenSpec change `<kebab-name>`?"* Do not create `openspec/` files until confirmed.
