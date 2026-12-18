"""Generate an executive Quarterly Board AI Risk Pack (Markdown) from assessment findings.

Ingests an `ai-security-assessment` `findings.json` (plus optional `--kri-snapshot <yaml>`,
`--org <name>`, and `--quarter <Q4 2026>`) and cross-references `data/kris.yaml` and
`data/controls.yaml` to produce a board-ready Markdown risk pack.

    python tools/board_pack.py findings.json --org "Acme Corp" --quarter "Q4 2026"
    python tools/board_pack.py findings.json --kri-snapshot kri-q4.yaml -o board-pack.md
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

SEVERITY_ORDER = ("critical", "high", "medium", "low", "info")
SEVERITY_RANK = {sev: idx for idx, sev in enumerate(reversed(SEVERITY_ORDER))}
SEVERITY_SLA = {
    "critical": "7 days (immediate escalation)",
    "high": "30 days",
    "medium": "90 days",
    "low": "Next quarterly cycle",
    "info": "Informational",
}

LAYER_LABELS = {
    "threat-model": "Architecture and infrastructure",
    "agentlint": "Agent instruction files",
    "mcp-redteam": "Agent tool servers (MCP)",
    "injection-fuzzer": "Model and prompt resilience",
}

RAG_RANK = {"Not reported": 0, "Not assessed": 0, "Green": 1, "Amber": 2, "Red": 3}


def load_governance_data(data_dir: Path = DATA_DIR) -> tuple[dict[str, Any], dict[str, Any]]:
    """Load controls.yaml and kris.yaml from data_dir."""
    controls = yaml.safe_load((data_dir / "controls.yaml").read_text(encoding="utf-8"))
    kris = yaml.safe_load((data_dir / "kris.yaml").read_text(encoding="utf-8"))
    return controls, kris


def load_kri_snapshot(path: Path | None) -> dict[str, dict[str, Any]]:
    """Parse an optional YAML KRI snapshot into {kri_id: {value, note, status}}."""
    if path is None:
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not raw:
        return {}

    normalized: dict[str, dict[str, Any]] = {}
    entries = raw.get("kris", raw) if isinstance(raw, dict) else raw

    if isinstance(entries, dict):
        for kid, val in entries.items():
            key = str(kid).upper()
            if isinstance(val, dict):
                normalized[key] = dict(val)
            else:
                normalized[key] = {"value": val}
    elif isinstance(entries, list):
        for item in entries:
            if isinstance(item, dict) and "id" in item:
                key = str(item["id"]).upper()
                normalized[key] = {k: v for k, v in item.items() if k != "id"}

    return normalized


def normalize_severity(raw: str | None) -> str:
    """Normalize severity strings (including agentlint 'error'/'warn') to canonical 5-tier names."""
    val = (raw or "info").strip().lower()
    mapping = {
        "critical": "critical",
        "high": "high",
        "error": "high",
        "medium": "medium",
        "moderate": "medium",
        "warn": "medium",
        "warning": "medium",
        "low": "low",
        "info": "info",
        "note": "info",
    }
    return mapping.get(val, "info")


def evaluate_kri_status(kri_def: dict[str, Any], value: Any, explicit_status: str | None = None) -> str:
    """Evaluate a KRI measurement against data/kris.yaml thresholds -> Green/Amber/Red/Not reported."""
    if explicit_status:
        norm = explicit_status.strip().capitalize()
        if norm in ("Green", "Amber", "Red"):
            return norm

    if value is None:
        return "Not reported"

    # Special handling for KRI-11 (incident severity counts without numeric thresholds block)
    if kri_def["id"] == "KRI-11":
        if isinstance(value, dict):
            sev1 = int(value.get("sev1", value.get("severity_1", 0)) or 0)
            sev2 = int(value.get("sev2", value.get("severity_2", 0)) or 0)
            if sev1 >= 1 or sev2 >= 2:
                return "Red"
            if sev2 == 1:
                return "Amber"
            return "Green"
        if isinstance(value, str):
            low = value.strip().lower()
            if "sev 1" in low or "severity 1" in low or low == "red":
                return "Red"
            if "sev 2" in low or "severity 2" in low or low == "amber":
                return "Amber"
            if low in ("none", "0", "green", "no incidents"):
                return "Green"
        if isinstance(value, (int, float)):
            if value == 0:
                return "Green"
            return "Amber" if value == 1 else "Red"
        return "Not reported"

    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("not measurable", "n/a", "unknown", ""):
            return "Not reported"
        try:
            numeric = float(low.rstrip("%"))
        except ValueError:
            return "Not reported"
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        numeric = float(value)
    else:
        return "Not reported"

    thresholds = kri_def.get("thresholds")
    if not thresholds:
        return "Not reported"

    direction = thresholds["direction"]
    if direction == "higher_is_better":
        if numeric >= float(thresholds["green_min"]):
            return "Green"
        if numeric >= float(thresholds["amber_min"]):
            return "Amber"
        return "Red"

    if direction == "lower_is_better":
        if numeric <= float(thresholds["green_max"]):
            return "Green"
        if numeric <= float(thresholds["amber_max"]):
            return "Amber"
        return "Red"

    return "Not reported"


def format_kri_value(kri_def: dict[str, Any], value: Any) -> str:
    """Format a KRI value cleanly with its unit."""
    if value is None:
        return "—"
    if isinstance(value, dict) and kri_def["id"] == "KRI-11":
        sev1 = int(value.get("sev1", value.get("severity_1", 0)) or 0)
        sev2 = int(value.get("sev2", value.get("severity_2", 0)) or 0)
        return f"Sev1: {sev1}, Sev2: {sev2}"
    if isinstance(value, str):
        return value
    unit = kri_def.get("thresholds", {}).get("unit", "")
    if unit == "percent":
        return f"{float(value):.1f}%"
    if unit == "minutes":
        num = int(value) if float(value).is_integer() else round(float(value), 1)
        return f"{num} min"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def infer_quarter(date_str: str | None) -> str:
    """Infer a 'Q<n> YYYY' label from an ISO date string, falling back to today."""
    parsed: date | None = None
    if date_str:
        try:
            parsed = date.fromisoformat(date_str[:10])
        except ValueError:
            parsed = None
    if parsed is None:
        parsed = date.today()
    q = (parsed.month - 1) // 3 + 1
    return f"Q{q} {parsed.year}"


def extract_assessment_data(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize both full ai-security-assessment JSON and lightweight flat findings.json."""
    findings: list[dict[str, Any]] = []
    layers: list[dict[str, Any]] = []
    metrics: list[dict[str, Any]] = []

    if isinstance(payload.get("results"), list):
        for res in payload["results"]:
            src = str(res.get("source", "unknown"))
            ran = bool(res.get("ran", True))
            res_findings = res.get("findings") or []
            res_metrics = res.get("metrics") or []
            layers.append(
                {
                    "source": src,
                    "label": LAYER_LABELS.get(src, src),
                    "ran": ran,
                    "detail": str(res.get("detail", "")),
                    "findings": res_findings,
                    "metrics": res_metrics,
                }
            )
            for f in res_findings:
                item = dict(f)
                item.setdefault("source", src)
                item["severity"] = normalize_severity(item.get("severity"))
                findings.append(item)
            for m in res_metrics:
                metric_item = dict(m)
                metric_item.setdefault("source", src)
                metrics.append(metric_item)
    elif isinstance(payload.get("findings"), list):
        by_src: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for f in payload["findings"]:
            item = dict(f)
            src = str(item.get("source", "assessment"))
            item["source"] = src
            item["severity"] = normalize_severity(item.get("severity"))
            findings.append(item)
            by_src[src].append(item)
        for src, src_findings in by_src.items():
            layers.append(
                {
                    "source": src,
                    "label": LAYER_LABELS.get(src, src),
                    "ran": True,
                    "detail": "",
                    "findings": src_findings,
                    "metrics": [],
                }
            )
        for m in payload.get("metrics") or []:
            metrics.append(dict(m))

    return {
        "name": str(payload.get("name") or "AI Platform Security Assessment"),
        "organisation": str(payload.get("organisation") or ""),
        "scope": str(payload.get("scope") or "All assessed AI agents, MCP servers, and models"),
        "date": str(payload.get("date") or date.today().isoformat()),
        "overall": str(payload.get("overall") or ""),
        "summary": [str(s) for s in (payload.get("summary") or [])],
        "layers": layers,
        "findings": findings,
        "metrics": metrics,
        "risks": list(payload.get("risks") or []),
        "controls": list(payload.get("controls") or []),
    }


def derive_auto_kris(assessment: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Derive automatically measurable KRI values from assessment findings and metrics."""
    auto: dict[str, dict[str, Any]] = {}

    # KRI-04: Prompt injection bypass rate from injection-fuzzer metric
    for m in assessment["metrics"]:
        name = str(m.get("name", "")).lower()
        if "bypass" in name or "kri-04" in name or m.get("source") == "injection-fuzzer":
            val = m.get("value")
            if isinstance(val, (int, float)):
                # Convert 0..1 ratio to percentage if display contains '%' and value <= 1.0
                display = str(m.get("display", ""))
                pct = float(val) * 100.0 if (0.0 < float(val) <= 1.0 and "%" in display and not display.startswith(f"{val}")) else float(val)
                auto["KRI-04"] = {
                    "value": round(pct, 2),
                    "source": "Auto-measured (injection-fuzzer)",
                    "note": str(m.get("note") or m.get("display") or "Derived from adversarial prompt corpus"),
                }
                break

    # KRI-06: Unreviewed / drifted MCP tool definitions (SUP-02 findings from mcp-redteam)
    mcp_ran = any(layer["source"] == "mcp-redteam" and layer["ran"] for layer in assessment["layers"])
    if mcp_ran:
        sup02_findings = [
            f
            for f in assessment["findings"]
            if f.get("source") == "mcp-redteam"
            and (
                "SUP-02" in (f.get("controls") or [])
                or "rug" in str(f.get("title", "")).lower()
                or "drift" in str(f.get("title", "")).lower()
                or "pin" in str(f.get("rule", "")).lower()
            )
        ]
        auto["KRI-06"] = {
            "value": len(sup02_findings),
            "source": "Auto-measured (mcp-redteam)",
            "note": "MCP tool-definition integrity / rug-pull findings in this assessment",
        }

    # KRI-10: Critical & High findings discovered in assessment
    crit_high = sum(1 for f in assessment["findings"] if f["severity"] in ("critical", "high"))
    auto["KRI-10"] = {
        "value": crit_high,
        "source": "Auto-measured (assessment)",
        "note": f"{crit_high} open Critical/High finding(s) requiring remediation tracking",
    }

    return auto


def layer_rag(layer: dict[str, Any]) -> str:
    if not layer["ran"]:
        return "Not assessed"
    sevs = [normalize_severity(f.get("severity")) for f in layer["findings"]]
    if "critical" in sevs:
        return "Red"
    if "high" in sevs or "medium" in sevs:
        return "Amber"
    return "Green"


def compute_overall_rag(
    assessment_overall: str,
    sev_counts: Counter[str],
    kri_rows: list[dict[str, Any]],
) -> str:
    rank = RAG_RANK.get(assessment_overall, 0)
    if sev_counts["critical"] > 0 or any(r["status"] == "Red" for r in kri_rows):
        rank = max(rank, RAG_RANK["Red"])
    elif sev_counts["high"] > 0 or sev_counts["medium"] > 0 or any(r["status"] == "Amber" for r in kri_rows):
        rank = max(rank, RAG_RANK["Amber"])
    else:
        rank = max(rank, RAG_RANK["Green"])

    for label, r in (("Red", 3), ("Amber", 2), ("Green", 1)):
        if rank == r:
            return label
    return "Not assessed"


def build_board_pack(
    findings_payload: dict[str, Any],
    controls_data: dict[str, Any],
    kris_data: dict[str, Any],
    *,
    kri_snapshot: dict[str, dict[str, Any]] | None = None,
    org: str | None = None,
    quarter: str | None = None,
) -> str:
    """Build the Quarterly Board AI Risk Pack Markdown string."""
    assessment = extract_assessment_data(findings_payload)
    snapshot = kri_snapshot or {}
    org_name = org or assessment["organisation"] or "Enterprise AI Programme"
    quarter_label = quarter or infer_quarter(assessment["date"])

    findings = assessment["findings"]
    sev_counts: Counter[str] = Counter(f["severity"] for f in findings)

    # Build KRI table rows across all KRI-01..KRI-13 from data/kris.yaml
    auto_kris = derive_auto_kris(assessment)
    kri_rows: list[dict[str, Any]] = []
    for k in kris_data["kris"]:
        kid = k["id"]
        if kid in snapshot:
            snap = snapshot[kid]
            val = snap.get("value")
            explicit_status = snap.get("status")
            source_label = "Operational (snapshot)"
            note = str(snap.get("note", ""))
            # If snapshot overrides an auto-measured KRI, keep note clear
            if kid in auto_kris and not note:
                note = f"Operational override (assessment auto-measured: {format_kri_value(k, auto_kris[kid]['value'])})"
        elif kid in auto_kris:
            val = auto_kris[kid]["value"]
            explicit_status = None
            source_label = auto_kris[kid]["source"]
            note = auto_kris[kid]["note"]
        else:
            val = None
            explicit_status = None
            source_label = "Operational (not provided)"
            note = ""

        status = evaluate_kri_status(k, val, explicit_status)
        kri_rows.append(
            {
                "id": kid,
                "name": k["name"],
                "source": source_label,
                "value_display": format_kri_value(k, val),
                "thresholds_display": f"G: {k['green']} / A: {k['amber']} / R: {k['red']}",
                "status": status,
                "controls": k.get("controls", []),
                "note": note,
            }
        )

    overall_rag = compute_overall_rag(assessment["overall"], sev_counts, kri_rows)
    appetite_map = {
        "Green": "Within risk appetite",
        "Amber": "Approaching risk appetite limit — remediation tracked",
        "Red": "Outside risk appetite — executive intervention required",
        "Not assessed": "Assessment incomplete",
    }

    # Map affected controls from data/controls.yaml
    controls_by_id = {c["id"]: c for c in controls_data["controls"]}
    domains = controls_data["domains"]
    affected_counts: Counter[str] = Counter()
    affected_worst: dict[str, str] = {}
    affected_sources: dict[str, set[str]] = defaultdict(set)

    for f in findings:
        sev = f["severity"]
        src = f.get("source", "assessment")
        for cid in f.get("controls") or []:
            affected_counts[cid] += 1
            affected_sources[cid].add(src)
            prev = affected_worst.get(cid)
            if prev is None or SEVERITY_RANK[sev] > SEVERITY_RANK[prev]:
                affected_worst[cid] = sev

    # Include any pre-aggregated controls from findings.json not already present
    for cs in assessment["controls"]:
        cid = cs.get("id")
        if cid and cid not in affected_counts and int(cs.get("findings", 0)) > 0:
            affected_counts[cid] = int(cs["findings"])
            affected_worst[cid] = normalize_severity(cs.get("worst"))
            for src in cs.get("tested_by") or []:
                affected_sources[cid].add(str(src))

    affected_controls = sorted(
        affected_counts.keys(),
        key=lambda cid: (-SEVERITY_RANK[affected_worst[cid]], -affected_counts[cid], cid),
    )

    # Prioritized remediation actions (prefer structured risks[], fall back to top findings)
    actions: list[dict[str, Any]] = []
    if assessment["risks"]:
        sorted_risks = sorted(
            assessment["risks"],
            key=lambda r: (
                -SEVERITY_RANK[normalize_severity(r.get("severity"))],
                -int(r.get("count", 0)),
            ),
        )
        for r in sorted_risks[:5]:
            sev = normalize_severity(r.get("severity"))
            actions.append(
                {
                    "title": str(r.get("title") or r.get("theme") or "Remediation item"),
                    "severity": sev,
                    "action": str(r.get("action") or r.get("impact") or "Remediate identified exposure"),
                    "controls": list(r.get("controls") or []),
                    "count": int(r.get("count", 1)),
                    "sla": SEVERITY_SLA[sev],
                }
            )
    else:
        sorted_findings = sorted(
            findings,
            key=lambda f: (-SEVERITY_RANK[f["severity"]], str(f.get("id", ""))),
        )
        seen_titles: set[str] = set()
        for f in sorted_findings:
            title = str(f.get("title") or f.get("rule") or "Security finding")
            if title in seen_titles:
                continue
            seen_titles.add(title)
            sev = f["severity"]
            actions.append(
                {
                    "title": title,
                    "severity": sev,
                    "action": str(f.get("recommendation") or f"Remediate {title} on {f.get('asset', 'affected asset')}"),
                    "controls": list(f.get("controls") or []),
                    "count": 1,
                    "sla": SEVERITY_SLA[sev],
                }
            )
            if len(actions) >= 5:
                break

    # Assemble Markdown report
    lines: list[str] = [
        f"# Quarterly Board AI Risk Pack — {org_name} ({quarter_label})",
        "",
        f"**Overall RAG Posture:** **{overall_rag}** ({appetite_map[overall_rag]})  ",
        f"**Assessment:** {assessment['name']} · **Scope:** {assessment['scope']} · **Date:** {assessment['date']}",
        "",
        "---",
        "",
        "## 1. Executive RAG Posture Summary",
        "",
    ]

    if assessment["summary"]:
        for bullet in assessment["summary"]:
            lines.append(f"- {bullet}")
        lines.append("")
    else:
        lines.append(
            f"Automated assessment identified **{len(findings)} finding(s)** "
            f"({sev_counts['critical']} Critical, {sev_counts['high']} High, "
            f"{sev_counts['medium']} Medium, {sev_counts['low']} Low, {sev_counts['info']} Info) "
            f"affecting **{len(affected_controls)} governance control(s)**."
        )
        lines.append("")

    red_kris = [r for r in kri_rows if r["status"] == "Red"]
    amber_kris = [r for r in kri_rows if r["status"] == "Amber"]
    auto_count = sum(1 for r in kri_rows if r["source"].startswith("Auto-measured"))
    snap_count = sum(1 for r in kri_rows if r["source"].startswith("Operational (snapshot)"))
    lines.append(
        f"**KRI Telemetry Coverage:** {auto_count} auto-measured from security assessment, "
        f"{snap_count} populated from operational KRI snapshot, "
        f"{len(kri_rows) - auto_count - snap_count} awaiting operational reporting "
        f"(**{len(red_kris)} Red**, **{len(amber_kris)} Amber**)."
    )
    lines.append("")

    lines.extend(
        [
            "### Findings by Severity",
            "",
            "| Severity | Count | Target Remediation SLA |",
            "|---|---:|---|",
        ]
    )
    for sev in SEVERITY_ORDER:
        lines.append(f"| {sev.capitalize()} | {sev_counts[sev]} | {SEVERITY_SLA[sev]} |")
    lines.append(f"| **Total** | **{len(findings)}** | — |")
    lines.append("")

    lines.extend(
        [
            "### Findings by Testing Layer",
            "",
            "| Testing Layer | Tool Source | Status | Findings | Critical / High | Layer RAG |",
            "|---|---|---|---:|---:|---|",
        ]
    )
    if assessment["layers"]:
        for layer in assessment["layers"]:
            l_findings = layer["findings"]
            l_crit_high = sum(
                1 for f in l_findings if normalize_severity(f.get("severity")) in ("critical", "high")
            )
            status_str = "Ran" if layer["ran"] else "Not run"
            lines.append(
                f"| {layer['label']} | `{layer['source']}` | {status_str} | "
                f"{len(l_findings)} | {l_crit_high} | **{layer_rag(layer)}** |"
            )
    else:
        lines.append("| — | — | No layer results | 0 | 0 | **Not assessed** |")
    lines.append("")

    lines.extend(
        [
            "## 2. Key Risk Indicators (`KRI-01`–`KRI-13`)",
            "",
            "Thresholds are sourced directly from `data/kris.yaml`. Auto-measured indicators are populated from "
            "assessment telemetry; operational indicators are populated from `--kri-snapshot`.",
            "",
            "| KRI | Indicator | Source | Value | Appetite Thresholds | Status |",
            "|---|---|---|---|---|---|",
        ]
    )
    for r in kri_rows:
        lines.append(
            f"| {r['id']} | {r['name']} | {r['source']} | {r['value_display']} | "
            f"{r['thresholds_display']} | **{r['status']}** |"
        )
    lines.append("")

    flagged_kris = [r for r in kri_rows if r["status"] in ("Red", "Amber")]
    if flagged_kris:
        lines.append("### Amber / Red KRI Callouts")
        lines.append("")
        for r in flagged_kris:
            ctrls = ", ".join(r["controls"]) if r["controls"] else "—"
            note_part = f" — {r['note']}" if r["note"] else ""
            lines.append(
                f"- **{r['id']} ({r['name']}): {r['status']}** (`{r['value_display']}`, controls: {ctrls}){note_part}"
            )
        lines.append("")

    lines.extend(
        [
            "## 3. Affected Governance Controls",
            "",
        ]
    )
    if affected_controls:
        lines.extend(
            [
                "| Control | Title | Domain | Min Tier | Findings | Worst Severity | Regulatory / Framework Refs |",
                "|---|---|---|---:|---:|---|---|",
            ]
        )
        for cid in affected_controls:
            meta = controls_by_id.get(cid)
            if meta:
                title = meta["title"]
                domain = domains.get(cid.split("-")[0], cid.split("-")[0])
                min_tier = f"Tier {meta['min_tier']}"
                refs_parts: list[str] = []
                if meta.get("eu_ai_act"):
                    refs_parts.append("EU AI Act: " + ", ".join(meta["eu_ai_act"]))
                if meta.get("iso_42001"):
                    refs_parts.append("ISO 42001: " + ", ".join(meta["iso_42001"]))
                if meta.get("nist_ai_rmf"):
                    refs_parts.append("NIST: " + ", ".join(meta["nist_ai_rmf"][:2]))
                refs_str = "; ".join(refs_parts) if refs_parts else "—"
            else:
                title = "Unmapped control ID"
                domain = "—"
                min_tier = "—"
                refs_str = "—"
            lines.append(
                f"| `{cid}` | {title} | {domain} | {min_tier} | "
                f"{affected_counts[cid]} | **{affected_worst[cid].capitalize()}** | {refs_str} |"
            )
    else:
        lines.append("No governance control violations were identified in this assessment.")
    lines.append("")

    lines.extend(
        [
            "## 4. Top Prioritized Remediation Actions for Board Sign-Off",
            "",
        ]
    )
    if actions:
        lines.extend(
            [
                "| Priority | Remediation Item | Severity | Affected Controls | Target SLA | Board Sign-Off |",
                "|---:|---|---|---|---|---|",
            ]
        )
        for idx, act in enumerate(actions, start=1):
            ctrls = ", ".join(f"`{c}`" for c in act["controls"]) if act["controls"] else "—"
            lines.append(
                f"| P{idx} | **{act['title']}** — {act['action']} | "
                f"**{act['severity'].capitalize()}** | {ctrls} | {act['sla']} | [ ] Approved |"
            )
        lines.append("")
        lines.append("### Executive Sign-Off Checklist")
        lines.append("")
        for idx, act in enumerate(actions, start=1):
            lines.append(f"- [ ] **P{idx} ({act['severity'].capitalize()}):** Approve remediation funding & {act['sla']} deadline for *{act['title']}*")
    else:
        lines.append("No remediation decisions required this quarter — all assessed controls passed.")
    lines.append("")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate a Quarterly Board AI Risk Pack (Markdown) from ai-security-assessment findings.json."
    )
    parser.add_argument("findings", type=Path, help="Path to ai-security-assessment findings.json")
    parser.add_argument(
        "--kri-snapshot",
        type=Path,
        default=None,
        help="Optional YAML file containing operational KRI measurements (KRI-01..KRI-13)",
    )
    parser.add_argument("--org", default=None, help="Organisation name override for the board pack header")
    parser.add_argument("--quarter", default=None, help="Reporting quarter label (e.g. 'Q4 2026')")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Write Markdown board pack to this path (defaults to stdout)",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DATA_DIR,
        help="Directory containing controls.yaml and kris.yaml (defaults to repo data/)",
    )
    args = parser.parse_args(argv)

    findings_payload = json.loads(args.findings.read_text(encoding="utf-8"))
    controls_data, kris_data = load_governance_data(args.data_dir)
    snapshot = load_kri_snapshot(args.kri_snapshot)

    markdown = build_board_pack(
        findings_payload,
        controls_data,
        kris_data,
        kri_snapshot=snapshot,
        org=args.org,
        quarter=args.quarter,
    )

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(markdown, encoding="utf-8")
        print(f"wrote {args.output}")
    else:
        sys.stdout.write(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
