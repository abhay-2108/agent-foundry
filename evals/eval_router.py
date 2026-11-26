#!/usr/bin/env python3
"""
eval_router.py — Evaluates Dynamic Task-to-Skill, Agent & MCP Routing Accuracy.
Uses the production CapabilityIndex in scripts/auto_router.py across benchmark cases.
"""
import json
import sys
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from scripts.auto_router import get_index, route_skill


def route(task: str) -> str:
    """Return top predicted skill name for a task prompt."""
    return route_skill(task, workspace_root=WORKSPACE)


def run_evals():
    evals_file = WORKSPACE / "evals" / "routing_evals.json"
    if not evals_file.exists():
        print(f"[!] Error: {evals_file} not found.")
        sys.exit(1)
    cases = json.loads(evals_file.read_text(encoding="utf-8"))
    idx = get_index(WORKSPACE)
    passed = failed = 0
    print("=" * 72)
    print(f"  DYNAMIC ROUTING EVALUATION BENCHMARK ({len(cases)} Test Cases)")
    print("=" * 72)
    for case in cases:
        plan = idx.route_prompt(case["input"])
        skills = [s["name"] for s in plan["recommendedSkills"]]
        agents = [a["name"] for a in plan["recommendedAgents"]]
        mcps = [m["server"] for m in plan["recommendedMcpServers"]]

        exp_skill = case.get("expected_skill")
        exp_agent = case.get("expected_agent")
        exp_mcp = case.get("expected_mcp")

        ok = True
        details = []
        if exp_skill:
            if not skills or skills[0] != exp_skill:
                ok = False
                details.append(f"skill expected '{exp_skill}', got {skills[:2]}")
        if exp_agent and exp_agent not in agents:
            ok = False
            details.append(f"agent expected '{exp_agent}', got {agents}")
        if exp_mcp and exp_mcp not in mcps:
            ok = False
            details.append(f"mcp expected '{exp_mcp}', got {mcps}")

        if ok:
            passed += 1
            tag = exp_skill or exp_mcp or exp_agent
            print(f"  [PASS] {case['id']}: {tag} (agents={agents[:2]}, mcps={mcps[:2]})")
        else:
            failed += 1
            print(f"  [FAIL] {case['id']}: {'; '.join(details)}")

    accuracy = (passed / len(cases)) * 100
    print("=" * 72)
    print(f"  Accuracy: {passed}/{len(cases)} ({accuracy:.1f}%)")
    print("=" * 72)
    if accuracy >= 90.0:
        print("[+] ROUTING BENCHMARK PASSED!")
        sys.exit(0)
    print("[-] ROUTING BENCHMARK FAILED (Below 90% threshold)")
    sys.exit(1)


if __name__ == "__main__":
    run_evals()
