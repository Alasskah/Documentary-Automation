"""Write a short, phone-friendly Markdown report for a job."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Union

from .verify import VerificationResult


def render_report(manifest: Dict[str, Any], verification: Optional[VerificationResult]) -> str:
    status = manifest.get("status", "unknown")
    lines = [
        f"## Phase 1 sample video - {manifest['job_id']}",
        "",
        f"**Result: {'PASS' if status == 'succeeded' else status.upper()}**",
        "",
    ]
    if verification is not None:
        lines += ["| Check | Result | Detail |", "|---|---|---|"]
        for check in verification.checks:
            lines.append(f"| {check.name} | {'pass' if check.passed else '**FAIL**'} | {check.detail} |")
        lines.append("")

    lines += ["### Steps", "", "| Step | Status | Seconds |", "|---|---|---|"]
    for step in manifest.get("steps", []):
        lines.append(f"| {step['name']} | {step['status']} | {step.get('seconds', '')} |")

    outputs = manifest.get("outputs", {})
    lines += [
        "",
        "### Details",
        "",
        f"- Subtitles burned into picture: {outputs.get('subtitles_burned_in', 'unknown')}",
        f"- Font used for pictures: {outputs.get('font', 'unknown')}",
        f"- Upload status: **{manifest['upload']['status']}** (nothing was published)",
        f"- Paid API calls: {manifest['costs']['paid_api_calls']}; "
        f"estimated cost: ${manifest['costs']['estimated_cost_usd']:.2f}",
        "",
        "### Tools",
        "",
    ]
    lines += [f"- {name}: {value}" for name, value in manifest.get("tools", {}).items()]
    lines += ["", "### Assets and licenses", ""]
    for asset in manifest.get("assets", []):
        lines.append(f"- **{asset.get('id')}**: {asset.get('origin')} - license: {asset.get('license')}")
    if manifest.get("errors"):
        lines += ["", "### Errors", ""]
        lines += [f"- {e['type']}: {e['message']}" for e in manifest["errors"]]
    lines.append("")
    return "\n".join(lines)


def write_report(
    job_dir: Union[str, Path], manifest: Dict[str, Any], verification: Optional[VerificationResult]
) -> Path:
    path = Path(job_dir) / "report.md"
    path.write_text(render_report(manifest, verification), encoding="utf-8")
    return path
