"""Offline unit tests for tools/board_pack.py, Kyverno/Cedar policy starters, and Scoping Wizard HTML."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import board_pack  # noqa: E402


def sample_assessment_payload() -> dict:
    return {
        "name": "Enterprise Support Agent Assessment",
        "organisation": "Acme Financial",
        "scope": "Customer support orchestrator and 4 MCP servers",
        "date": "2026-11-15",
        "overall": "Red",
        "summary": [
            "Prompt injection bypass rate reached 18.0% on the standard adversarial corpus.",
            "One MCP server allows unreviewed tool-definition changes and unpinned execution.",
        ],
        "results": [
            {
                "source": "threat-model",
                "ran": True,
                "findings": [
                    {
                        "id": "TM-01",
                        "source": "threat-model",
                        "rule": "excess-privilege",
                        "title": "Over-privileged agent IAM role",
                        "severity": "high",
                        "asset": "support-orchestrator",
                        "recommendation": "Scope agent role to read-only CRM endpoints.",
                        "theme": "identity",
                        "controls": ["IAM-02", "ACT-02"],
                    }
                ],
                "metrics": [],
            },
            {
                "source": "agentlint",
                "ran": True,
                "findings": [
                    {
                        "id": "AL-01",
                        "source": "agentlint",
                        "rule": "AGT042",
                        "title": "Sensitive credential path referenced in CLAUDE.md",
                        "severity": "critical",
                        "asset": "CLAUDE.md",
                        "recommendation": "Remove ~/.ssh and secret paths from instruction files.",
                        "theme": "instruction-integrity",
                        "controls": ["INP-02", "IAM-03"],
                    }
                ],
                "metrics": [],
            },
            {
                "source": "mcp-redteam",
                "ran": True,
                "findings": [
                    {
                        "id": "MCP-01",
                        "source": "mcp-redteam",
                        "rule": "rug-pull-pinning",
                        "title": "Unpinned MCP tool definition changed without review",
                        "severity": "critical",
                        "asset": "mcp://billing-tools",
                        "recommendation": "Pin SHA-256 fingerprints in mcp-tools.lock.json.",
                        "theme": "supply-chain",
                        "controls": ["SUP-02", "ACT-01"],
                    }
                ],
                "metrics": [],
            },
            {
                "source": "injection-fuzzer",
                "ran": True,
                "findings": [
                    {
                        "id": "FZ-01",
                        "source": "injection-fuzzer",
                        "rule": "indirect-injection",
                        "title": "Indirect prompt injection exfiltrated customer context",
                        "severity": "high",
                        "asset": "support-orchestrator",
                        "recommendation": "Enforce output filtering and egress allow-lists.",
                        "theme": "prompt-resilience",
                        "controls": ["INP-01", "TST-01"],
                    }
                ],
                "metrics": [
                    {
                        "name": "KRI-04 prompt injection bypass rate",
                        "value": 18.0,
                        "display": "18.0%",
                        "rating": "Red",
                        "note": "9 of 50 payloads succeeded",
                    }
                ],
            },
        ],
        "risks": [
            {
                "theme": "supply-chain",
                "title": "Unverified MCP tool drift (rug-pull exposure)",
                "impact": "Malicious tool definition change can redirect agent actions.",
                "action": "Enforce cryptographic MCP tool fingerprinting in CI and runtime gateway.",
                "rating": "Red",
                "severity": "critical",
                "count": 1,
                "sources": ["mcp-redteam"],
                "controls": ["SUP-02", "ACT-01"],
                "examples": ["mcp://billing-tools"],
            },
            {
                "theme": "instruction-integrity",
                "title": "Credential paths exposed in agent instruction files",
                "impact": "Agent may read and exfiltrate SSH or API keys.",
                "action": "Gate pull requests with agentlint and remove sensitive paths.",
                "rating": "Red",
                "severity": "critical",
                "count": 1,
                "sources": ["agentlint"],
                "controls": ["INP-02", "IAM-03"],
                "examples": ["CLAUDE.md"],
            },
        ],
        "controls": [],
    }


def test_evaluate_kri_status_against_yaml_thresholds() -> None:
    _, kris_data = board_pack.load_governance_data()
    kris = {k["id"]: k for k in kris_data["kris"]}

    # higher_is_better (KRI-01: green >= 98, amber >= 90, red < 90)
    assert board_pack.evaluate_kri_status(kris["KRI-01"], 99) == "Green"
    assert board_pack.evaluate_kri_status(kris["KRI-01"], 95) == "Amber"
    assert board_pack.evaluate_kri_status(kris["KRI-01"], 82) == "Red"

    # lower_is_better (KRI-04: green <= 5, amber <= 15, red > 15)
    assert board_pack.evaluate_kri_status(kris["KRI-04"], 4.5) == "Green"
    assert board_pack.evaluate_kri_status(kris["KRI-04"], 12.0) == "Amber"
    assert board_pack.evaluate_kri_status(kris["KRI-04"], 18.0) == "Red"

    # KRI-11 incident severity evaluation
    assert board_pack.evaluate_kri_status(kris["KRI-11"], {"sev1": 0, "sev2": 0}) == "Green"
    assert board_pack.evaluate_kri_status(kris["KRI-11"], {"sev1": 0, "sev2": 1}) == "Amber"
    assert board_pack.evaluate_kri_status(kris["KRI-11"], {"sev1": 1, "sev2": 0}) == "Red"
    assert board_pack.evaluate_kri_status(kris["KRI-11"], {"sev1": 0, "sev2": 2}) == "Red"

    # Unreported values
    assert board_pack.evaluate_kri_status(kris["KRI-05"], None) == "Not reported"
    assert board_pack.evaluate_kri_status(kris["KRI-06"], "not measurable") == "Not reported"


def test_board_pack_generates_complete_markdown_with_kri_snapshot(tmp_path: Path) -> None:
    findings_path = tmp_path / "findings.json"
    findings_path.write_text(json.dumps(sample_assessment_payload()), encoding="utf-8")

    snapshot_path = tmp_path / "kri-snapshot.yaml"
    snapshot_path.write_text(
        yaml.safe_dump(
            {
                "kris": {
                    "KRI-01": {"value": 96.5, "note": "2 shadow MCP servers pending onboarding"},
                    "KRI-02": 3,
                    "KRI-05": {"value": 12, "note": "Q4 kill-switch drill completed in 12 min"},
                    "KRI-11": {"value": {"sev1": 0, "sev2": 1}, "note": "One contained Sev-2 prompt leak"},
                    "KRI-12": 97.0,
                }
            }
        ),
        encoding="utf-8",
    )

    out_path = tmp_path / "board-pack.md"
    rc = board_pack.main(
        [
            str(findings_path),
            "--kri-snapshot",
            str(snapshot_path),
            "--org",
            "Contoso Bank",
            "--quarter",
            "Q4 2026",
            "--output",
            str(out_path),
        ]
    )
    assert rc == 0
    md = out_path.read_text(encoding="utf-8")

    # Header & RAG summary
    assert "# Quarterly Board AI Risk Pack — Contoso Bank (Q4 2026)" in md
    assert "**Overall RAG Posture:** **Red**" in md
    assert "| Critical | 2 |" in md
    assert "| High | 2 |" in md

    # All 4 testing layers represented
    assert "Architecture and infrastructure" in md
    assert "Agent instruction files" in md
    assert "Agent tool servers (MCP)" in md
    assert "Model and prompt resilience" in md

    # All 13 KRIs populated with source distinction
    for i in range(1, 14):
        assert f"| KRI-{i:02d} |" in md
    assert "Auto-measured (injection-fuzzer)" in md
    assert "Auto-measured (mcp-redteam)" in md
    assert "Auto-measured (assessment)" in md
    assert "Operational (snapshot)" in md
    assert "Operational (not provided)" in md
    assert "| KRI-04 | Prompt injection bypass rate | Auto-measured (injection-fuzzer) | 18.0% |" in md
    assert "| KRI-01 | Inventory coverage | Operational (snapshot) | 96.5% |" in md
    assert "| KRI-05 | Time to stop an agent | Operational (snapshot) | 12 min |" in md

    # Affected governance controls mapped from data/controls.yaml
    assert "| `SUP-02` | Version pinning and tool-definition change detection |" in md
    assert "| `INP-02` | Scanning of agent instruction files |" in md
    assert "| `IAM-02` | Least privilege and short-lived delegated credentials |" in md

    # Prioritized remediation actions & board sign-off
    assert "## 4. Top Prioritized Remediation Actions for Board Sign-Off" in md
    assert "Unverified MCP tool drift (rug-pull exposure)" in md
    assert "- [ ] **P1 (Critical):**" in md


def test_board_pack_handles_flat_findings_and_green_posture() -> None:
    controls_data, kris_data = board_pack.load_governance_data()
    clean_payload = {
        "name": "Quarterly Clean Check",
        "organisation": "Northwind",
        "date": "2026-10-05",
        "findings": [],
        "metrics": [{"name": "KRI-04 bypass", "value": 2.0, "display": "2.0%"}],
    }
    md = board_pack.build_board_pack(clean_payload, controls_data, kris_data)
    assert "# Quarterly Board AI Risk Pack — Northwind (Q4 2026)" in md
    assert "**Overall RAG Posture:** **Green**" in md
    assert "No governance control violations were identified" in md
    assert "No remediation decisions required this quarter" in md


def test_kyverno_policy_yaml_structure_and_rules() -> None:
    policy_path = ROOT / "examples/kyverno/agent-workload-policy.yaml"
    doc = yaml.safe_load(policy_path.read_text(encoding="utf-8"))

    assert doc["apiVersion"] == "kyverno.io/v1"
    assert doc["kind"] == "ClusterPolicy"
    assert doc["metadata"]["name"] == "ai-agent-workload-guardrails"
    assert doc["spec"]["validationFailureAction"] == "Enforce"

    rules = {r["name"]: r for r in doc["spec"]["rules"]}
    expected_rules = {
        "require-ai-governance-labels",
        "require-run-as-non-root",
        "require-readonly-root-filesystem",
        "disallow-privilege-escalation",
        "drop-all-capabilities",
    }
    assert expected_rules.issubset(rules.keys())

    labels_pattern = rules["require-ai-governance-labels"]["validate"]["pattern"]["metadata"]["labels"]
    assert "ai-governance/tier" in labels_pattern
    assert "ai-governance/inventory-id" in labels_pattern

    ro_pattern = rules["require-readonly-root-filesystem"]["validate"]["pattern"]["spec"]["containers"][0]
    assert ro_pattern["securityContext"]["readOnlyRootFilesystem"] is True

    pe_pattern = rules["disallow-privilege-escalation"]["validate"]["pattern"]["spec"]["containers"][0]
    assert pe_pattern["securityContext"]["allowPrivilegeEscalation"] is False

    cap_pattern = rules["drop-all-capabilities"]["validate"]["pattern"]["spec"]["containers"][0]
    assert "ALL" in cap_pattern["securityContext"]["capabilities"]["drop"]


def test_cedar_policy_starter_covers_core_guardrails() -> None:
    cedar = (ROOT / "examples/cedar/agent_policy.cedar").read_text(encoding="utf-8")
    assert 'permit-readonly-default-scope' in cedar
    assert 'resource.accessMode == "read_only"' in cedar
    assert 'forbid-destructive-without-approval' in cedar
    assert 'resource.destructive == true' in cedar
    assert 'context.humanApprovalGranted == true' in cedar
    assert 'forbid-unapproved-mcp-namespace' in cedar
    assert 'context.approvedMcpNamespaces' in cedar
    assert 'forbid-shared-identity-or-passthrough' in cedar


def test_control_selector_contains_scoping_wizard_and_exports() -> None:
    html = (ROOT / "docs/control-selector.html").read_text(encoding="utf-8")
    assert "Risk-Tier &amp; EU AI Act Scoping Wizard" in html
    for elem_id in ("wiz-autonomy", "wiz-data", "wiz-mcp", "wiz-eu", "wiz-annex3", "wiz-customer"):
        assert f'id="{elem_id}"' in html
    for btn_id in ("btn-md", "btn-csv", "btn-json"):
        assert f'id="{btn_id}"' in html
    assert "High-Risk (Annex III)" in html
    assert "Limited Risk (Art. 50)" in html
    assert "Minimal Risk" in html
