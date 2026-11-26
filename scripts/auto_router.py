#!/usr/bin/env python3
"""
auto_router.py — Dynamic Capability & Prompt Auto-Router for Agent Foundry.
Automatically indexes all Skills, Agent Personas, Workflows, and configured MCP Servers,
then routes any natural-language user prompt (plus workspace context) to the exact
required skills, specialist agents, MCP tools, and workflows without explicit tagging.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

WORKSPACE = Path(__file__).resolve().parent.parent

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for", "of",
    "with", "by", "from", "as", "is", "are", "was", "were", "be", "been", "this",
    "that", "these", "those", "it", "its", "my", "your", "our", "we", "you", "i",
    "can", "could", "should", "would", "will", "do", "does", "did", "when", "use",
    "using", "skill", "agent", "help", "please", "want", "need", "make", "create",
    "into", "any", "all", "about", "also", "then", "than", "not", "no", "just",
}

# Domain intent enrichments to bridge natural language synonyms -> canonical skill IDs
SKILL_INTENT_BOOSTERS: Dict[str, List[str]] = {
    "openspec": ["openspec", "spec-driven", "spec this", "proposal.md", "delta spec", "archive change", "propose change", "acceptance scenario", "when then"],
    "brainstorming": ["brainstorm", "idea", "trade-off", "tradeoff", "alternatives", "explore options", "not sure how"],
    "get-shit-done": ["gsd", "vertical slice", "milestone", "3-week", "task contract", "vibe coding ceiling"],
    "plan-and-execute": ["rollback", "checkpoint", "multi-step", "refactoring plan", "implementation plan", "roadmap"],
    "llm-council": ["council", "war room", "pressure-test", "stress-test", "debate this", "multiple perspectives", "torn between", "which option"],
    "human-in-the-loop-governor": ["approval gate", "destructive", "production deploy", "drop database", "human approval"],
    "session-handoff": ["handoff", "context reset", "session summary", "resume later"],
    "agent-trajectory-evaluator": ["trajectory", "tool loop", "agent audit", "thrashing"],
    "multi-agent-orchestrator": ["multi-agent", "topology", "swarm", "dag coordination", "supervisor"],
    "using-agent-skills": ["which skill", "lifecycle router", "operating rules"],
    "executive-memo-architect": ["memo", "6-page", "narrative", "vp of engineering", "board deck", "investor brief"],
    "knowledge-capture": ["action items", "adr", "meeting transcript", "design meet", "decision record"],
    "backend-architecture": ["rest api", "graphql", "grpc", "endpoint", "connection pool", "idempotency", "microservice", "backend"],
    "frontend-design": ["glassmorphic", "dashboard ui", "dark mode", "hsl", "tailwind", "responsive ui", "css", "landing page"],
    "agentic-ui-patterns": ["streaming", "markdown repair", "accordion", "reasoning", "chat ui", "diff drawer"],
    "bug-hunter": ["reproduction", "repro", "intermittent", "timeout", "stack trace", "crash", "debug", "bug", "keyerror"],
    "code-reviewer": ["code review", "git diff", "readability", "staff review", "pr review", "pull request"],
    "docker-container-architect": ["dockerfile", "alpine", "rootless", "multi-stage", "docker-compose", "container"],
    "git-plumbing-and-automation": ["git bisect", "worktree", "rebase", "reflog", "cherry-pick"],
    "security-vulnerability-scanner": ["owasp", "command injection", "vulnerab", "sql injection", "secret leak", "xss", "ssrf"],
    "prompt-injection-red-teamer": ["red-team", "injection", "jailbreak", "scraped html", "adversarial prompt"],
    "guardrails-enforcer": ["guardrail", "pii", "redaction", "toxic", "nemo", "llama guard"],
    "eda-and-data-cleaning": ["csv", "missing values", "outlier", "profile dataset", "eda", "data quality"],
    "feature-engineering-pipeline": ["leakage", "datetime encoding", "empirical", "target encoding", "sklearn pipeline"],
    "statistical-hypothesis-tester": ["a/b test", "mann-whitney", "normality", "p-value", "anova", "chi-square", "cohen"],
    "model-explainability-shap": ["shap", "treeexplainer", "waterfall", "gradient boosted", "fairness", "beeswarm"],
    "advanced-data-analyst": ["cohort", "funnel", "polars", "duckdb", "analytical sql", "window function"],
    "ml-feature-and-model-lab": ["model lab", "ab test and shap", "feature and model"],
    "data-pipeline-etl": ["dbt", "kimball", "mart", "staging", "airflow", "dagster", "etl"],
    "vector-database-architect": ["hnsw", "nearest neighbor", "1536", "qdrant", "vector", "pgvector", "pinecone"],
    "streaming-and-event-driven": ["kafka", "partition", "idempotent consumer", "event-driven", "dead-letter", "dlq", "outbox"],
    "mcp-tool-integrator": ["fastmcp", "pydantic", "sandboxing", "mcp server", "model context protocol"],
    "prompt-architect": ["few-shot", "xml", "json schema", "prompt template", "system prompt"],
    "llm-observability": ["opentelemetry", "tracing", "ttft", "token usage", "langfuse", "phoenix"],
    "llm-evals-engineer": ["promptfoo", "deepeval", "ragas", "llm-as-a-judge", "faithfulness", "eval suite"],
    "agentic-rag-engineer": ["self-rag", "crag", "hybrid search", "bm25", "rerank", "chunking", "rag pipeline"],
    "graph-rag-builder": ["neo4j", "knowledge graph rag", "entity extraction", "multi-hop graph"],
    "agent-memory-architect": ["episodic memory", "working memory", "semantic memory", "mem0", "zep", "cognee"],
    "graphify": ["graphify", "codebase architecture", "file relationships", "god nodes", "query_graph"],
    "unslop": ["unslop", "de-slop", "humanize", "human prose", "robotic", "ai-sounding", "turnitin", "watermark", "chatgpt", "ai tells", "natural"],
    "workspace-researcher": ["competitive intelligence", "market research", "source verification", "web research"],
    "office-doc-engine": ["office doc", "programmatic office", "batch convert doc"],
    "skill-creator": ["create a skill", "author skill", "skill.md", "package skill"],
    "pptx": ["pptx", "powerpoint", "slides", "presentation", "slide deck", "pitch deck", "keynote"],
    "docx": ["docx", "word document", "tracked changes", "redlining", ".docx"],
    "pdf": ["pdf", "fill form", "extract pdf", "merge pdf", "split pdf", ".pdf"],
    "xlsx": ["xlsx", "spreadsheet", "excel", "recalculate formulas", ".xlsx", ".xlsm"],
}

MCP_SERVER_INTENTS: Dict[str, Dict[str, Any]] = {
    "agent-foundry": {
        "keywords": [
            "memory", "remember", "recall", "workflow", "hybrid search", "risk",
            "openspec", "spec", "execute python", "sandbox", "route", "turnitout",
            "evaluate", "destructive", "rm -rf", "drop table",
        ],
        "tools": [
            "route_prompt", "memory_query_facts", "memory_record_fact", "memory_log_episode",
            "evaluate_risk", "hybrid_search", "workflow_execute",
            "openspec_status", "openspec_new_change", "openspec_instructions", "openspec_validate", "openspec_archive",
        ],
        "description": "Unified Agent Foundry MCP (routing, 3-tier memory, workflows, risk guard, OpenSpec, Python sandbox)",
    },
    "firebase-mcp-server": {
        "keywords": ["firebase", "firestore", "firebase auth", "hosting", "security rules", "cloud functions", "fcm"],
        "tools": ["firebase_get_project", "firebase_read_resources", "firebase_deploy", "firebase_get_security_rules"],
        "description": "Firebase project management, Firestore, security rules, and deployment",
    },
    "StitchMCP": {
        "keywords": ["stitch", "mockup", "wireframe", "ui screen", "design system", "generate screen", "visual prototype"],
        "tools": ["create_project", "generate_screen_from_text", "edit_screens", "create_design_system"],
        "description": "Google Stitch UI screen generation and design systems",
    },
    "github-mcp-server": {
        "keywords": ["github", "pull request", "github issue", "repository", "pr comment", "branch protection", "commit history"],
        "tools": ["create_pull_request", "list_issues", "get_file_contents"],
        "description": "GitHub repository, issues, and pull request operations",
    },
    "vertex-ai-search": {
        "keywords": ["vertex ai", "discovery engine", "enterprise search", "datastore"],
        "tools": ["search"],
        "description": "Vertex AI enterprise discovery search",
    },
    "rea": {
        "keywords": ["reverse engineer", "decompile", "asar", "electron", "binary", "firmware", "apk", "ghidra"],
        "tools": ["rea_*"],
        "description": "Reverse Engineering Anything (REA) analysis MCP server",
    },
}


def _phrase_match(phrase: str, text: str) -> bool:
    """Match phrase on token boundaries (allows leading dots like `.pptx`)."""
    esc = re.escape(phrase.lower())
    return bool(re.search(rf"(?<![a-z0-9]){esc}(?![a-z0-9])", text))


def _tokenize(text: str) -> List[str]:
    tokens = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", text.lower())
    out: List[str] = []
    for t in tokens:
        if t not in STOPWORDS and len(t) > 1:
            out.append(t)
            if "-" in t:
                out.extend(p for p in t.split("-") if p not in STOPWORDS and len(p) > 2)
    return out


def _parse_frontmatter(text: str) -> Tuple[Dict[str, Any], str]:
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.DOTALL)
    if not match:
        return {}, text
    fm_text, body = match.group(1), match.group(2)
    try:
        import yaml  # type: ignore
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


class CapabilityIndex:
    """Indexes all Skills, Agent Personas, Workflows, and configured MCP Servers."""

    def __init__(self, workspace_root: Optional[Path] = None):
        self.root = (workspace_root or WORKSPACE).resolve()
        self.skills: Dict[str, Dict[str, Any]] = {}
        self.agents: Dict[str, Dict[str, Any]] = {}
        self.workflows: Dict[str, Dict[str, Any]] = {}
        self.mcp_servers: Dict[str, Dict[str, Any]] = {}
        self._idf: Dict[str, float] = {}
        self.refresh()

    def refresh(self) -> None:
        self.skills = self._index_skills()
        self.agents = self._index_agents()
        self.workflows = self._index_workflows()
        self.mcp_servers = self._index_mcp_servers()
        self._build_idf()

    def _index_skills(self) -> Dict[str, Dict[str, Any]]:
        skills_dir = self.root / "skills"
        out: Dict[str, Dict[str, Any]] = {}
        if not skills_dir.is_dir():
            return out

        for skill_md in sorted(skills_dir.rglob("SKILL.md")):
            sdir = skill_md.parent
            text = skill_md.read_text(encoding="utf-8", errors="replace")
            fm, body = _parse_frontmatter(text)
            name = str(fm.get("name", sdir.name))
            desc = str(fm.get("description", ""))
            category = sdir.parent.name if sdir.parent != skills_dir else "general"

            # Extract quoted trigger phrases & "When to Use" bullets
            when_sec = ""
            m_when = re.search(r"##\s+When to Use\s*\n(.*?)(?:\n##|\Z)", body, re.DOTALL | re.IGNORECASE)
            if m_when:
                when_sec = m_when.group(1)
            quoted_triggers = [q.lower() for q in re.findall(r'"([^"]{3,50})"|\'([^\']{3,50})\'', desc + "\n" + when_sec) for q in q if q]

            boosters = SKILL_INTENT_BOOSTERS.get(name, [])
            corpus_text = f"{name} {category} {desc} {when_sec} {' '.join(boosters)}"
            tokens = Counter(_tokenize(corpus_text))

            out[name] = {
                "name": name,
                "category": category,
                "description": desc,
                "path": str(skill_md.relative_to(self.root)).replace("\\", "/"),
                "triggers": list(dict.fromkeys([*boosters, *quoted_triggers])),
                "tokens": tokens,
            }
        return out

    def _index_agents(self) -> Dict[str, Dict[str, Any]]:
        agents_dir = self.root / "agents"
        out: Dict[str, Dict[str, Any]] = {}
        if not agents_dir.is_dir():
            return out

        for entry in sorted(agents_dir.iterdir()):
            if not entry.is_dir() or entry.name in ("runtime", "__pycache__"):
                continue
            agent_md = entry / "AGENT.md"
            if not agent_md.is_file():
                continue
            text = agent_md.read_text(encoding="utf-8", errors="replace")
            fm, body = _parse_frontmatter(text)
            meta = fm.get("metadata", {}) if isinstance(fm.get("metadata"), dict) else {}
            name = str(fm.get("name", entry.name))
            desc = str(fm.get("description", ""))
            role = str(meta.get("role", "Specialist Agent"))
            bound_skills = meta.get("bound_skills", []) if isinstance(meta.get("bound_skills"), list) else []
            out[name] = {
                "name": name,
                "role": role,
                "description": desc,
                "model_tier": str(meta.get("model_tier", "balanced")),
                "governance_level": str(meta.get("governance_level", "autonomous")),
                "bound_skills": bound_skills,
                "path": str(agent_md.relative_to(self.root)).replace("\\", "/"),
                "tokens": Counter(_tokenize(f"{name} {role} {desc} {' '.join(bound_skills)}")),
            }
        return out

    def _index_workflows(self) -> Dict[str, Dict[str, Any]]:
        wf_dir = self.root / "workflows"
        out: Dict[str, Dict[str, Any]] = {}
        if not wf_dir.is_dir():
            return out

        for wf_json in sorted(wf_dir.rglob("workflow.json")):
            try:
                data = json.loads(wf_json.read_text(encoding="utf-8"))
                wid = wf_json.parent.name
                tags = data.get("metadata", {}).get("tags", [])
                out[wid] = {
                    "id": data.get("id", wid),
                    "dir_name": wid,
                    "name": data.get("name", wid),
                    "description": data.get("description", ""),
                    "tags": tags,
                    "agents": [s.get("agent") for s in data.get("steps", []) if s.get("agent")],
                    "path": str(wf_json.relative_to(self.root)).replace("\\", "/"),
                    "tokens": Counter(_tokenize(f"{wid} {data.get('name', '')} {data.get('description', '')} {' '.join(tags)}")),
                }
            except Exception:
                continue
        return out

    def _index_mcp_servers(self) -> Dict[str, Dict[str, Any]]:
        """Combine known MCP server capabilities with actually configured servers."""
        configured: Set[str] = {"agent-foundry"}
        candidate_configs = [
            Path.home() / ".gemini" / "config" / "mcp_config.json",
            Path.home() / ".config" / "opencode" / "opencode.jsonc",
        ]
        for cfg in candidate_configs:
            if not cfg.is_file():
                continue
            try:
                raw = cfg.read_text(encoding="utf-8")
                clean = "\n".join(re.sub(r"(?<!https:)(?<!http:)//.*$", "", ln) for ln in raw.splitlines())
                data = json.loads(clean)
                if "mcpServers" in data and isinstance(data["mcpServers"], dict):
                    for sname, sdef in data["mcpServers"].items():
                        if not sdef.get("disabled", False):
                            configured.add(sname)
                if "mcp" in data and isinstance(data["mcp"], dict):
                    srv_map = data["mcp"].get("servers", data["mcp"])
                    if isinstance(srv_map, dict):
                        for sname, sdef in srv_map.items():
                            if isinstance(sdef, dict) and sname != "timeout" and not sdef.get("disabled", False):
                                configured.add(sname)
            except Exception:
                continue

        out: Dict[str, Dict[str, Any]] = {}
        for sname in sorted(configured):
            spec = MCP_SERVER_INTENTS.get(sname, {
                "keywords": [sname.replace("-", " ")],
                "tools": [],
                "description": f"Configured MCP server '{sname}'",
            })
            out[sname] = {
                "name": sname,
                "configured": True,
                "keywords": spec["keywords"],
                "tools": spec["tools"],
                "description": spec["description"],
            }
        return out

    def _build_idf(self) -> None:
        docs = [s["tokens"] for s in self.skills.values()] + [a["tokens"] for a in self.agents.values()]
        n = max(len(docs), 1)
        df: Counter[str] = Counter()
        for doc in docs:
            for tok in doc.keys():
                df[tok] += 1
        self._idf = {tok: math.log((n + 1) / (cnt + 1)) + 1.0 for tok, cnt in df.items()}

    def _tfidf_sim(self, q_tokens: Counter[str], d_tokens: Counter[str]) -> float:
        if not q_tokens or not d_tokens:
            return 0.0
        dot = sum(q_tokens[t] * d_tokens[t] * (self._idf.get(t, 1.0) ** 2) for t in q_tokens if t in d_tokens)
        if dot == 0.0:
            return 0.0
        q_norm = math.sqrt(sum((v * self._idf.get(t, 1.0)) ** 2 for t, v in q_tokens.items()))
        d_norm = math.sqrt(sum((v * self._idf.get(t, 1.0)) ** 2 for t, v in d_tokens.items()))
        return dot / (q_norm * d_norm) if q_norm and d_norm else 0.0

    def route_prompt(self, prompt: str, workspace_path: str = "", top_skills: int = 4) -> Dict[str, Any]:
        """Compute a complete Skills + Agents + MCP Servers + Workflow routing plan for any prompt."""
        p_lower = prompt.lower()
        q_tokens = Counter(_tokenize(prompt))
        ws = Path(workspace_path).resolve() if workspace_path else self.root

        has_openspec = (ws / "openspec").is_dir()
        has_graphify = (ws / "graphify-out" / "graph.json").is_file()

        # 1. Score Skills
        skill_scores: List[Tuple[float, str, List[str]]] = []
        for sname, sdata in self.skills.items():
            score = 0.0
            reasons: List[str] = []

            # Exact skill name mention
            if _phrase_match(sname, p_lower):
                score += 6.0
                reasons.append(f"name:{sname}")

            # Trigger phrase matching
            for trig in sdata["triggers"]:
                if _phrase_match(trig, p_lower):
                    weight = 3.0 if " " in trig else 1.8
                    score += weight
                    reasons.append(f"trigger:{trig}")

            # TF-IDF similarity (avoid meta-router catching unrelated prompts on generic words)
            sim = self._tfidf_sim(q_tokens, sdata["tokens"])
            if sim > 0.12 and sname != "using-agent-skills":
                score += sim * 4.5
                reasons.append(f"tfidf:{sim:.2f}")

            # Workspace context boosts
            if sname == "openspec" and has_openspec and any(_phrase_match(w, p_lower) for w in ["feature", "change", "spec", "implement", "build", "task", "archive", "verify"]):
                score += 2.0
                reasons.append("workspace:openspec/")
            if sname == "graphify" and has_graphify and any(_phrase_match(w, p_lower) for w in ["how does", "architecture", "where is", "codebase", "flow", "explain", "relationships"]):
                score += 2.5
                reasons.append("workspace:graphify-out/")

            if score >= 0.75:
                skill_scores.append((round(score, 3), sname, reasons[:5]))

        skill_scores.sort(key=lambda x: x[0], reverse=True)
        selected_skills = [
            {
                "name": sname,
                "score": sc,
                "category": self.skills[sname]["category"],
                "path": self.skills[sname]["path"],
                "reasons": rsn,
            }
            for sc, sname, rsn in skill_scores[:top_skills]
        ]
        selected_skill_names = {s["name"] for s in selected_skills}

        # 2. Score Agents (direct match + bound skill affinity)
        agent_scores: List[Tuple[float, str, List[str]]] = []
        for aname, adata in self.agents.items():
            score = self._tfidf_sim(q_tokens, adata["tokens"]) * 3.0
            reasons: List[str] = []
            if aname in p_lower:
                score += 5.0
                reasons.append(f"explicit:{aname}")

            for bs in adata["bound_skills"]:
                if bs in selected_skill_names:
                    # Rank affinity higher for top matched skills
                    rank_idx = next((i for i, s in enumerate(selected_skills) if s["name"] == bs), 3)
                    score += max(2.2 - 0.4 * rank_idx, 0.8)
                    reasons.append(f"bound:{bs}")

            # Extra capability affinities for skills added dynamically (e.g., openspec, document-skills)
            if aname == "technical-writer-scribe" and any(s in selected_skill_names for s in ("docx", "pdf", "pptx", "xlsx", "unslop")):
                score += 2.2
                reasons.append("domain:documents/writing")
            if aname == "lead-orchestrator" and any(s in selected_skill_names for s in ("openspec", "plan-and-execute", "get-shit-done", "llm-council")):
                score += 2.4
                reasons.append("domain:spec-orchestration")
            if aname == "research-analyst" and "graphify" in selected_skill_names:
                score += 2.0
                reasons.append("domain:codebase-discovery")

            if score > 0.5:
                agent_scores.append((round(score, 3), aname, reasons[:5]))

        agent_scores.sort(key=lambda x: x[0], reverse=True)
        selected_agents = [
            {
                "name": aname,
                "score": sc,
                "role": self.agents[aname]["role"],
                "governance_level": self.agents[aname]["governance_level"],
                "path": self.agents[aname]["path"],
                "reasons": rsn,
            }
            for sc, aname, rsn in agent_scores[:3]
        ]

        # 3. Score MCP Servers & Tools
        selected_mcps: List[Dict[str, Any]] = []
        for mname, mdata in self.mcp_servers.items():
            hits = [kw for kw in mdata["keywords"] if _phrase_match(kw, p_lower)]
            score = len(hits) * 2.0
            if mname == "agent-foundry":
                # Recommend agent-foundry automatically for memory, risk checks, openspec, workflows, or multi-step work
                if any(s in selected_skill_names for s in ("openspec", "human-in-the-loop-governor", "agent-memory-architect", "agentic-rag-engineer")):
                    score += 2.5
                    hits.append("foundry-ecosystem")
                if any(_phrase_match(w, p_lower) for w in ["delete", "drop", "migrate", "deploy", "remember", "recall", "decision", "workflow"]):
                    score += 1.5
            if score > 0:
                selected_mcps.append({
                    "server": mname,
                    "score": round(score, 2),
                    "matched_signals": hits[:5],
                    "suggested_tools": mdata["tools"][:5],
                    "description": mdata["description"],
                })
        selected_mcps.sort(key=lambda x: x["score"], reverse=True)

        # 4. Score Workflows
        wf_scores: List[Tuple[float, str]] = []
        for wid, wdata in self.workflows.items():
            wscore = self._tfidf_sim(q_tokens, wdata["tokens"]) * 4.0
            if wid == "openspec-lifecycle" and ("openspec" in selected_skill_names or has_openspec):
                wscore += 2.0
            if wscore > 0.7:
                wf_scores.append((round(wscore, 3), wid))
        wf_scores.sort(key=lambda x: x[0], reverse=True)
        recommended_wf = self.workflows[wf_scores[0][1]] if wf_scores else None

        # 5. Pre-flight Auto-Directives
        directives: List[str] = []
        if has_graphify and any(_phrase_match(w, p_lower) for w in ["codebase", "architecture", "how", "where", "why", "bug", "refactor", "add", "implement", "openspec"]):
            directives.append("Run `graphify query` before raw file reads/greps.")
        if selected_skills:
            directives.append(f"Load primary skill `{selected_skills[0]['name']}` ({selected_skills[0]['path']}) before executing.")
        if selected_agents:
            directives.append(f"Adopt or delegate to `{selected_agents[0]['name']}` (`{selected_agents[0]['role']}`).")
        for mcp_rec in selected_mcps[:2]:
            tools_hint = ", ".join(mcp_rec["suggested_tools"][:4])
            directives.append(f"Invoke `{mcp_rec['server']}` MCP server tools ({tools_hint}) proactively.")

        return {
            "prompt": prompt,
            "workspaceSignals": {
                "hasOpenSpec": has_openspec,
                "hasGraphify": has_graphify,
            },
            "recommendedSkills": selected_skills,
            "recommendedAgents": selected_agents,
            "recommendedMcpServers": selected_mcps,
            "recommendedWorkflow": {
                "id": recommended_wf["id"],
                "name": recommended_wf["name"],
                "path": recommended_wf["path"],
            } if recommended_wf else None,
            "autoDirectives": directives,
        }


# Singleton cache for fast in-process routing
_INDEX_CACHE: Optional[CapabilityIndex] = None


def get_index(workspace_root: Optional[Path] = None) -> CapabilityIndex:
    global _INDEX_CACHE
    if _INDEX_CACHE is None or (workspace_root and Path(workspace_root).resolve() != _INDEX_CACHE.root):
        _INDEX_CACHE = CapabilityIndex(workspace_root=workspace_root)
    return _INDEX_CACHE


def route_skill(prompt: str, workspace_root: Optional[Path] = None) -> str:
    """Convenience helper returning the top matched skill name."""
    res = get_index(workspace_root).route_prompt(prompt)
    skills = res["recommendedSkills"]
    return skills[0]["name"] if skills else ""


def run_self_test() -> int:
    print("[*] Running Dynamic Auto-Router Self-Test...")
    idx = CapabilityIndex()
    assert len(idx.skills) >= 46, f"Expected >= 46 skills, got {len(idx.skills)}"
    assert len(idx.agents) == 10, f"Expected 10 agents, got {len(idx.agents)}"
    assert len(idx.workflows) >= 5, f"Expected >= 5 workflows, got {len(idx.workflows)}"

    cases = [
        ("Propose an OpenSpec change to add OAuth login and verify tasks before archiving", "openspec", "lead-orchestrator", "agent-foundry"),
        ("De-slop this robotic draft that sounds like ChatGPT", "unslop", "technical-writer-scribe", None),
        ("Create a quarterly executive PowerPoint slide deck from these numbers", "pptx", "technical-writer-scribe", None),
        ("Deploy Firestore security rules to my Firebase project", None, None, "firebase-mcp-server"),
        ("Generate a Stitch UI screen mockup for the billing dashboard", None, None, "StitchMCP"),
        ("Scan this repo for OWASP SQL injection and leaked secrets", "security-vulnerability-scanner", "security-red-teamer", None),
    ]
    for prompt, exp_skill, exp_agent, exp_mcp in cases:
        res = idx.route_prompt(prompt)
        skills = [s["name"] for s in res["recommendedSkills"]]
        agents = [a["name"] for a in res["recommendedAgents"]]
        mcps = [m["server"] for m in res["recommendedMcpServers"]]
        if exp_skill:
            assert exp_skill in skills, f"Prompt '{prompt}' expected skill {exp_skill}, got {skills}"
        if exp_agent:
            assert exp_agent in agents, f"Prompt '{prompt}' expected agent {exp_agent}, got {agents}"
        if exp_mcp:
            assert exp_mcp in mcps, f"Prompt '{prompt}' expected MCP {exp_mcp}, got {mcps}"
        print(f"  [PASS] '{prompt[:48]}...' -> skills={skills[:2]}, agents={agents[:2]}, mcps={mcps[:2]}")

    print("[+] AUTO-ROUTER SELF-TEST PASSED!")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Agent Foundry Dynamic Prompt Auto-Router")
    parser.add_argument("prompt", nargs="?", help="User prompt to route")
    parser.add_argument("--workspace", default="", help="Optional workspace path")
    parser.add_argument("--test", action="store_true", help="Run built-in self-test suite")
    parser.add_argument("--list", action="store_true", help="List indexed capability counts")
    args = parser.parse_args()

    if args.test:
        return run_self_test()

    idx = CapabilityIndex(Path(args.workspace) if args.workspace else None)
    if args.list:
        print(json.dumps({
            "skills_count": len(idx.skills),
            "agents_count": len(idx.agents),
            "workflows_count": len(idx.workflows),
            "mcp_servers_count": len(idx.mcp_servers),
            "skills": sorted(idx.skills.keys()),
            "agents": sorted(idx.agents.keys()),
            "mcp_servers": sorted(idx.mcp_servers.keys()),
        }, indent=2))
        return 0

    if not args.prompt:
        parser.print_help()
        return 1

    print(json.dumps(idx.route_prompt(args.prompt, workspace_path=args.workspace), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
