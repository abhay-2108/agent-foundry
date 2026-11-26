# OpenSpec Phase: Verify (`@code-quality-auditor` + `@security-red-teamer`)

Mandatory quality, spec-fidelity, and security verification gate before archiving an OpenSpec change.

## Verification Dimensions

1. **Completeness**:
   - Confirm `tasks.md` has `0` remaining unchecked tasks (`progress.remaining == 0`) via `openspec_status`.
   - Run `openspec_validate --strict`.
   - Check every `## ADDED` / `## MODIFIED` requirement against actual source code; check `## REMOVED` requirements against baseline behavior to confirm removal is complete; confirm `## RENAMED` behavior remains intact.

2. **Correctness**:
   - Map each `#### Scenario:` to actual test cases or runtime verification evidence (`exit_code == 0`).

3. **Coherence & Quality Gates**:
   - Verify implementation matches `design.md` decisions.
   - Apply [`code-reviewer`](../../../software-engineering/code-reviewer/SKILL.md) (Correctness, Readability, Architecture, Security, Performance) and [`security-vulnerability-scanner`](../../../ai-security-safety/security-vulnerability-scanner/SKILL.md) (OWASP Top 10, secret detection, path safety) across modified files.
   - Run `evaluate_risk` on any deployment/migration commands.

## Report Format

Classify findings as:
- **CRITICAL**: Incomplete tasks, missing requirement implementation, unremoved deprecated code, failing tests, or security vulnerabilities (blocks archive).
- **WARNING**: Spec/design divergence or uncovered scenario edge cases.
- **SUGGESTION**: Style/pattern polish.

Only declare **"Ready for archive"** when **CRITICAL == 0** and all applicable checks ran with fresh evidence.
