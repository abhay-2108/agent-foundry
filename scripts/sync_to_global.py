#!/usr/bin/env python3
"""
sync_to_global.py — Synchronizes all skills, agents, workflows, scripts, configs, and commands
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
OPENCODE_CONFIG = Path(os.environ.get("OPENCODE_CONFIG", Path.home() / ".config" / "opencode"))

if os.name == "nt":
    default_opencode_roaming = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "opencode"
else:
    default_opencode_roaming = Path.home() / ".config" / "opencode"
OPENCODE_ROAMING = Path(os.environ.get("OPENCODE_ROAMING", default_opencode_roaming))
OPENCODE_AGENTS = OPENCODE_CONFIG / "agents"
OPENCODE_COMMANDS = OPENCODE_CONFIG / "commands"
OPENCODE_SKILLS = OPENCODE_CONFIG / "skills"

IGNORE_PATTERNS = shutil.ignore_patterns(
    ".git", ".memory", ".pytest_cache", "__pycache__", "*.pyc",
    "*.db", "*.sqlite*", "scratch", "tmp", ".venv", "env", "node_modules"
)


def _parse_yaml_frontmatter(raw_text: str) -> tuple:
    """Parse YAML frontmatter cleanly using PyYAML with fallback."""
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw_text, re.DOTALL)
    if not match:
        return {}, raw_text
    fm_text, body = match.group(1), match.group(2)
    try:
        import yaml
        data = yaml.safe_load(fm_text)
        if isinstance(data, dict):
            return data, body
    except Exception:
        pass
    data = {}
    for line in fm_text.splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            data[k.strip()] = v.strip().strip('"').strip("'")
    return data, body


def _unlink_if_junction_or_symlink(path: Path) -> None:
    """Remove a symlink or Windows junction without deleting target contents."""
    try:
        st = os.lstat(path)
    except OSError:
        return
    is_reparse = bool(getattr(st, "st_file_attributes", 0) & 0x0400)
    if path.is_symlink() or is_reparse:
        if os.name == "nt" and path.is_dir():
            subprocess.run(["cmd", "/c", "rmdir", str(path)], capture_output=True)
        if os.path.lexists(path):
            path.unlink(missing_ok=True)


def _ensure_real_directory(path: Path) -> None:
    """Guarantee path is a native directory (converting any junction/symlink safely)."""
    _unlink_if_junction_or_symlink(path)
    path.mkdir(parents=True, exist_ok=True)


def _ensure_junction_or_copy(link_path: Path, target_path: Path) -> None:
    """Point link_path to target_path via Windows Junction / symlink (falls back to copy)."""
    if link_path == target_path:
        return
    _unlink_if_junction_or_symlink(link_path)
    if os.path.lexists(link_path):
        if link_path.is_dir():
            shutil.rmtree(link_path)
        else:
            link_path.unlink()
    link_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if os.name == "nt":
            proc = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link_path), str(target_path)],
                capture_output=True, text=True,
            )
            if proc.returncode == 0:
                return
        else:
            link_path.symlink_to(target_path, target_is_directory=True)
            return
    except Exception:
        pass
    shutil.copytree(target_path, link_path, ignore=IGNORE_PATTERNS)


def run_pre_sync_validations():
    """
    Executes automated test suites across all core modules before deploying to global dirs.
    Guarantees that broken code or regressed tools are never synced to the ecosystem.
    """
    print("[*] 0. Running pre-sync verification suites...")
    tests = [
        ("Native OpenSpec Engine", [sys.executable, str(WORKSPACE / "skills" / "orchestration" / "openspec" / "scripts" / "openspec_engine.py"), "--test"]),
        ("Dynamic Prompt Auto-Router", [sys.executable, str(WORKSPACE / "scripts" / "auto_router.py"), "--test"]),
        ("Agent Foundry FastMCP Server", [sys.executable, str(WORKSPACE / "mcp_servers" / "agent_foundry_server.py"), "--test"]),
        ("3-Tier Memory Engine & Poisoning Guardrails", [sys.executable, str(WORKSPACE / "memory" / "memory_engine.py"), "--test"]),
        ("Skills & Agents Spec Validator", [sys.executable, str(WORKSPACE / "scripts" / "validate_skills.py")]),
        ("Routing Accuracy Benchmark (35 Cases)", [sys.executable, str(WORKSPACE / "evals" / "eval_router.py")]),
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

    top_dirs = ["agents", "benchmarks", "mcp_servers", "memory", "references", "scripts", "skills", "workflows"]
    for d in top_dirs:
        src = WORKSPACE / d
        dst = AGENT_FOUNDRY_GLOBAL / d
        if src.exists():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst, ignore=IGNORE_PATTERNS)
            print(f"    [+] Mirrored {d}/ -> {dst}")

    for f in ["README.md", ".gitignore"]:
        src = WORKSPACE / f
        dst = AGENT_FOUNDRY_GLOBAL / f
        if src.exists():
            shutil.copy2(src, dst)
            print(f"    [+] Copied {f} -> {dst}")


def sync_shared_references():
    print("[*] 2. Syncing canonical references/ to global directories...")
    ref_src = WORKSPACE / "references"
    if not ref_src.exists():
        return

    targets = [
        GEMINI_CONFIG / "references",
        AGENT_FOUNDRY_GLOBAL / "references",
        OPENCODE_ROAMING / "references",
        OPENCODE_DIR / "references",
        OPENCODE_CONFIG / "references",
    ]
    for dst in targets:
        dst.mkdir(parents=True, exist_ok=True)
        for f in ref_src.glob("*.md"):
            shutil.copy2(f, dst / f.name)
        print(f"    [+] Mirrored references/ -> {dst}")


def _deploy_flat_skills(dest_root: Path) -> int:
    """Copy all skills into a flat <skill-name>/ directory layout with bundled references."""
    dest_root.mkdir(parents=True, exist_ok=True)
    ref_src = WORKSPACE / "references"
    active_skills = {p.parent.name for p in (WORKSPACE / "skills").rglob("SKILL.md")}

    for existing in dest_root.iterdir():
        if existing.is_dir() and existing.name not in active_skills:
            shutil.rmtree(existing)
            print(f"    [-] Purged obsolete skill from {dest_root}: {existing.name}")

    skill_count = 0
    for skill_file in (WORKSPACE / "skills").rglob("SKILL.md"):
        skill_dir = skill_file.parent
        skill_name = skill_dir.name
        target_dir = dest_root / skill_name
        if target_dir.exists():
            shutil.rmtree(target_dir)
        shutil.copytree(skill_dir, target_dir, ignore=IGNORE_PATTERNS)

        # Bundle root canonical references without overwriting skill-owned references
        if ref_src.exists():
            skill_ref_dir = target_dir / "references"
            skill_ref_dir.mkdir(parents=True, exist_ok=True)
            for ref_file in ref_src.glob("*.md"):
                if not (skill_ref_dir / ref_file.name).exists():
                    shutil.copy2(ref_file, skill_ref_dir / ref_file.name)
        skill_count += 1
    return skill_count


def sync_antigravity_config_skills():
    print("[*] 3. Syncing flat skills to Antigravity, Plugin & OpenCode global dirs...")
    ag_count = _deploy_flat_skills(GEMINI_CONFIG_SKILLS)
    print(f"    [+] Deployed {ag_count} flat skills to {GEMINI_CONFIG_SKILLS}")

    # Keep agent-foundry plugin in sync (skills, agents, workflows)
    plugin_root = GEMINI_CONFIG / "plugins" / "agent-foundry"
    if plugin_root.exists():
        _deploy_flat_skills(plugin_root / "skills")
        for sub in ("agents", "workflows"):
            src = WORKSPACE / sub
            dst = plugin_root / sub
            if src.exists():
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.copytree(src, dst, ignore=IGNORE_PATTERNS)
        print(f"    [+] Synced plugin bundle -> {plugin_root}")

    # Deploy flat 1-level skills directly into ~/.config/opencode/skills/ for native file watching
    _ensure_real_directory(OPENCODE_SKILLS)
    oc_count = _deploy_flat_skills(OPENCODE_SKILLS)
    if OPENCODE_ROAMING != OPENCODE_CONFIG:
        _ensure_junction_or_copy(OPENCODE_ROAMING / "skills", OPENCODE_SKILLS)
    _ensure_junction_or_copy(OPENCODE_DIR / "skills", OPENCODE_SKILLS)
    print(f"    [+] Deployed {oc_count} flat skills directly to {OPENCODE_SKILLS}")


def update_skills_json():
    print("[*] 4. Updating Antigravity ~/.gemini/config/skills.json...")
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
        "writing-and-research",
    ]

    entries = [
        {"path": str(GEMINI_CONFIG_SKILLS).replace("\\", "/")},
        {"path": str(AGENT_FOUNDRY_GLOBAL / "skills").replace("\\", "/")},
        {"path": str(WORKSPACE / "skills").replace("\\", "/")},
    ]

    for d in domains:
        entries.append({"path": str(AGENT_FOUNDRY_GLOBAL / "skills" / d).replace("\\", "/")})
        entries.append({"path": str(WORKSPACE / "skills" / d).replace("\\", "/")})

    skills_json_path = GEMINI_CONFIG / "skills.json"
    skills_json_path.write_text(json.dumps({"entries": entries}, indent=2), encoding="utf-8")
    print(f"    [+] Updated {skills_json_path} with {len(entries)} discovery paths.")


def _build_global_guidance_md() -> str:
    memory_db_path = "~/.gemini/agent_foundry_memory.db"
    wf_engine_path = "~/.gemini/agent-foundry/workflows/workflow_engine.py"
    wf_sample_path = "~/.gemini/agent-foundry/workflows/<name>/workflow.json"

    return f"""# Agent Foundry Global System Instructions & Capabilities

You have direct access to the **Agent Foundry Ecosystem** installed globally on this machine.
Whenever you are chatting in any project or workspace, follow the **Proactive Auto-Dispatch Protocol** below so the user never has to manually call `@agent`, `/skill`, or MCP tools by name.

---

## 0. Mandatory Proactive Auto-Dispatch Protocol
For every non-trivial request, automatically classify intent across **Skills**, **Agent Personas**, **Workflows**, and **MCP Servers** before acting:
1. **Dynamic Auto-Router**: When `agent-foundry` MCP is available, call `route_prompt(user_prompt, workspace_path)` (or follow the domain mappings below) to obtain the exact Skills, Specialist Personas, and MCP tools for the task.
2. **Automatic Skill Loading**: Immediately read the matching `SKILL.md` (progressive disclosure) when intent matches:
   - Spec-driven feature/architecture lifecycle or workspace has `openspec/` $\\to$ `openspec`
   - Ambiguous design / trade-off $\\to$ `brainstorming` or `llm-council`
   - Multi-step implementation $\\to$ `plan-and-execute` or `get-shit-done`
   - Codebase query & `graphify-out/graph.json` exists $\\to$ `graphify` (`graphify query` before raw file reads)
   - Office formats $\\to$ `pptx` (slides), `docx` (Word), `pdf` (PDF/forms), `xlsx` (Excel)
   - Prose cleanup / AI tells $\\to$ `unslop`
   - Security / diff review / debugging $\\to$ `security-vulnerability-scanner`, `code-reviewer`, `bug-hunter`
3. **Automatic Persona & Subagent Delegation**: Automatically adopt the matching specialist persona (or dispatch subagents in parallel for multi-domain tasks like security audit + code review or deep research) without waiting for `@persona` tags.
4. **Automatic MCP Server Invocation**: Proactively call relevant configured MCP tools:
   - **`agent-foundry`**: `route_prompt`, `memory_query_facts` (check prior project facts), `memory_record_fact` (save decisions), `evaluate_risk` (before destructive shell commands), `openspec_*` (Spec-Driven Development), `hybrid_search`, `workflow_execute`.
   - **`firebase-mcp-server`**: Firebase projects, Firestore, security rules, deploy.
   - **`StitchMCP`**: UI screen generation, wireframes, design systems.
   - **`github-mcp-server`**: GitHub PRs, issues, repo operations.
   - **`rea`**: Reverse engineering Electron, native binaries, APK, firmware.

---

## 1. Ten Autonomous Specialist Personas
1. **`lead-orchestrator`**: Master coordinator; breaks ambiguous problems into specs/DAGs (`openspec`, `plan-and-execute`), arbitrates decisions (`llm-council`), and verifies exit criteria.
2. **`research-analyst`**: Exhaustive discovery (`graphify`, `workspace-researcher`, `agentic-rag-engineer`); maps architecture without destructive edits.
3. **`fullstack-engineer`**: Production feature builder (`backend-architecture`, `frontend-design`, `mcp-tool-integrator`, `openspec` apply).
4. **`code-quality-auditor`**: Senior staff reviewer (`code-reviewer`, `bug-hunter`, `llm-evals-engineer`); enforces verification evidence and pre-merge quality gates.
5. **`security-red-teamer`**: Security specialist (`security-vulnerability-scanner`, `prompt-injection-red-teamer`, `guardrails-enforcer`).
6. **`data-scientist`**: Quantitative rigor (`eda-and-data-cleaning`, `feature-engineering-pipeline`, `statistical-hypothesis-tester`, `model-explainability-shap`).
7. **`browser-navigator`**: E2E web specialist; inspects DOM, interacts with live apps, captures visual evidence.
8. **`sre-devops-guardian`**: Reliability engineer (`docker-container-architect`, `git-plumbing-and-automation`).
9. **`finops-token-router`**: Inference economist (`llm-observability`, `llm-evals-engineer`).
10. **`technical-writer-scribe`**: Documentation & media architect (`docx`, `pdf`, `pptx`, `xlsx`, `unslop`, `knowledge-capture`, `executive-memo-architect`).

---

## 2. Forty-Seven Globally Available Skills across 10 Domains
All skills are indexed globally under `~/.gemini/config/skills/` and `~/.config/opencode/skills/`:
- **Orchestration (8)**: `openspec`, `using-agent-skills`, `multi-agent-orchestrator`, `plan-and-execute`, `human-in-the-loop-governor`, `session-handoff`, `agent-trajectory-evaluator`, `get-shit-done`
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

## 3. Persistent 3-Tier Memory & Multi-Agent Workflows
- **3-Tier Memory (`{memory_db_path}`)**: `memory_add_working_note`, `memory_log_episode`, `memory_record_fact` / `memory_query_facts`.
- **6 Workflows (`python "{wf_engine_path}" --run "{wf_sample_path}"`)**:
  `openspec-lifecycle`, `deep-research`, `feature-factory`, `self-healing-code`, `model-fairness-audit`, `data-driven-insights`.
"""


def update_global_guidance_md():
    print("[*] 5. Updating Antigravity & OpenCode global AGENTS.md / GEMINI.md...")
    content = _build_global_guidance_md()

    (GEMINI_CONFIG / "AGENTS.md").write_text(content, encoding="utf-8")
    (GEMINI_CONFIG / "GEMINI.md").write_text(content, encoding="utf-8")

    # Keep OpenCode global instructions in sync
    OPENCODE_CONFIG.mkdir(parents=True, exist_ok=True)
    (OPENCODE_CONFIG / "AGENTS.md").write_text(content, encoding="utf-8")

    # Remove duplicate full copy from plugin rules (AGENTS.md/GEMINI.md already load globally)
    plugin_rule = GEMINI_CONFIG / "plugins" / "agent-foundry" / "rules" / "agent_foundry.md"
    if plugin_rule.parent.exists():
        plugin_rule.write_text(
            "# Agent Foundry Plugin Active\nSee global `~/.gemini/config/AGENTS.md` for the Proactive Auto-Dispatch Protocol and capability catalog.\n",
            encoding="utf-8",
        )
        print("    [+] Updated compact plugin pointer in ~/.gemini/config/plugins/agent-foundry/rules")

    print("    [+] Updated AGENTS.md & GEMINI.md for Antigravity and OpenCode.")


def update_mcp_config():
    print("[*] 6. Updating Antigravity & OpenCode MCP configurations...")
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
                    "AGENT_FOUNDRY_GLOBAL_DB": str(GEMINI_DIR / "agent_foundry_memory.db"),
                },
                "disabled": False,
            }
            mcp_config_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            print(f"    [+] Enabled canonical agent-foundry MCP in {mcp_config_path}")
        except Exception as e:
            print(f"    [!] Warning: Failed to update {mcp_config_path}: {e}")

    # Clear duplicate server in plugin mcp_config.json so Antigravity does not collide
    plugin_mcp_config = GEMINI_CONFIG / "plugins" / "agent-foundry" / "mcp_config.json"
    if plugin_mcp_config.exists():
        try:
            plugin_mcp_config.write_text(json.dumps({"mcpServers": {}}, indent=2), encoding="utf-8")
            print(f"    [+] Cleared duplicate server entry in {plugin_mcp_config}")
        except Exception as e:
            print(f"    [!] Warning: Failed to update {plugin_mcp_config}: {e}")

    # OpenCode v2 MCP & Instructions configuration (~/.config/opencode/opencode.jsonc)
    opencode_cfg = OPENCODE_CONFIG / "opencode.jsonc"
    OPENCODE_CONFIG.mkdir(parents=True, exist_ok=True)
    try:
        cfg_data = {}
        if opencode_cfg.exists():
            cfg_text = opencode_cfg.read_text(encoding="utf-8")
            clean_lines = [re.sub(r"(?<!https:)(?<!http:)//.*$", "", l) for l in cfg_text.splitlines()]
            cfg_data = json.loads("\n".join(clean_lines))

        cfg_data["$schema"] = "https://opencode.ai/config.json"
        global_agents_md = str(OPENCODE_CONFIG / "AGENTS.md").replace("\\", "/")
        instructions = cfg_data.get("instructions", [])
        if not isinstance(instructions, list):
            instructions = []
        if global_agents_md not in instructions:
            instructions.append(global_agents_md)
        cfg_data["instructions"] = instructions

        old_mcp = cfg_data.get("mcp", {})
        if not isinstance(old_mcp, dict):
            old_mcp = {}

        # Migrate any flat v1 server entries into v2 mcp.servers
        timeout_cfg = old_mcp.get("timeout", {"startup": 120000, "catalog": 60000})
        servers = old_mcp.get("servers", {})
        if not isinstance(servers, dict):
            servers = {}
        for k, v in old_mcp.items():
            if k not in ("timeout", "servers") and isinstance(v, dict):
                v_copy = dict(v)
                if "enabled" in v_copy:
                    v_copy["disabled"] = not bool(v_copy.pop("enabled"))
                servers[k] = v_copy

        servers["agent-foundry"] = {
            "type": "local",
            "command": [
                sys.executable,
                str(AGENT_FOUNDRY_GLOBAL / "mcp_servers" / "agent_foundry_server.py"),
            ],
            "environment": {
                "PYTHONPATH": str(AGENT_FOUNDRY_GLOBAL),
                "AGENT_FOUNDRY_GLOBAL_DB": str(GEMINI_DIR / "agent_foundry_memory.db"),
            },
            "disabled": False,
        }

        cfg_data["mcp"] = {
            "timeout": timeout_cfg,
            "servers": servers,
        }
        opencode_cfg.write_text(json.dumps(cfg_data, indent=2), encoding="utf-8")
        print(f"    [+] Updated OpenCode v2 config & mcp.servers in {opencode_cfg}")
    except Exception as e:
        print(f"    [!] Warning: Failed to update {opencode_cfg}: {e}")


def sync_opencode_agents():
    print("[*] 7. Syncing OpenCode v2 agent specs (primary/subagent auto-dispatch)...")
    _ensure_real_directory(OPENCODE_AGENTS)
    if OPENCODE_ROAMING != OPENCODE_CONFIG:
        _ensure_junction_or_copy(OPENCODE_ROAMING / "agents", OPENCODE_AGENTS)
    _ensure_junction_or_copy(OPENCODE_DIR / "agents", OPENCODE_AGENTS)

    # Clear legacy .md files
    active_names = set()
    agent_dirs = [d for d in (WORKSPACE / "agents").iterdir() if d.is_dir() and (d / "AGENT.md").exists()]
    for d in agent_dirs:
        agent_name = d.name
        active_names.add(f"{agent_name}.md")
        raw_text = (d / "AGENT.md").read_text(encoding="utf-8")
        fm, body = _parse_yaml_frontmatter(raw_text)
        desc = str(fm.get("description", "Autonomous specialist agent")).replace("\n", " ").strip()
        meta = fm.get("metadata", {}) if isinstance(fm.get("metadata"), dict) else {}
        bound = meta.get("bound_skills", []) if isinstance(meta.get("bound_skills"), list) else []
        # Escape quotes safely in single-line YAML string
        desc_safe = json.dumps(desc)

        # mode: all lets primary agents invoke specialists automatically as subagents AND lets user Tab-select
        skill_hints = "\n".join(f"- `~/.config/opencode/skills/{s}/SKILL.md`" for s in bound)
        auto_note = (
            f"\n\n## OpenCode Skill & MCP Auto-Activation\n"
            f"Automatically read and execute bound skills when triggered:\n{skill_hints}\n"
            f"Proactively call `agent-foundry` MCP (`route_prompt`, `memory_query_facts`, `evaluate_risk`, `openspec_*`) when applicable.\n"
        ) if skill_hints else ""

        opencode_header = (
            f"---\n"
            f"description: {desc_safe}\n"
            f"mode: all\n"
            f"permissions:\n"
            f"  - action: \"*\"\n"
            f"    resource: \"*\"\n"
            f"    effect: allow\n"
            f"---\n\n"
        )
        target_file = OPENCODE_AGENTS / f"{agent_name}.md"
        target_file.write_text(opencode_header + body.strip() + auto_note, encoding="utf-8")
        print(f"    [+] Updated OpenCode v2 agent: {target_file.name}")

    for existing in OPENCODE_AGENTS.glob("*.md"):
        if existing.name not in active_names:
            existing.unlink()


def sync_opencode_commands():
    print("[*] 8. Syncing slash commands to OpenCode...")
    _ensure_real_directory(OPENCODE_COMMANDS)
    if OPENCODE_ROAMING != OPENCODE_CONFIG:
        _ensure_junction_or_copy(OPENCODE_ROAMING / "commands", OPENCODE_COMMANDS)
    _ensure_junction_or_copy(OPENCODE_DIR / "commands", OPENCODE_COMMANDS)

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
        "openspec": ("openspec", "Spec-Driven Development orchestrator (explore, propose, apply, verify, archive)"),
        "openspec-explore": ("openspec-explore", "Explore architecture and requirements before creating an OpenSpec change"),
        "openspec-propose": ("openspec-propose", "Create an OpenSpec proposal, delta specs, design, and task checklist"),
        "openspec-apply": ("openspec-apply", "Implement approved OpenSpec tasks sequentially with verification"),
        "openspec-verify": ("openspec-verify", "Verify implementation matches OpenSpec specs, design, and quality gates"),
        "openspec-archive": ("openspec-archive", "Sync OpenSpec delta specs into main specs and archive the change"),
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
        "using-agent-skills": ("using-skills", "Central lifecycle decision tree, 6 operating rules, and skill router"),
    }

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
        if skill_name == "unslop-alias":
            target_skill = "unslop"
            phase_hint = ""
        elif skill_name.startswith("openspec-"):
            target_skill = "openspec"
            phase = skill_name.split("-", 1)[1]
            phase_hint = f" (run the `{phase}` phase)"
        else:
            target_skill = skill_name
            phase_hint = ""

        content = f"""---
description: {desc}
---
Use the {target_skill} skill{phase_hint} to: $ARGUMENTS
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
