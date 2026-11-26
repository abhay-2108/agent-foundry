#!/usr/bin/env python3
"""
openspec_engine.py — Native Python Spec-Driven Development Engine for Agent Foundry.
Implements the OpenSpec lifecycle (init, list, new, status, instructions, validate,
sync-specs, archive, doctor) with zero third-party runtime dependencies.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SKILL_DIR = Path(__file__).resolve().parent.parent
SCHEMAS_DIR = SKILL_DIR / "schemas"
MAX_CONTEXT_BYTES = 51200
KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
TASK_CHECKBOX_RE = re.compile(r"^(\s*[-*]\s*)\[([ xX~-])\]\s*(.*)$")
DELTA_HEADER_RE = re.compile(r"^##\s+(ADDED|MODIFIED|REMOVED|RENAMED)\s+Requirements\s*$", re.IGNORECASE)
REQ_HEADER_RE = re.compile(r"^###\s+Requirement:\s*(.+?)\s*$")
SCENARIO_HEADER_RE = re.compile(r"^####\s+Scenario:\s*(.+?)\s*$")


# ----------------------------------------------------------------------
# YAML & Path Helpers
# ----------------------------------------------------------------------

def _parse_simple_yaml(text: str) -> Dict[str, Any]:
    """Parse YAML using PyYAML if available, else a safe minimal subset parser."""
    try:
        import yaml  # type: ignore
        loaded = yaml.safe_load(text)
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        pass

    result: Dict[str, Any] = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if ":" in stripped and not raw.startswith(" "):
            key, rest = stripped.split(":", 1)
            key = key.strip()
            rest = rest.strip()
            if rest in ("|", ">", "|-", ">-"):
                buf: List[str] = []
                i += 1
                while i < len(lines) and (lines[i].startswith("  ") or not lines[i].strip()):
                    buf.append(lines[i][2:] if lines[i].startswith("  ") else "")
                    i += 1
                result[key] = "\n".join(buf).strip()
                continue
            elif rest in ("true", "True"):
                result[key] = True
            elif rest in ("false", "False"):
                result[key] = False
            elif rest.isdigit():
                result[key] = int(rest)
            elif not rest:
                # Parse nested mapping or list
                nested_list: List[str] = []
                nested_dict: Dict[str, Any] = {}
                i += 1
                while i < len(lines) and (lines[i].startswith("  ") or not lines[i].strip()):
                    sub = lines[i].strip()
                    if not sub or sub.startswith("#"):
                        i += 1
                        continue
                    if sub.startswith("- "):
                        nested_list.append(sub[2:].strip().strip('"').strip("'"))
                    elif ":" in sub:
                        sk, sv = sub.split(":", 1)
                        nested_dict[sk.strip()] = sv.strip().strip('"').strip("'")
                    i += 1
                result[key] = nested_list if nested_list else nested_dict
                continue
            else:
                result[key] = rest.strip('"').strip("'")
        i += 1
    return result


def _is_within_root(target: Path, root: Path) -> bool:
    """Verify resolved target resides strictly inside resolved root (traversal & symlink guard)."""
    try:
        res_target = target.resolve()
        res_root = root.resolve()
        return res_target == res_root or res_target.is_relative_to(res_root)
    except Exception:
        return False


def _find_openspec_root(start_path: Optional[Path] = None) -> Optional[Path]:
    """Walk upward from start_path to locate the nearest directory containing `openspec/`."""
    curr = (start_path or Path.cwd()).resolve()
    if curr.is_file():
        curr = curr.parent
    for candidate in [curr, *curr.parents]:
        os_dir = candidate / "openspec"
        if os_dir.is_dir():
            return candidate
    return None


def _normalize_req_name(raw_name: str) -> str:
    """Normalize requirement header text per OpenSpec rules (preserve `C#`, drop trailing ` #`)."""
    name = raw_name.strip()
    match = re.match(r"^(.*?)[ \t]+#+$", name)
    if match:
        name = match.group(1).strip()
    return name


def _load_schema(schema_name: str = "spec-driven") -> Dict[str, Any]:
    """Load artifact workflow schema definition and fallback cleanly to spec-driven."""
    schema_dir = SCHEMAS_DIR / schema_name
    schema_file = schema_dir / "schema.yaml"
    if not schema_file.exists():
        raise FileNotFoundError(f"OpenSpec schema '{schema_name}' not found at {schema_file}")

    text = schema_file.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore
        data = yaml.safe_load(text)
        if isinstance(data, dict) and "artifacts" in data:
            return data
    except Exception:
        pass

    # Fallback schema definition matching schemas/spec-driven/schema.yaml
    return {
        "name": "spec-driven",
        "version": 1,
        "description": "Default OpenSpec workflow - proposal -> specs -> design -> tasks",
        "artifacts": [
            {
                "id": "proposal",
                "generates": "proposal.md",
                "description": "Initial proposal document outlining the change",
                "template": "proposal.md",
                "requires": [],
                "instruction": "Establish WHY this change is needed, What Changes, Capabilities (New/Modified), and Impact.",
            },
            {
                "id": "specs",
                "generates": "specs/**/*.md",
                "description": "Detailed behavioral delta specifications for the change",
                "template": "spec.md",
                "requires": ["proposal"],
                "instruction": "Write one delta spec per capability in specs/<capability-path>/spec.md using ADDED/MODIFIED/REMOVED/RENAMED Requirements with #### Scenario: blocks.",
            },
            {
                "id": "design",
                "generates": "design.md",
                "description": "Technical design document with architecture and decisions",
                "template": "design.md",
                "requires": ["proposal"],
                "instruction": "Create only if cross-cutting changes, new dependencies, data model shifts, or security/perf trade-offs exist.",
            },
            {
                "id": "tasks",
                "generates": "tasks.md",
                "description": "Implementation checklist with trackable tasks",
                "template": "tasks.md",
                "requires": ["specs", "design"],
                "instruction": "Break implementation into small vertical slices (- [ ] X.Y description + verification command).",
            },
        ],
        "apply": {
            "requires": ["tasks"],
            "tracks": "tasks.md",
            "instruction": "Read context files, work through pending tasks sequentially, verify each slice, and mark [x] immediately.",
        },
    }


def _read_config(root: Path) -> Tuple[Dict[str, Any], Optional[str]]:
    """Read openspec/config.yaml (fallback config.yml) and enforce 51.2 KB context cap."""
    os_dir = root / "openspec"
    cfg_path = os_dir / "config.yaml"
    if not cfg_path.exists():
        alt = os_dir / "config.yml"
        if alt.exists():
            cfg_path = alt
        else:
            return {}, None

    try:
        raw = cfg_path.read_text(encoding="utf-8")
        data = _parse_simple_yaml(raw)
        ctx = data.get("context")
        if isinstance(ctx, str) and len(ctx.encode("utf-8")) > MAX_CONTEXT_BYTES:
            data.pop("context", None)
            return data, f"Context in {cfg_path.name} exceeded {MAX_CONTEXT_BYTES} bytes and was ignored."
        return data, None
    except Exception as exc:
        return {}, f"Failed to parse {cfg_path.name}: {exc}"


def _parse_tasks(change_dir: Path, tracks_glob: str = "tasks.md") -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Parse markdown checkboxes from tracked task file(s)."""
    tasks: List[Dict[str, Any]] = []
    files = sorted(change_dir.glob(tracks_glob)) if "*" in tracks_glob else [change_dir / tracks_glob]
    for fpath in files:
        if not fpath.is_file() or not _is_within_root(fpath, change_dir):
            continue
        for idx, line in enumerate(fpath.read_text(encoding="utf-8").splitlines(), start=1):
            m = TASK_CHECKBOX_RE.match(line)
            if m:
                marker = m.group(2)
                done = marker in ("x", "X")
                tasks.append({
                    "id": str(len(tasks) + 1),
                    "description": m.group(3).strip(),
                    "done": done,
                    "marker": marker,
                    "sourcePath": str(fpath),
                    "line": idx,
                })
    complete = sum(1 for t in tasks if t["done"])
    total = len(tasks)
    return tasks, {"total": total, "complete": complete, "remaining": total - complete}


# ----------------------------------------------------------------------
# Core Operations
# ----------------------------------------------------------------------

def cmd_init(workspace: Optional[Path] = None, schema: str = "spec-driven") -> Dict[str, Any]:
    """Initialize openspec/ workspace scaffolding cleanly."""
    root = (workspace or Path.cwd()).resolve()
    os_dir = root / "openspec"
    specs_dir = os_dir / "specs"
    changes_dir = os_dir / "changes"
    archive_dir = changes_dir / "archive"

    specs_dir.mkdir(parents=True, exist_ok=True)
    archive_dir.mkdir(parents=True, exist_ok=True)

    cfg_path = os_dir / "config.yaml"
    created_cfg = False
    if not cfg_path.exists() and not (os_dir / "config.yml").exists():
        cfg_path.write_text(
            f"schema: {schema}\n\n"
            "context: |\n"
            "  Spec-driven development workspace managed by Agent Foundry.\n"
            "  Follow existing project conventions and verify every slice with tests.\n",
            encoding="utf-8",
        )
        created_cfg = True

    return {
        "status": "SUCCESS",
        "root": str(root),
        "openspecDir": str(os_dir),
        "schema": schema,
        "createdConfig": created_cfg,
    }


def cmd_list(workspace: Optional[Path] = None, specs_only: bool = False) -> Dict[str, Any]:
    """List active OpenSpec changes or main specs."""
    root = _find_openspec_root(workspace)
    if root is None:
        return {"root": None, "changes": [], "specs": [], "error": "No openspec/ root found."}

    os_dir = root / "openspec"
    if specs_only:
        specs_dir = os_dir / "specs"
        specs_out: List[Dict[str, Any]] = []
        if specs_dir.is_dir():
            for spec_file in sorted(specs_dir.rglob("spec.md")):
                cap_path = spec_file.parent.relative_to(specs_dir).as_posix()
                text = spec_file.read_text(encoding="utf-8")
                req_count = sum(1 for ln in text.splitlines() if REQ_HEADER_RE.match(ln))
                specs_out.append({
                    "id": cap_path,
                    "path": str(spec_file),
                    "requirementCount": req_count,
                })
        return {"root": {"path": str(root)}, "specs": specs_out}

    changes_dir = os_dir / "changes"
    changes_out: List[Dict[str, Any]] = []
    if changes_dir.is_dir():
        for entry in sorted(changes_dir.iterdir()):
            if not entry.is_dir() or entry.name == "archive":
                continue
            tasks, progress = _parse_tasks(entry)
            meta = _parse_simple_yaml((entry / ".openspec.yaml").read_text(encoding="utf-8")) if (entry / ".openspec.yaml").exists() else {}
            mtime = datetime.datetime.fromtimestamp(entry.stat().st_mtime, tz=datetime.timezone.utc).isoformat()
            status_label = "no-tasks" if progress["total"] == 0 else ("complete" if progress["remaining"] == 0 else "in-progress")
            changes_out.append({
                "name": entry.name,
                "path": str(entry),
                "schema": meta.get("schema", "spec-driven"),
                "status": status_label,
                "totalTasks": progress["total"],
                "completedTasks": progress["complete"],
                "lastModified": mtime,
            })
    changes_out.sort(key=lambda c: c["lastModified"], reverse=True)
    return {"root": {"path": str(root)}, "changes": changes_out}


def cmd_new_change(
    name: str,
    workspace: Optional[Path] = None,
    schema: str = "spec-driven",
    skip_specs: bool = False,
    retire_capabilities: bool = False,
) -> Dict[str, Any]:
    """Scaffold a new kebab-case OpenSpec change directory."""
    if not KEBAB_RE.match(name):
        return {"status": "ERROR", "error": f"Invalid change name '{name}'. Must be kebab-case (e.g. 'add-user-auth')."}

    root = _find_openspec_root(workspace)
    if root is None:
        return {"status": "ERROR", "root": None, "error": "No openspec/ root found. Run `openspec init` first."}

    changes_dir = root / "openspec" / "changes"
    change_dir = changes_dir / name
    if not _is_within_root(change_dir, changes_dir):
        return {"status": "ERROR", "error": "Resolved change path escapes openspec/changes boundary."}
    if change_dir.exists():
        return {"status": "ERROR", "error": f"Change '{name}' already exists at {change_dir}."}

    _load_schema(schema)  # Validate schema exists
    change_dir.mkdir(parents=True, exist_ok=False)
    today = datetime.date.today().isoformat()
    meta_lines = [
        f"schema: {schema}",
        f"created: {today}",
    ]
    if skip_specs:
        meta_lines.append("skip_specs: true")
    if retire_capabilities:
        meta_lines.append("retire_capabilities: true")
    (change_dir / ".openspec.yaml").write_text("\n".join(meta_lines) + "\n", encoding="utf-8")

    return {
        "status": "SUCCESS",
        "change": name,
        "schema": schema,
        "changeRoot": str(change_dir),
        "skipSpecs": skip_specs,
    }


def cmd_status(change_name: str, workspace: Optional[Path] = None) -> Dict[str, Any]:
    """Compute DAG artifact statuses, resolved paths, and task progress for a change."""
    root = _find_openspec_root(workspace)
    if root is None:
        return {"status": "ERROR", "root": None, "error": "No openspec/ root found."}

    os_dir = root / "openspec"
    changes_dir = os_dir / "changes"
    change_dir = changes_dir / change_name
    if not change_dir.is_dir() or not _is_within_root(change_dir, changes_dir):
        return {"status": "ERROR", "error": f"Active change '{change_name}' not found."}

    meta = _parse_simple_yaml((change_dir / ".openspec.yaml").read_text(encoding="utf-8")) if (change_dir / ".openspec.yaml").exists() else {}
    schema_name = str(meta.get("schema", "spec-driven"))
    skip_specs = bool(meta.get("skip_specs", False))
    schema = _load_schema(schema_name)

    artifact_paths: Dict[str, Dict[str, Any]] = {}
    existing_status: Dict[str, str] = {}

    for art in schema.get("artifacts", []):
        aid = art["id"]
        gen_pattern = art["generates"]
        is_glob = "*" in gen_pattern
        if aid == "specs" and skip_specs:
            existing_paths: List[str] = []
            existing_status[aid] = "skipped"
        else:
            if is_glob:
                matched = [p for p in sorted(change_dir.glob(gen_pattern)) if p.is_file() and _is_within_root(p, change_dir)]
            else:
                single = change_dir / gen_pattern
                matched = [single] if single.is_file() and _is_within_root(single, change_dir) else []
            existing_paths = [str(p) for p in matched]
            existing_status[aid] = "done" if existing_paths else "pending"

        artifact_paths[aid] = {
            "outputPath": gen_pattern,
            "resolvedOutputPath": str(change_dir / gen_pattern),
            "existingOutputPaths": existing_paths,
        }

    # Resolve ready vs blocked
    artifacts_out: List[Dict[str, Any]] = []
    for art in schema.get("artifacts", []):
        aid = art["id"]
        reqs = art.get("requires", [])
        cur = existing_status[aid]
        if cur in ("done", "skipped"):
            final_state = cur
        else:
            missing_deps = [r for r in reqs if existing_status.get(r) not in ("done", "skipped")]
            final_state = "ready" if not missing_deps else "blocked"
        artifacts_out.append({
            "id": aid,
            "generates": art["generates"],
            "description": art.get("description", ""),
            "requires": reqs,
            "status": final_state,
        })

    apply_cfg = schema.get("apply", {})
    apply_requires = apply_cfg.get("requires", ["tasks"])
    tracks_glob = apply_cfg.get("tracks", "tasks.md")
    tasks, progress = _parse_tasks(change_dir, tracks_glob)

    # Transitive closure of required artifacts from applyRequires
    req_closure = set(apply_requires)
    art_map = {a["id"]: a for a in artifacts_out}
    stack = list(apply_requires)
    while stack:
        cur_id = stack.pop()
        for dep in art_map.get(cur_id, {}).get("requires", []):
            if dep not in req_closure:
                req_closure.add(dep)
                stack.append(dep)

    is_planning_complete = all(
        art_map[aid]["status"] in ("done", "skipped")
        for aid in req_closure
        if aid in art_map and aid != "design"  # design is conditional
    )

    return {
        "status": "SUCCESS",
        "changeName": change_name,
        "schemaName": schema_name,
        "skipSpecs": skip_specs,
        "planningHome": {
            "root": str(root),
            "openspecDir": str(os_dir),
            "changesDir": str(changes_dir),
            "specsDir": str(os_dir / "specs"),
        },
        "changeRoot": str(change_dir),
        "applyRequires": apply_requires,
        "isPlanningComplete": is_planning_complete,
        "isComplete": is_planning_complete,
        "artifacts": artifacts_out,
        "artifactPaths": artifact_paths,
        "tasks": tasks,
        "progress": progress,
        "actionContext": {
            "canApply": all(art_map.get(aid, {}).get("status") in ("done", "skipped") for aid in apply_requires),
            "allTasksDone": progress["total"] > 0 and progress["remaining"] == 0,
        },
    }


def cmd_instructions(target: str, change_name: str, workspace: Optional[Path] = None) -> Dict[str, Any]:
    """Return enriched instructions, templates, context, and dependency paths for an artifact or phase."""
    status = cmd_status(change_name, workspace)
    if status.get("status") == "ERROR":
        return status

    root = Path(status["planningHome"]["root"])
    change_dir = Path(status["changeRoot"])
    schema = _load_schema(status["schemaName"])
    cfg, cfg_warn = _read_config(root)

    context_str = cfg.get("context", "") if isinstance(cfg.get("context"), str) else ""
    rules_map = cfg.get("rules", {}) if isinstance(cfg.get("rules"), dict) else {}

    if target == "apply":
        apply_cfg = schema.get("apply", {})
        context_files = {
            aid: info["existingOutputPaths"]
            for aid, info in status["artifactPaths"].items()
            if info["existingOutputPaths"]
        }
        missing = [
            aid for aid in status["applyRequires"]
            if not status["artifactPaths"].get(aid, {}).get("existingOutputPaths")
        ]
        tasks = status["tasks"]
        prog = status["progress"]
        if missing:
            state = "blocked"
            instr = f"Missing required apply artifacts: {', '.join(missing)}. Complete planning first."
        elif prog["total"] > 0 and prog["remaining"] == 0:
            state = "all_done"
            instr = "All tracked tasks are complete. Run verify before archiving."
        else:
            state = "ready"
            instr = apply_cfg.get("instruction", "Implement pending tasks sequentially.")

        out: Dict[str, Any] = {
            "status": "SUCCESS",
            "target": "apply",
            "changeName": change_name,
            "state": state,
            "instruction": instr,
            "contextFiles": context_files,
            "tasks": tasks,
            "progress": prog,
            "missingArtifacts": missing,
            "taskTrackingConfigured": bool(apply_cfg.get("tracks")),
        }
        if context_str:
            out["context"] = context_str
        if cfg_warn:
            out["warning"] = cfg_warn
        return out

    if target == "archive":
        return {
            "status": "SUCCESS",
            "target": "archive",
            "changeName": change_name,
            "planningHome": status["planningHome"],
            "changeRoot": status["changeRoot"],
            "artifactPaths": status["artifactPaths"],
            "progress": status["progress"],
            "context": context_str,
            "operationGuidance": [
                "Run verify checks before archiving.",
                "Sync delta specs and validate main specs before moving changeRoot.",
            ],
        }

    # Artifact instructions
    art_def = next((a for a in schema.get("artifacts", []) if a["id"] == target), None)
    if not art_def:
        return {"status": "ERROR", "error": f"Artifact '{target}' not defined in schema '{status['schemaName']}'."}

    if target == "specs" and status["skipSpecs"]:
        return {
            "status": "SUCCESS",
            "target": target,
            "skipped": True,
            "warning": "Change declares skip_specs: true; specs artifact MUST NOT be created.",
        }

    tpl_path = SCHEMAS_DIR / status["schemaName"] / "templates" / art_def.get("template", f"{target}.md")
    template_text = tpl_path.read_text(encoding="utf-8") if tpl_path.exists() else ""

    deps = []
    for dep_id in art_def.get("requires", []):
        dep_info = status["artifactPaths"].get(dep_id, {})
        deps.append({
            "id": dep_id,
            "skipped": (dep_id == "specs" and status["skipSpecs"]),
            "paths": dep_info.get("existingOutputPaths", []),
        })

    res: Dict[str, Any] = {
        "status": "SUCCESS",
        "target": target,
        "changeName": change_name,
        "changeRoot": str(change_dir),
        "resolvedOutputPath": status["artifactPaths"][target]["resolvedOutputPath"],
        "template": template_text,
        "instruction": art_def.get("instruction", ""),
        "dependencies": deps,
        "rules": rules_map.get(target, ""),
    }
    if context_str:
        res["context"] = context_str
    if cfg_warn:
        res["warning"] = cfg_warn
    return res


# ----------------------------------------------------------------------
# Spec Parsing & Validation
# ----------------------------------------------------------------------

def _parse_spec_requirements(text: str) -> Dict[str, Any]:
    """Parse a spec.md or delta spec.md into structured Purpose and Delta/Requirement blocks."""
    lines = text.splitlines()
    purpose_lines: List[str] = []
    in_purpose = False
    current_section = "MAIN"  # MAIN | ADDED | MODIFIED | REMOVED | RENAMED
    sections: Dict[str, List[Dict[str, Any]]] = {
        "MAIN": [], "ADDED": [], "MODIFIED": [], "REMOVED": [], "RENAMED": []
    }
    current_req: Optional[Dict[str, Any]] = None

    def flush_req() -> None:
        nonlocal current_req
        if current_req is not None:
            current_req["raw"] = "\n".join(current_req["lines"]).strip()
            sections[current_section].append(current_req)
            current_req = None

    for ln in lines:
        if ln.startswith("## Purpose"):
            flush_req()
            in_purpose = True
            continue
        if ln.startswith("## ") and not ln.startswith("### "):
            in_purpose = False
            flush_req()
            dm = DELTA_HEADER_RE.match(ln)
            if dm:
                current_section = dm.group(1).upper()
            elif ln.strip().startswith("## Requirements"):
                current_section = "MAIN"
            continue

        if in_purpose:
            if not ln.strip().startswith("<!--"):
                purpose_lines.append(ln)
            continue

        rm = REQ_HEADER_RE.match(ln)
        if rm:
            flush_req()
            req_name = _normalize_req_name(rm.group(1))
            current_req = {
                "name": req_name,
                "header": ln,
                "lines": [ln],
                "scenarios": [],
                "body_lines": [],
                "in_scenario": False,
            }
            continue

        if current_req is not None:
            current_req["lines"].append(ln)
            sm = SCENARIO_HEADER_RE.match(ln)
            if sm:
                current_req["in_scenario"] = True
                current_req["scenarios"].append({
                    "name": sm.group(1).strip(),
                    "lines": [ln],
                })
            elif current_req["in_scenario"] and current_req["scenarios"]:
                current_req["scenarios"][-1]["lines"].append(ln)
            else:
                current_req["body_lines"].append(ln)

    flush_req()
    return {
        "purpose": "\n".join(purpose_lines).strip(),
        "sections": sections,
    }


def _validate_spec_file(spec_path: Path, is_delta: bool, strict: bool, main_spec_exists: bool) -> Tuple[List[str], List[str]]:
    """Validate a single main or delta spec.md file."""
    errors: List[str] = []
    warnings: List[str] = []
    text = spec_path.read_text(encoding="utf-8")
    parsed = _parse_spec_requirements(text)

    if is_delta:
        total_ops = sum(len(parsed["sections"][k]) for k in ("ADDED", "MODIFIED", "REMOVED", "RENAMED"))
        if parsed["sections"]["RENAMED"] or "## RENAMED Requirements" in text:
            # RENAMED uses FROM:/TO: bullets rather than ### Requirement:
            renamed_pairs = re.findall(r"FROM:\s*`?(.+?)`?\s*\n.*?TO:\s*`?(.+?)`?", text, re.IGNORECASE)
            if not renamed_pairs and total_ops == 0:
                errors.append(f"{spec_path.name}: Delta spec has no valid requirement operations.")
        elif total_ops == 0:
            errors.append(f"{spec_path.name}: Delta spec must contain at least one requirement under ADDED/MODIFIED/REMOVED/RENAMED.")

        if not main_spec_exists and parsed["sections"]["ADDED"]:
            purpose_len = len(parsed["purpose"])
            if purpose_len == 0:
                warnings.append(f"{spec_path.name}: New capability delta missing `## Purpose` section.")
            elif purpose_len < 50:
                warnings.append(f"{spec_path.name}: `## Purpose` is under 50 chars ({purpose_len} chars).")
    else:
        if "## ADDED Requirements" in text or "## MODIFIED Requirements" in text or "## REMOVED Requirements" in text:
            errors.append(f"{spec_path.name}: Main spec must not contain delta headers (ADDED/MODIFIED/REMOVED).")
        if not parsed["sections"]["MAIN"]:
            errors.append(f"{spec_path.name}: Main spec must have at least one `### Requirement:` block.")

    for sec_name, reqs in parsed["sections"].items():
        if sec_name in ("REMOVED", "RENAMED"):
            continue
        for req in reqs:
            body_text = "\n".join(req["body_lines"]).strip()
            if not re.search(r"\b(SHALL|MUST)\b", body_text):
                warnings.append(f"{spec_path.name}: Requirement '{req['name']}' should use normative SHALL or MUST.")
            if len(body_text) > 500:
                warnings.append(f"{spec_path.name}: Requirement '{req['name']}' description exceeds 500 chars ({len(body_text)}).")
            if not req["scenarios"]:
                errors.append(f"{spec_path.name}: Requirement '{req['name']}' has no `#### Scenario:` block.")
            for sc in req["scenarios"]:
                sc_text = "\n".join(sc["lines"])
                has_when = bool(re.search(r"\*\*WHEN\*\*|\bWHEN\b|\*\*GIVEN\*\*", sc_text))
                has_then = bool(re.search(r"\*\*THEN\*\*|\bTHEN\b", sc_text))
                if not (has_when and has_then):
                    warnings.append(f"{spec_path.name}: Scenario '{sc['name']}' missing WHEN/THEN clause.")

    if strict and warnings:
        errors.extend([f"[STRICT] {w}" for w in warnings])
        warnings = []

    return errors, warnings


def cmd_validate(target: str = "--all", workspace: Optional[Path] = None, strict: bool = False) -> Dict[str, Any]:
    """Validate OpenSpec changes and/or main specifications."""
    root = _find_openspec_root(workspace)
    if root is None:
        return {"status": "ERROR", "valid": False, "errors": ["No openspec/ root found."], "warnings": []}

    os_dir = root / "openspec"
    specs_dir = os_dir / "specs"
    changes_dir = os_dir / "changes"
    errors: List[str] = []
    warnings: List[str] = []

    def check_specs() -> None:
        if specs_dir.is_dir():
            for sp in sorted(specs_dir.rglob("spec.md")):
                e, w = _validate_spec_file(sp, is_delta=False, strict=strict, main_spec_exists=True)
                errors.extend(e)
                warnings.extend(w)

    def check_change(cname: str) -> None:
        cdir = changes_dir / cname
        if not cdir.is_dir():
            errors.append(f"Change '{cname}' not found.")
            return
        meta = _parse_simple_yaml((cdir / ".openspec.yaml").read_text(encoding="utf-8")) if (cdir / ".openspec.yaml").exists() else {}
        skip_specs = bool(meta.get("skip_specs", False))

        prop = cdir / "proposal.md"
        if not prop.is_file():
            errors.append(f"{cname}: Missing proposal.md")
        else:
            ptxt = prop.read_text(encoding="utf-8")
            for req_sec in ("## Why", "## What Changes"):
                if req_sec not in ptxt:
                    errors.append(f"{cname}/proposal.md: Missing `{req_sec}` section.")

        delta_specs = sorted((cdir / "specs").rglob("spec.md")) if (cdir / "specs").is_dir() else []
        if not delta_specs and not skip_specs:
            errors.append(f"{cname}: Zero delta specs found (set `skip_specs: true` in .openspec.yaml if no behavior changed).")
        if delta_specs and skip_specs:
            errors.append(f"{cname}: Declares `skip_specs: true` but delta specs exist under specs/.")

        for dsp in delta_specs:
            cap_path = dsp.parent.relative_to(cdir / "specs").as_posix()
            main_exists = (specs_dir / cap_path / "spec.md").is_file()
            e, w = _validate_spec_file(dsp, is_delta=True, strict=strict, main_spec_exists=main_exists)
            errors.extend(e)
            warnings.extend(w)

        tasks_file = cdir / "tasks.md"
        if tasks_file.is_file():
            tasks, _ = _parse_tasks(cdir)
            if not tasks:
                warnings.append(f"{cname}/tasks.md: Contains no tracked `- [ ]` task checkboxes.")
                if strict:
                    errors.append(f"[STRICT] {cname}/tasks.md: Contains no tracked `- [ ]` task checkboxes.")

    if target == "--specs":
        check_specs()
    elif target == "--all":
        check_specs()
        if changes_dir.is_dir():
            for entry in sorted(changes_dir.iterdir()):
                if entry.is_dir() and entry.name != "archive":
                    check_change(entry.name)
    else:
        check_change(target)

    return {
        "status": "SUCCESS" if not errors else "FAILED",
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


# ----------------------------------------------------------------------
# Delta Spec Sync & Archive
# ----------------------------------------------------------------------

def _extract_renamed_pairs(text: str) -> List[Tuple[str, str]]:
    """Extract FROM / TO requirement pairs from `## RENAMED Requirements`."""
    in_renamed = False
    buf: List[str] = []
    for ln in text.splitlines():
        if ln.startswith("## "):
            in_renamed = bool(re.match(r"^##\s+RENAMED\s+Requirements\s*$", ln, re.IGNORECASE))
            continue
        if in_renamed:
            buf.append(ln)
    section_text = "\n".join(buf)
    pairs: List[Tuple[str, str]] = []
    from_val: Optional[str] = None
    for ln in section_text.splitlines():
        fm = re.search(r"FROM:\s*(?:###\s*Requirement:\s*)?`?([^`\n]+?)`?\s*$", ln, re.IGNORECASE)
        tm = re.search(r"TO:\s*(?:###\s*Requirement:\s*)?`?([^`\n]+?)`?\s*$", ln, re.IGNORECASE)
        if fm:
            from_val = _normalize_req_name(fm.group(1))
        elif tm and from_val:
            pairs.append((from_val, _normalize_req_name(tm.group(1))))
            from_val = None
    return pairs


def _render_main_spec(title: str, purpose: str, reqs: List[Dict[str, Any]]) -> str:
    """Serialize main spec.md cleanly."""
    parts = [f"# {title}", "", "## Purpose", "", purpose or "TBD - Update capability purpose.", "", "## Requirements", ""]
    for req in reqs:
        parts.append(req["raw"])
        parts.append("")
    return "\n".join(parts).rstrip() + "\n"


def cmd_sync_specs(change_name: str, workspace: Optional[Path] = None, dry_run: bool = False) -> Dict[str, Any]:
    """Merge delta specs from a change into main openspec/specs/ safely."""
    status = cmd_status(change_name, workspace)
    if status.get("status") == "ERROR":
        return status

    root = Path(status["planningHome"]["root"])
    os_dir = root / "openspec"
    specs_dir = os_dir / "specs"
    change_dir = Path(status["changeRoot"])
    meta = _parse_simple_yaml((change_dir / ".openspec.yaml").read_text(encoding="utf-8")) if (change_dir / ".openspec.yaml").exists() else {}
    retire_caps = bool(meta.get("retire_capabilities", False))

    delta_paths = [Path(p) for p in status["artifactPaths"].get("specs", {}).get("existingOutputPaths", [])]
    if not delta_paths:
        return {"status": "SUCCESS", "synced": [], "message": "No delta specs to sync."}

    synced: List[Dict[str, Any]] = []
    backups: List[Tuple[Path, Optional[str]]] = []

    try:
        for dsp in delta_paths:
            cap_path = dsp.parent.relative_to(change_dir / "specs").as_posix()
            main_spec = specs_dir / cap_path / "spec.md"
            if not _is_within_root(main_spec, specs_dir):
                raise ValueError(f"Capability path escapes specs root: {cap_path}")

            delta_text = dsp.read_text(encoding="utf-8")
            delta = _parse_spec_requirements(delta_text)
            renamed_pairs = _extract_renamed_pairs(delta_text)

            added = delta["sections"]["ADDED"]
            modified = delta["sections"]["MODIFIED"]
            removed = delta["sections"]["REMOVED"]

            if not main_spec.exists():
                if modified or renamed_pairs:
                    raise ValueError(f"{cap_path}: Cannot apply MODIFIED/RENAMED without an existing main spec.")
                if not added:
                    if removed and retire_caps:
                        synced.append({"capability": cap_path, "action": "already_retired"})
                        continue
                    raise ValueError(f"{cap_path}: New capability delta requires at least one ADDED requirement.")
                title = f"{cap_path.split('/')[-1]} Specification"
                new_content = _render_main_spec(title, delta["purpose"], added)
                if not dry_run:
                    backups.append((main_spec, None))
                    main_spec.parent.mkdir(parents=True, exist_ok=True)
                    main_spec.write_text(new_content, encoding="utf-8")
                synced.append({"capability": cap_path, "action": "created", "added": len(added)})
                continue

            # Existing main spec merge
            old_content = main_spec.read_text(encoding="utf-8")
            main_parsed = _parse_spec_requirements(old_content)
            title_line = next((ln.lstrip("# ").strip() for ln in old_content.splitlines() if ln.startswith("# ")), f"{cap_path} Specification")
            reqs = list(main_parsed["sections"]["MAIN"])
            req_index = {r["name"]: idx for idx, r in enumerate(reqs)}

            for old_name, new_name in renamed_pairs:
                if old_name in req_index:
                    idx = req_index.pop(old_name)
                    reqs[idx]["name"] = new_name
                    reqs[idx]["raw"] = re.sub(r"^###\s+Requirement:\s*.*$", f"### Requirement: {new_name}", reqs[idx]["raw"], count=1, flags=re.MULTILINE)
                    req_index[new_name] = idx

            for rem in removed:
                if rem["name"] in req_index:
                    reqs[req_index[rem["name"]]] = None  # type: ignore

            reqs = [r for r in reqs if r is not None]
            req_index = {r["name"]: idx for idx, r in enumerate(reqs)}

            for mod in modified:
                if mod["name"] in req_index:
                    reqs[req_index[mod["name"]]] = mod
                else:
                    raise ValueError(f"{cap_path}: MODIFIED requirement '{mod['name']}' not found in main spec.")

            for add in added:
                if add["name"] in req_index:
                    reqs[req_index[add["name"]]] = add
                else:
                    reqs.append(add)
                    req_index[add["name"]] = len(reqs) - 1

            if not reqs:
                if retire_caps:
                    if not dry_run:
                        backups.append((main_spec, old_content))
                        main_spec.unlink()
                    synced.append({"capability": cap_path, "action": "retired"})
                    continue
                raise ValueError(f"{cap_path}: Removing all requirements leaves empty spec without `retire_capabilities: true`.")

            merged = _render_main_spec(title_line, main_parsed["purpose"], reqs)
            if not dry_run:
                backups.append((main_spec, old_content))
                main_spec.write_text(merged, encoding="utf-8")
            synced.append({
                "capability": cap_path,
                "action": "updated",
                "added": len(added),
                "modified": len(modified),
                "removed": len(removed),
                "renamed": len(renamed_pairs),
            })

        if not dry_run:
            val = cmd_validate("--specs", workspace=root, strict=False)
            if not val["valid"]:
                raise ValueError(f"Post-sync validation failed: {'; '.join(val['errors'])}")

        return {"status": "SUCCESS", "dryRun": dry_run, "synced": synced}

    except Exception as exc:
        if not dry_run:
            for path, prev in reversed(backups):
                if prev is None and path.exists():
                    path.unlink()
                elif prev is not None:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(prev, encoding="utf-8")
        return {"status": "ERROR", "error": str(exc), "rolledBack": not dry_run}


def cmd_archive(change_name: str, workspace: Optional[Path] = None, skip_sync: bool = False, yes: bool = False) -> Dict[str, Any]:
    """Validate, sync delta specs, and archive a completed OpenSpec change."""
    status = cmd_status(change_name, workspace)
    if status.get("status") == "ERROR":
        return status

    prog = status["progress"]
    incomplete_arts = [a["id"] for a in status["artifacts"] if a["status"] not in ("done", "skipped") and a["id"] != "design"]
    if (prog["remaining"] > 0 or incomplete_arts) and not yes:
        return {
            "status": "BLOCKED",
            "reason": "Incomplete artifacts or tasks. Confirm with --yes to override.",
            "incompleteArtifacts": incomplete_arts,
            "remainingTasks": prog["remaining"],
        }

    changes_dir = Path(status["planningHome"]["changesDir"])
    archive_dir = changes_dir / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    change_dir = Path(status["changeRoot"])

    if re.match(r"^\d{4}-\d{2}-\d{2}-", change_name):
        target_name = change_name
    else:
        target_name = f"{datetime.date.today().isoformat()}-{change_name}"

    target_dir = archive_dir / target_name
    if target_dir.exists():
        return {"status": "ERROR", "error": f"Archive target already exists: {target_dir}"}

    sync_res: Dict[str, Any] = {"synced": [], "skipped": skip_sync}
    if not skip_sync and not status["skipSpecs"]:
        sync_res = cmd_sync_specs(change_name, workspace=Path(status["planningHome"]["root"]))
        if sync_res.get("status") == "ERROR":
            return {"status": "ERROR", "error": f"Spec sync failed; change NOT archived: {sync_res.get('error')}"}

    shutil.move(str(change_dir), str(target_dir))
    return {
        "status": "SUCCESS",
        "change": change_name,
        "archivedTo": str(target_dir),
        "specsSync": sync_res,
        "warnings": (
            ([f"{prog['remaining']} incomplete tasks"] if prog["remaining"] > 0 else [])
            + ([f"Incomplete artifacts: {', '.join(incomplete_arts)}"] if incomplete_arts else [])
        ),
    }


def cmd_doctor(workspace: Optional[Path] = None) -> Dict[str, Any]:
    """Run health diagnostics on an OpenSpec workspace."""
    root = _find_openspec_root(workspace)
    if root is None:
        return {"status": "ERROR", "healthy": False, "issues": ["No openspec/ directory found."]}

    issues: List[str] = []
    _, cfg_warn = _read_config(root)
    if cfg_warn:
        issues.append(cfg_warn)

    val = cmd_validate("--all", workspace=root)
    issues.extend(val.get("errors", []))
    return {
        "status": "SUCCESS",
        "healthy": len(issues) == 0,
        "root": str(root),
        "issues": issues,
        "warnings": val.get("warnings", []),
    }


# ----------------------------------------------------------------------
# Self-Test Suite
# ----------------------------------------------------------------------

def run_self_test() -> int:
    """Comprehensive lifecycle self-test inside a temporary directory."""
    print("[*] Running OpenSpec Engine Self-Test...")
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        assert _find_openspec_root(ws) is None, "Expected no root before init"

        init_res = cmd_init(ws)
        assert init_res["status"] == "SUCCESS"
        assert _find_openspec_root(ws) == ws.resolve()

        new_res = cmd_new_change("add-csv-export", workspace=ws)
        assert new_res["status"] == "SUCCESS"
        cdir = Path(new_res["changeRoot"])

        # Populate proposal, delta spec, design, tasks
        (cdir / "proposal.md").write_text(
            "# Proposal\n\n## Why\nUsers need data export.\n\n## What Changes\n- Add CSV export.\n\n"
            "## Capabilities\n### New Capabilities\n- `data-export`: Export records to CSV.\n\n## Impact\n- API\n",
            encoding="utf-8",
        )
        (cdir / "specs" / "data-export").mkdir(parents=True)
        (cdir / "specs" / "data-export" / "spec.md").write_text(
            "# Spec Delta\n\n## Purpose\nAllows authenticated users to download their workspace data as standard RFC-4180 CSV files.\n\n"
            "## ADDED Requirements\n\n### Requirement: Export workspace records\n"
            "The system SHALL allow users to export records as CSV.\n\n"
            "#### Scenario: Successful download\n- **WHEN** user triggers export\n- **THEN** system returns CSV file\n",
            encoding="utf-8",
        )
        (cdir / "tasks.md").write_text(
            "# Tasks\n\n## 1. Export\n- [x] 1.1 Implement CSV serializer and verify unit tests pass\n",
            encoding="utf-8",
        )

        st = cmd_status("add-csv-export", workspace=ws)
        assert st["isPlanningComplete"] is True
        assert st["progress"] == {"total": 1, "complete": 1, "remaining": 0}

        val = cmd_validate("add-csv-export", workspace=ws, strict=True)
        assert val["valid"] is True, f"Strict validation failed: {val}"

        arch = cmd_archive("add-csv-export", workspace=ws)
        assert arch["status"] == "SUCCESS", f"Archive failed: {arch}"
        main_spec = ws / "openspec" / "specs" / "data-export" / "spec.md"
        assert main_spec.is_file()

        # Test MODIFIED + REMOVED delta on existing spec
        assert cmd_new_change("update-csv-export", workspace=ws)["status"] == "SUCCESS"
        cdir2 = ws / "openspec" / "changes" / "update-csv-export"
        (cdir2 / "proposal.md").write_text("# Proposal\n\n## Why\nRefine export.\n\n## What Changes\n- Add size limit.\n", encoding="utf-8")
        (cdir2 / "specs" / "data-export").mkdir(parents=True)
        (cdir2 / "specs" / "data-export" / "spec.md").write_text(
            "# Spec Delta\n\n## MODIFIED Requirements\n\n### Requirement: Export workspace records\n"
            "The system MUST allow users to export up to 10k records as CSV.\n\n"
            "#### Scenario: Successful download\n- **WHEN** user triggers export under 10k rows\n- **THEN** system returns CSV file\n",
            encoding="utf-8",
        )
        (cdir2 / "tasks.md").write_text("# Tasks\n\n- [x] 1.1 Enforce 10k row cap\n", encoding="utf-8")
        arch2 = cmd_archive("update-csv-export", workspace=ws)
        assert arch2["status"] == "SUCCESS"
        assert "10k records" in main_spec.read_text(encoding="utf-8")

        doc = cmd_doctor(ws)
        assert doc["healthy"] is True, f"Doctor failed: {doc}"

    print("[+] OPENSPEC ENGINE SELF-TEST PASSED!")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Native OpenSpec Engine for Agent Foundry")
    parser.add_argument("--test", action="store_true", help="Run built-in self-test suite")
    parser.add_argument("--workspace", help="Optional workspace path override")
    sub = parser.add_subparsers(dest="cmd")

    p_init = sub.add_parser("init", help="Initialize openspec/ workspace")
    p_init.add_argument("--schema", default="spec-driven")

    p_list = sub.add_parser("list", help="List changes or specs")
    p_list.add_argument("--specs", action="store_true")
    p_list.add_argument("--json", action="store_true")

    p_new = sub.add_parser("new", help="Create a new change")
    p_new.add_argument("name")
    p_new.add_argument("--schema", default="spec-driven")
    p_new.add_argument("--skip-specs", action="store_true")
    p_new.add_argument("--retire-capabilities", action="store_true")

    p_stat = sub.add_parser("status", help="Inspect change status")
    p_stat.add_argument("--change", required=True)
    p_stat.add_argument("--json", action="store_true")

    p_inst = sub.add_parser("instructions", help="Get artifact or apply instructions")
    p_inst.add_argument("target")
    p_inst.add_argument("--change", required=True)
    p_inst.add_argument("--json", action="store_true")

    p_val = sub.add_parser("validate", help="Validate specs or changes")
    p_val.add_argument("target", nargs="?", default="--all")
    p_val.add_argument("--specs", action="store_true")
    p_val.add_argument("--all", action="store_true")
    p_val.add_argument("--strict", action="store_true")
    p_val.add_argument("--json", action="store_true")

    p_sync = sub.add_parser("sync-specs", help="Merge delta specs into main specs")
    p_sync.add_argument("--change", required=True)
    p_sync.add_argument("--dry-run", action="store_true")
    p_sync.add_argument("--json", action="store_true")

    p_arch = sub.add_parser("archive", help="Sync specs and archive change")
    p_arch.add_argument("--change", required=True)
    p_arch.add_argument("--skip-sync", action="store_true")
    p_arch.add_argument("--yes", action="store_true")
    p_arch.add_argument("--json", action="store_true")

    p_doc = sub.add_parser("doctor", help="Check OpenSpec workspace health")
    p_doc.add_argument("--json", action="store_true")

    args = parser.parse_args()
    if args.test:
        return run_self_test()

    ws = Path(args.workspace).resolve() if args.workspace else None
    out: Any = None
    if args.cmd == "init":
        out = cmd_init(ws, schema=args.schema)
    elif args.cmd == "list":
        out = cmd_list(ws, specs_only=args.specs)
    elif args.cmd == "new":
        out = cmd_new_change(args.name, ws, schema=args.schema, skip_specs=args.skip_specs, retire_capabilities=args.retire_capabilities)
    elif args.cmd == "status":
        out = cmd_status(args.change, ws)
    elif args.cmd == "instructions":
        out = cmd_instructions(args.target, args.change, ws)
    elif args.cmd == "validate":
        tgt = "--specs" if args.specs else ("--all" if args.all else args.target)
        out = cmd_validate(tgt, ws, strict=args.strict)
    elif args.cmd == "sync-specs":
        out = cmd_sync_specs(args.change, ws, dry_run=args.dry_run)
    elif args.cmd == "archive":
        out = cmd_archive(args.change, ws, skip_sync=args.skip_sync, yes=args.yes)
    elif args.cmd == "doctor":
        out = cmd_doctor(ws)
    else:
        parser.print_help()
        return 0

    print(json.dumps(out, indent=2))
    if isinstance(out, dict) and (out.get("status") == "ERROR" or out.get("valid") is False or out.get("root") is None and args.cmd == "list"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
