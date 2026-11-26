#!/usr/bin/env python3
"""
sync_to_global.py — Synchronizes all skills, agents, workflows, configs, and commands
from the repository workspace to global installations for Antigravity and OpenCode.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# Base paths dynamically resolved with environment variable overrides
WORKSPACE = Path(os.environ.get("AGENT_FOUNDRY_WORKSPACE", Path(__file__).resolve().parent.parent))
GEMINI_DIR = Path(os.environ.get("GEMINI_DIR", Path.home() / ".gemini"))
AGENT_FOUNDRY_GLOBAL = Path(os.environ.get("AGENT_FOUNDRY_GLOBAL", GEMINI_DIR / "agent-foundry"))
GEMINI_CONFIG = GEMINI_DIR / "config"
GEMINI_CONFIG_SKILLS = GEMINI_CONFIG / "skills"
OPENCODE_DIR = Path(os.environ.get("OPENCODE_DIR", Path.home() / ".opencode"))

if os.name == "nt":
    default_opencode_roaming = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "opencode"
else:
    default_opencode_roaming = Path.home() / ".config" / "opencode"
OPENCODE_ROAMING = Path(os.environ.get("OPENCODE_ROAMING", default_opencode_roaming))
OPENCODE_AGENTS = OPENCODE_ROAMING / "agents"
OPENCODE_COMMANDS = OPENCODE_ROAMING / "commands"

IGNORE_PATTERNS = shutil.ignore_patterns(
    ".git", ".memory", ".pytest_cache", "__pycache__", "*.pyc", 
    "*.db", "*.sqlite*", "scratch", "tmp", ".venv", "env", "node_modules"
)


def run_pre_sync_validations():
    """
    Executes automated test suites across all core modules before deploying to global dirs.
    Guarantees that broken code or regressed tools are never synced to the ecosystem.
    """
    print("[*] 0. Running pre-sync verification suites...")
    tests = [
        ("Agent Foundry FastMCP Server", [sys.executable, str(WORKSPACE / "mcp_servers" / "agent_foundry_server.py"), "--test"]),
        ("3-Tier Memory Engine & Poisoning Guardrails", [sys.executable, str(WORKSPACE / "memory" / "memory_engine.py"), "--test"]),
        ("Skills & Agents Spec Validator", [sys.executable, str(WORKSPACE / "scripts" / "validate_skills.py")]),
        ("Routing Accuracy Benchmark (25 Cases)", [sys.executable, str(WORKSPACE / "evals" / "eval_router.py")]),
    ]
    for name, cmd in tests:
        print(f"    -> Verifying {name}...")
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(WORKSPACE),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Pre-sync validation timed out on {name} (>300s). Aborting global sync.")
        if proc.returncode != 0:
            print(f"    [!] FAILED: {name} failed with exit code {proc.returncode}")
            if proc.stdout:
                print(proc.stdout)
            if proc.stderr:
                print(proc.stderr)
            raise RuntimeError(f"Pre-sync validation failed on {name}. Aborting global sync.")
        print(f"       [PASS] {name}")
    print("    [+] All pre-sync validations passed successfully!\n")

def sync_agent_foundry_global():
    print("[*] 1. Syncing workspace to global Agent Foundry (~/.gemini/agent-foundry)...")
    AGENT_FOUNDRY_GLOBAL.mkdir(parents=True, exist_ok=True)
    
    top_dirs = ["agents", "benchmarks", "mcp_servers", "memory", "references", "skills", "workflows"]
    for d in top_dirs:
        src = WORKSPACE / d
        dst = AGENT_FOUNDRY_GLOBAL / d
        if src.exists():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst, ignore=IGNORE_PATTERNS)
            print(f"    [+] Mirrored {d}/ -> {dst}")
            
    # Copy root documentation and config files
    for f in ["README.md", ".gitignore"]:
        src = WORKSPACE / f
        dst = AGENT_FOUNDRY_GLOBAL / f
        if src.exists():
            shutil.copy2(src, dst)
            print(f"    [+] Copied {f} -> {dst}")

def sync_shared_references():
    print("[*] 2. Syncing canonical references/ to global directories (~/.gemini/config/references, etc.)...")
    ref_src = WORKSPACE / "references"
    if not ref_src.exists():
        return
        
    targets = [
        GEMINI_CONFIG / "references",
        AGENT_FOUNDRY_GLOBAL / "references",
        OPENCODE_ROAMING / "references",
        OPENCODE_DIR / "references"
    ]
    for dst in targets:
        dst.mkdir(parents=True, exist_ok=True)
        for f in ref_src.glob("*.md"):
            shutil.copy2(f, dst / f.name)
        print(f"    [+] Mirrored references/ -> {dst}")

def sync_antigravity_config_skills():
    print("[*] 3. Syncing skills to Antigravity global config (~/.gemini/config/skills)...")
    GEMINI_CONFIG_SKILLS.mkdir(parents=True, exist_ok=True)
    
    # Locate all SKILL.md files under WORKSPACE/skills
    ref_src = WORKSPACE / "references"
    active_skills = {p.parent.name for p in (WORKSPACE / "skills").rglob("SKILL.md")}

    # Purge obsolete skills
    for existing in GEMINI_CONFIG_SKILLS.iterdir():
        if existing.is_dir() and existing.name not in active_skills:
            shutil.rmtree(existing)
            print(f"    [-] Purged obsolete skill from global config: {existing.name}")

    skill_count = 0
    for skill_file in (WORKSPACE / "skills").rglob("SKILL.md"):
        skill_dir = skill_file.parent
        skill_name = skill_dir.name
        
        # Copy to flat directory in GEMINI_CONFIG_SKILLS for native Antigravity discovery
        target_dir = GEMINI_CONFIG_SKILLS / skill_name
        if target_dir.exists():
            shutil.rmtree(target_dir)
        shutil.copytree(skill_dir, target_dir, ignore=IGNORE_PATTERNS)

        # Self-contained portability guarantee (resolving Issue #361):
        # Bundle references/ directly inside each deployed skill folder so relative links
        # (e.g. references/done.md or ../../references/done.md) never break in isolation.
        if ref_src.exists():
            skill_ref_dir = target_dir / "references"
            if skill_ref_dir.exists():
                shutil.rmtree(skill_ref_dir)
            shutil.copytree(ref_src, skill_ref_dir, ignore=IGNORE_PATTERNS)

        skill_count += 1
        
    print(f"    [+] Deployed {skill_count} flat skills (with bundled references) to {GEMINI_CONFIG_SKILLS}")

def update_skills_json():
    print("[*] 3. Updating Antigravity ~/.gemini/config/skills.json...")
    domains = [
        "ai-product-and-ux",
        "ai-security-safety",
        "data-analysis",
        "database-and-data-engineering",
        "document-skills",
        "llm-engineering",
        "orchestration",
        "rag-and-knowledge",
        "software-engineering",
        "writing-and-research"
    ]
    
    entries = [
        {"path": str(GEMINI_CONFIG_SKILLS).replace("\\", "/")},
        {"path": str(AGENT_FOUNDRY_GLOBAL / "skills").replace("\\", "/")},
        {"path": str(WORKSPACE / "skills").replace("\\", "/")}
    ]
    
    for d in domains:
        entries.append({"path": str(AGENT_FOUNDRY_GLOBAL / "skills" / d).replace("\\", "/")})
        entries.append({"path": str(WORKSPACE / "skills" / d).replace("\\", "/")})
        
    skills_json_path = GEMINI_CONFIG / "skills.json"
    skills_json_path.write_text(json.dumps({"entries": entries}, indent=2), encoding="utf-8")
    print(f"    [+] Updated {skills_json_path} with {len(entries)} discovery paths.")

def update_global_guidance_md():
    print("[*] 4. Updating ~/.gemini/config/AGENTS.md & GEMINI.md...")
    memory_db_path = "~/.gemini/agent_foundry_memory.db"
    wf_engine_path = "~/.gemini/agent-foundry/workflows/workflow_engine.py"
    wf_sample_path = "~/.gemini/agent-foundry/workflows/<name>/workflow.json"

    content = f"""# Agent Foundry Global System Instructions & Capabilities

You have direct access to the **Agent Foundry Ecosystem** installed globally on this machine.
Whenever you are chatting in any project or workspace, you have access to these capabilities:

---

## 1. Ten Autonomous Specialist Personas
You can embody or consult any of the 10 specialist personas on demand. When the user specifies a persona (e.g., `@code-quality-auditor`, `@security-red-teamer`, `@lead-orchestrator`), adopt their exact domain mindset and quality standards:

1. **`lead-orchestrator`**: Master coordinator; breaks ambiguous problems into step-by-step DAG plans, assigns sub-tasks, and verifies exit criteria.
2. **`research-analyst`**: Exhaustive discovery; reads file hierarchies, maps dependency graphs, and discovers hidden bugs without making destructive edits.
3. **`fullstack-engineer`**: Production-grade feature builder; implements clean backend APIs, responsive frontends, and comprehensive test suites.
4. **`code-quality-auditor`**: Senior staff engineer; reviews code against strict anti-patterns, cyclomatic complexity limits, and type safety.
5. **`security-red-teamer`**: Offensive/defensive security specialist; tests for injection, CVEs, secret leaks, path traversals, and boundary violations.
6. **`data-scientist`**: Quantitative rigor; performs exploratory data analysis, feature engineering pipelines, and statistical hypothesis testing.
7. **`browser-navigator`**: E2E web specialist; designs DOM interactions, verifies UI layouts, and captures visual regression evidence.
8. **`sre-devops-guardian`**: Reliability engineer; inspects Dockerfiles, CI/CD pipelines, latency budgets, and health check architectures.
9. **`finops-token-router`**: Inference economist; optimizes context windows, enforces token budgets, leverages prompt caching, and reduces API costs.
10. **`technical-writer-scribe`**: Documentation architect; creates structured markdown, architecture decision records (ADRs), and visual mermaid diagrams.

---

## 2. Forty-Six Globally Available Skills across 10 Domains
All 46 skills are indexed globally under `~/.gemini/config/skills/`. Antigravity's progressive disclosure dynamically injects their runbooks when relevant:
- **Orchestration (7)**: `using-agent-skills`, `multi-agent-orchestrator`, `plan-and-execute`, `human-in-the-loop-governor`, `session-handoff`, `agent-trajectory-evaluator`, `get-shit-done`
- **Software Engineering & Quality (6)**: `code-reviewer`, `bug-hunter`, `backend-architecture`, `frontend-design`, `docker-container-architect`, `git-plumbing-and-automation`
- **Data Analysis & Modeling (4)**: `advanced-data-analyst`, `ml-feature-and-model-lab`, `eda-and-data-cleaning`, `model-explainability-shap`
- **Database & Data Engineering (3)**: `data-pipeline-etl`, `vector-database-architect`, `streaming-and-event-driven`
- **LLM Engineering & Evals (4)**: `llm-council`, `llm-evals-engineer`, `llm-observability`, `prompt-architect`
- **RAG & Knowledge (4)**: `agentic-rag-engineer`, `graph-rag-builder`, `mcp-tool-integrator`, `graphify`
- **AI Security & Safety (3)**: `security-vulnerability-scanner`, `prompt-injection-red-teamer`, `guardrails-enforcer`
- **AI Product & UX (2)**: `agentic-ui-patterns`, `executive-memo-architect`
- **Writing & Research (5)**: `workspace-researcher`, `knowledge-capture`, `brainstorming`, `office-doc-engine`, `unslop`
- **Document Skills (4)**: `docx`, `pdf`, `pptx`, `xlsx`
- **Foundational Specialists**: `skill-creator`, `agent-memory-architect`, `statistical-hypothesis-tester`, `feature-engineering-pipeline`

---

## 3. Persistent 3-Tier Memory Engine
Memories persist globally across all workspaces and sessions in SQLite at:
`{memory_db_path}`

- **Tier 1 (Working Memory)**: Use `memory_add_working_note` and `memory_get_working_scratchpad` for active session milestones.
- **Tier 2 (Episodic Memory)**: Use `memory_log_episode` and `memory_get_recent_episodes` to track completed steps.
- **Tier 3 (Semantic Memory)**: Use `memory_record_fact` and `memory_query_facts` to store and recall reusable architectural patterns, user preferences, and project facts.
*Guideline*: When discovering critical project conventions or decisions, record them with `memory_record_fact` so subsequent sessions recall them.

---

## 4. Five Multi-Agent Workflows
Execute declarative multi-agent workflows using the MCP tool `workflow_execute` or via the CLI:
`python "{wf_engine_path}" --run "{wf_sample_path}"`

- `deep-research`: Multi-stage codebase exploration and technical specification generation.
- `feature-factory`: End-to-end specification, implementation, and code-quality audit.
- `self-healing-code`: Automated bug discovery, security vulnerability scan, and patch generation.
- `model-fairness-audit`: Rigorous statistical bias testing and SHAP explainability audit.
- `data-driven-insights`: End-to-end data ingestion, SQL pattern mining, statistical validation, and executive brief generation.

---

## 5. Agent Foundry FastMCP Tools
The `"agent-foundry"` MCP server is registered globally in `mcp_config.json` and exposes:
- `execute_python`: Safe subprocess execution with AST parsing and timeouts.
- `run_shell`: Safe shell command execution.
- `read_file_safe`, `write_file_safe`, `list_directory_safe`: Workspace-bounded filesystem tools.
- `hybrid_search`, `index_documents`: BM25 + Vector ranking tools.
- `memory_record_fact`, `memory_query_facts`, `memory_log_episode`: Cross-project SQLite memory tools with offline anti-poisoning guardrails.
- `workflow_list`, `workflow_execute`: Declarative multi-agent DAG runner with offline acceptance criteria verification.
- `evaluate_risk`: Assess command blast radius and security risk severity.
"""
    (GEMINI_CONFIG / "AGENTS.md").write_text(content, encoding="utf-8")
    (GEMINI_CONFIG / "GEMINI.md").write_text(content, encoding="utf-8")

    # Also update plugin rules if present
    plugin_rule = GEMINI_CONFIG / "plugins" / "agent-foundry" / "rules" / "agent_foundry.md"
    if plugin_rule.parent.exists():
        plugin_rule.write_text(content, encoding="utf-8")
        print("    [+] Updated agent_foundry.md in ~/.gemini/config/plugins/agent-foundry/rules")

    print("    [+] Updated AGENTS.md and GEMINI.md in ~/.gemini/config")

def update_mcp_config():
    print("[*] 5. Updating Antigravity mcp_config.json...")
    mcp_config_path = GEMINI_CONFIG / "mcp_config.json"
    if mcp_config_path.exists():
        try:
            data = json.loads(mcp_config_path.read_text(encoding="utf-8"))
            servers = data.setdefault("mcpServers", {})
            servers["agent-foundry"] = {
                "command": sys.executable,
                "args": [
                    str(AGENT_FOUNDRY_GLOBAL / "mcp_servers" / "agent_foundry_server.py")
                ],
                "env": {
                    "PYTHONPATH": str(AGENT_FOUNDRY_GLOBAL),
                    "AGENT_FOUNDRY_GLOBAL_DB": str(GEMINI_DIR / "agent_foundry_memory.db")
                },
                "disabled": servers.get("agent-foundry", {}).get("disabled", False)
            }
            mcp_config_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            print(f"    [+] Updated {mcp_config_path} with dynamic agent-foundry configuration.")
        except Exception as e:
            print(f"    [!] Warning: Failed to update {mcp_config_path}: {e}")

    plugin_mcp_config = GEMINI_CONFIG / "plugins" / "agent-foundry" / "mcp_config.json"
    if plugin_mcp_config.exists():
        try:
            plugin_data = json.loads(plugin_mcp_config.read_text(encoding="utf-8-sig"))
            p_servers = plugin_data.setdefault("mcpServers", {})
            p_servers["agent-foundry"] = {
                "command": sys.executable,
                "args": [
                    str(WORKSPACE / "mcp_servers" / "agent_foundry_server.py")
                ],
                "env": {
                    "PYTHONPATH": str(WORKSPACE),
                    "AGENT_FOUNDRY_GLOBAL_DB": str(GEMINI_DIR / "agent_foundry_memory.db")
                }
            }
            plugin_mcp_config.write_text(json.dumps(plugin_data, indent=2), encoding="utf-8")
            print(f"    [+] Updated {plugin_mcp_config} with dynamic agent-foundry configuration.")
        except Exception as e:
            print(f"    [!] Warning: Failed to update {plugin_mcp_config}: {e}")

    # OpenCode MCP configuration (~/.config/opencode/opencode.jsonc)
    opencode_cfg = Path.home() / ".config" / "opencode" / "opencode.jsonc"
    if opencode_cfg.exists():
        try:
            cfg_text = opencode_cfg.read_text(encoding="utf-8")
            clean_lines = [re.sub(r"(?<!https:)(?<!http:)//.*$", "", l) for l in cfg_text.splitlines()]
            cfg_data = json.loads("\n".join(clean_lines))
            mcp_sec = cfg_data.setdefault("mcp", {})
            mcp_sec["agent-foundry"] = {
                "type": "local",
                "command": [
                    sys.executable,
                    str(AGENT_FOUNDRY_GLOBAL / "mcp_servers" / "agent_foundry_server.py")
                ],
                "environment": {
                    "PYTHONPATH": str(AGENT_FOUNDRY_GLOBAL),
                    "AGENT_FOUNDRY_GLOBAL_DB": str(GEMINI_DIR / "agent_foundry_memory.db")
                },
                "enabled": True
            }
            opencode_cfg.write_text(json.dumps(cfg_data, indent=2), encoding="utf-8")
            print(f"    [+] Updated {opencode_cfg} with agent-foundry FastMCP server.")
        except Exception as e:
            print(f"    [!] Warning: Failed to update {opencode_cfg}: {e}")

def sync_opencode_agents():
    print("[*] 5. Syncing enriched agent specs to OpenCode (~/AppData/Roaming/opencode/agents)...")
    OPENCODE_AGENTS.mkdir(parents=True, exist_ok=True)
    
    agent_dirs = [d for d in (WORKSPACE / "agents").iterdir() if d.is_dir() and (d / "AGENT.md").exists()]
    for d in agent_dirs:
        agent_name = d.name
        agent_md = d / "AGENT.md"
        raw_text = agent_md.read_text(encoding="utf-8")
        
        # Extract YAML frontmatter
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw_text, re.DOTALL)
        if match:
            fm_text, body = match.group(1), match.group(2)
            # Parse simple fields from frontmatter
            desc = "Autonomous specialist agent"
            for line in fm_text.splitlines():
                if line.startswith("description:"):
                    desc = line.split(":", 1)[1].strip()
                    break
        else:
            desc = "Autonomous specialist agent"
            body = raw_text
            
        opencode_header = f"""---
description: {desc}
mode: primary
model: anthropic/claude-3-7-sonnet-20250219
temperature: 0.1
permissions:
  edit: allow
  bash: allow
  write: allow
  read: allow
---

"""
        target_file = OPENCODE_AGENTS / f"{agent_name}.md"
        target_file.write_text(opencode_header + body.strip() + "\n", encoding="utf-8")
        print(f"    [+] Updated OpenCode agent: {target_file.name}")

def sync_opencode_commands():
    print("[*] 6. Syncing slash commands to OpenCode (~/AppData/Roaming/opencode/commands)...")
    OPENCODE_COMMANDS.mkdir(parents=True, exist_ok=True)
    
    skill_command_map = {
        "advanced-data-analyst": ("analyst", "Deep tabular data exploration, statistical analysis, SQL patterns, and executive briefs"),
        "agent-memory-architect": ("memory", "Manage 3-tier memory engine (Working, Episodic, Semantic)"),
        "agent-trajectory-evaluator": ("trajectory", "Audit agent tool invocation trajectories and loop efficiency"),
        "agentic-rag-engineer": ("rag", "RAG pipeline architecture, dense vector and BM25 hybrid search"),
        "agentic-ui-patterns": ("agentic-ui", "Streaming chat UX, markdown repair, thought accordions, and diff review drawers"),
        "backend-architecture": ("backend", "Design robust REST/gRPC endpoints, schemas, connection pools, and error envelopes"),
        "brainstorming": ("brainstorm", "Explore trade-offs, architecture options, and design decisions"),
        "bug-hunter": ("debug", "Hypothesis-driven root cause debugging and minimal reproduction tests"),
        "code-reviewer": ("review", "Senior staff code review, severity matrix, and pre-merge quality gates"),
        "data-pipeline-etl": ("etl", "Author Airflow/Dagster DAGs, dbt Kimball models, and data quality suites"),
        "docker-container-architect": ("docker", "Author multi-stage, non-root, minimal layer Dockerfiles"),
        "eda-and-data-cleaning": ("eda", "Tabular dataset profiling, outlier detection, and missing value imputation"),
        "executive-memo-architect": ("memo", "Author Amazon-style 6-page narrative memos, board briefs, and business cases"),
        "feature-engineering-pipeline": ("features", "Leakage-safe feature engineering transformations and sklearn pipelines"),
        "frontend-design": ("frontend", "Modern UI aesthetics, design token systems, and micro-animations"),
        "git-plumbing-and-automation": ("git", "Git worktree sandboxes, automated bisect bug triage, and reflog recovery"),
        "graph-rag-builder": ("graphrag", "Construct knowledge graphs and multi-hop relational entity retrieval"),
        "guardrails-enforcer": ("guardrails", "Runtime AI guardrails, PII redaction, and prompt boundary filtering"),
        "human-in-the-loop-governor": ("hitl", "Human-in-the-loop approval gates for destructive operations"),
        "unslop-alias": ("humanize", "De-slop prose and remove AI writing patterns using unslop"),
        "knowledge-capture": ("capture", "Extract structured decisions and action items from transcripts and notes"),
        "llm-council": ("council", "5-member AI advisor peer review and consensus verdict"),
        "llm-evals-engineer": ("evals", "Automated LLM-as-a-judge rubrics and quantitative eval suites"),
        "llm-observability": ("observe", "Distributed telemetry tracing, latency profiling, and token budgets"),
        "mcp-tool-integrator": ("mcp", "Build and integrate FastMCP servers with Pydantic tool schemas"),
        "ml-feature-and-model-lab": ("model-lab", "Unified ML pipeline, statistical hypothesis testing, and SHAP audits"),
        "model-explainability-shap": ("shap", "Compute Shapley values, beeswarm summary plots, and demographic parity"),
        "multi-agent-orchestrator": ("orchestrate", "Design multi-agent topologies (DAG, Router, Consensus, Hierarchical)"),
        "office-doc-engine": ("docgen", "Programmatically create or convert Word, Excel, and PDF documents"),
        "plan-and-execute": ("plan", "Decompose ambiguous goals into DAG plans with rollback checkpoints"),
        "prompt-architect": ("prompt", "Author deterministic structured prompts with XML boundary tags"),
        "prompt-injection-red-teamer": ("redteam", "Adversarial red-teaming against jailbreaks and indirect injection"),
        "security-vulnerability-scanner": ("secscan", "Scan codebases for OWASP Top 10 vulnerabilities and committed secrets"),
        "session-handoff": ("handoff", "Maintain HANDOFF.md ledger across session resets and agent transfers"),
        "skill-creator": ("skill", "Author, evaluate, and package reusable AI agent skills"),
        "statistical-hypothesis-tester": ("stats", "Design A/B tests, normality tests, and multiple hypothesis corrections"),
        "streaming-and-event-driven": ("streaming", "Design Kafka/Redis Streams topics, partition keys, and DLQ retries"),
        "vector-database-architect": ("vectordb", "Tune HNSW/IVFFlat indexes, SQ8/PQ vector quantization, and sizing"),
        "workspace-researcher": ("research", "Multi-source web and codebase intelligence gathering"),
        "get-shit-done": ("gsd", "Structured 3-tier work breakdown into milestones and vertical slices"),
        "unslop": ("unslop", "Remove AI writing patterns, de-slop prose, audit AI tells, and restore human voice"),
        "docx": ("docx", "Document creation, editing, and tracked changes for .docx files"),
        "pdf": ("pdf", "Comprehensive PDF extraction, form filling, and generation"),
        "pptx": ("pptx", "Presentation creation, editing, and analysis for .pptx files"),
        "xlsx": ("xlsx", "Spreadsheet creation, formulas, data analysis, and recalculation for .xlsx files"),
        "graphify": ("graphify", "Build or query codebase knowledge graph, dependencies, and architecture"),
        "using-agent-skills": ("using-skills", "Central lifecycle decision tree, 6 operating rules, and skill router")
    }
    
    # Clean up stale commands
    active_cmds = {f"{cmd}.md" for _, (cmd, _) in skill_command_map.items()}
    for existing in OPENCODE_COMMANDS.glob("*.md"):
        if existing.name not in active_cmds:
            try:
                existing.unlink()
                print(f"    [-] Purged obsolete OpenCode command: {existing.name}")
            except Exception:
                pass

    count = 0
    for skill_name, (cmd_name, desc) in skill_command_map.items():
        cmd_file = OPENCODE_COMMANDS / f"{cmd_name}.md"
        target_skill = "unslop" if skill_name == "unslop-alias" else skill_name
        content = f"""---
description: {desc}
---
Use the {target_skill} skill to: $ARGUMENTS
"""
        cmd_file.write_text(content, encoding="utf-8")
        count += 1
        
    print(f"    [+] Created/updated {count} OpenCode slash command definitions in {OPENCODE_COMMANDS}")

def main():
    parser = argparse.ArgumentParser(description="Agent Foundry Global Synchronization")
    parser.add_argument("--skip-tests", action="store_true", help="Skip pre-sync test verification")
    parser.add_argument("--test-only", action="store_true", help="Run pre-sync test suites only without syncing")
    args = parser.parse_args()

    print("=======================================================")
    print("  AGENT FOUNDRY GLOBAL SYNCHRONIZATION")
    print("=======================================================")

    if not args.skip_tests:
        run_pre_sync_validations()

    if args.test_only:
        print("[+] Test-only mode: all pre-sync suites verified. Exiting without syncing files.")
        return

    sync_agent_foundry_global()
    sync_shared_references()
    sync_antigravity_config_skills()
    update_skills_json()
    update_global_guidance_md()
    update_mcp_config()
    sync_opencode_agents()
    sync_opencode_commands()
    print("=======================================================")
    print("  [+] ALL GLOBAL SYNCHRONIZATIONS COMPLETED SUCCESSFULLY!")
    print("=======================================================")

if __name__ == "__main__":
    main()
