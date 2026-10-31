"""Fact-check stage, in two layers.

Layer 1 (mechanical, trustworthy): code checks the script against the verified research:
  every cited claim exists and is not rejected, numbers/years come from cited claims, quoted words are real
  quotes, speculation is hedged, disputes show both sides, length is on target. Any failure BLOCKS approval.
Layer 2 (AI review, advisory): a second AI pass flags beats that seem to embellish or overreach. Its notes are
  warnings for a human, never proof. If the free allowance is used up this layer is skipped, not faked.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Sequence

from ..errors import BrainError, QuotaExceeded
from .llm import LLMRunner
from .models import DISPUTED, REJECTED, SPECULATION, VERIFIED, Claim, read_json, write_json
from .research import WORDS_PER_MINUTE
from .textutil import (CONTRAST_RE, HEDGE_RE, find_cliches, normalize, number_words_in, numbers_in, quote_in_text,
                       quoted_passages, word_count)

LENGTH_ERROR_RATIO = 0.25
LENGTH_WARN_RATIO = 0.10
MAX_TRANSITION_WORDS = 22
MAX_TRANSITION_SHARE = 0.20


def _issue(severity: str, code: str, message: str, beat_id: str = "") -> dict:
    return {"severity": severity, "code": code, "beat": beat_id, "message": message}


def mechanical_checks(script: dict, claims: Sequence[Claim], source_providers: Sequence[str] = ()) -> List[dict]:
    by_id: Dict[str, Claim] = {c.id: c for c in claims}
    issues: List[dict] = []
    beats = [b for s in script["sections"] for b in s["beats"]]
    sections = script["sections"]

    if not sections or sections[0]["role"] != "hook" or sections[-1]["role"] != "conclusion":
        issues.append(_issue("error", "STRUCTURE", "Script must start with a hook and end with a conclusion."))

    cited_by: Dict[str, List[dict]] = {}
    transition_words = 0
    total_words = 0
    for b in beats:
        words = word_count(b["text"])
        total_words += words
        ids = b.get("claim_ids", [])
        refs = []
        for cid in ids:
            c = by_id.get(cid)
            if c is None:
                issues.append(_issue("error", "UNKNOWN_CLAIM", f"Cites {cid}, which does not exist.", b["id"]))
            elif c.label == REJECTED:
                issues.append(_issue("error", "REJECTED_CLAIM", f"Cites {cid}, which was rejected in research.", b["id"]))
            else:
                refs.append(c)
                cited_by.setdefault(cid, []).append(b)

        if not ids:
            transition_words += words
            if b.get("kind") != "transition":
                issues.append(_issue("error", "NO_CLAIM", "A narration beat cites no claim, so nothing supports it.", b["id"]))
            elif numbers_in(b["text"]) or any(number_words_in(b["text"])) or words > MAX_TRANSITION_WORDS:
                issues.append(_issue("error", "BAD_TRANSITION",
                                     f"A transition must be at most {MAX_TRANSITION_WORDS} words with no numbers.", b["id"]))
            continue

        allowed_numbers = set()
        reference = " ".join(c.reference_text() for c in refs)
        for c in refs:
            ref_text = c.reference_text()
            big, little = number_words_in(ref_text)
            allowed_numbers |= numbers_in(ref_text) | big | little   # "19" and "nineteen" are the same fact
        beat_big, beat_small = number_words_in(b["text"])
        stray = sorted((numbers_in(b["text"]) | beat_big) - allowed_numbers, key=float)
        if stray:
            issues.append(_issue("error", "NUMBER_NOT_IN_CLAIMS",
                                 f"Number(s) {stray} do not appear in the cited claims.", b["id"]))
        stray_small = sorted(beat_small - allowed_numbers, key=float)
        if stray_small:
            issues.append(_issue("warning", "SMALL_NUMBER_NOT_IN_CLAIMS",
                                 f"Small count(s) {stray_small} (spelled out) are not in the cited claims; "
                                 f"check they are not an invented detail.", b["id"]))
        for passage in quoted_passages(b["text"]):
            if not quote_in_text(passage, reference):
                issues.append(_issue("error", "INVENTED_QUOTE",
                                     f'Words in quotation marks are not a real quote from the cited claims: "{passage[:60]}"',
                                     b["id"]))
        if any(c.label == SPECULATION for c in refs) and not HEDGE_RE.search(b["text"]):
            issues.append(_issue("error", "UNHEDGED_SPECULATION",
                                 "Cites speculation but is not worded as unproven (needs words like may, might, some believe).",
                                 b["id"]))

    for cid, cited in cited_by.items():
        c = by_id[cid]
        if c.label == DISPUTED and not any(CONTRAST_RE.search(b["text"]) for b in cited):
            issues.append(_issue("error", "ONE_SIDED_DISPUTE",
                                 f"{cid} is disputed but no paragraph citing it shows the accounts conflict.", cited[0]["id"]))
        if c.label == VERIFIED and c.single_source:
            issues.append(_issue("warning", "SINGLE_SOURCE",
                                 f"{cid} rests on a single source; consider confirming it elsewhere.", cited[0]["id"]))

    target = script["target_words"]
    if target:
        ratio = abs(total_words - target) / target
        msg = f"Script is {total_words} words; the target is about {target} (about {target / WORDS_PER_MINUTE:.0f} min)."
        if ratio > LENGTH_ERROR_RATIO:
            issues.append(_issue("error", "LENGTH", msg))
        elif ratio > LENGTH_WARN_RATIO:
            issues.append(_issue("warning", "LENGTH", msg))
    if total_words and transition_words / total_words > MAX_TRANSITION_SHARE:
        issues.append(_issue("warning", "TRANSITION_SHARE", "More than 20% of the script is unsourced transitions."))
    for b in beats:
        found = find_cliches(b["text"])
        if found:
            issues.append(_issue("warning", "CLICHE", f"Stock phrase(s) to rewrite: {found}.", b["id"]))
    verified_ids = [c.id for c in claims if c.label == VERIFIED]
    unused = [cid for cid in verified_ids if cid not in cited_by]
    if verified_ids and len(unused) / len(verified_ids) > 0.5:
        issues.append(_issue("warning", "UNUSED_FACTS",
                             f"{len(unused)} of {len(verified_ids)} verified claims are unused; the story may be thin."))
    if source_providers and len(set(source_providers)) == 1:
        issues.append(_issue("warning", "ONE_SOURCE_PROVIDER",
                             f"All sources come from one provider ({source_providers[0]}). Add independent sources if you can."))
    return issues


# ------------------------------------------------------------------ AI review
def build_review_prompt(script: dict, claims: Sequence[Claim]) -> str:
    used = {cid for s in script["sections"] for b in s["beats"] for cid in b["claim_ids"]}
    claim_lines = []
    for c in claims:
        if c.id in used:
            quote = (c.all_quotes() or [""])[0][:300]
            claim_lines.append(f'{c.id} [{c.label}] {c.text}\n    quote: "{quote}"')
    beat_lines = [f'{b["id"]} cites {b["claim_ids"]}: {b["text"]}' for s in script["sections"] for b in s["beats"]]
    return (
        "[TASK:review_script]\n"
        "You are a sceptical fact-checker. Using ONLY the claims and quotes below, find problems.\n"
        "1. For each claim, does its quote really support the claim as worded? Flag only claims whose quote "
        "supports it only PARTIALLY or NOT AT ALL.\n"
        "2. For each script beat, does it say anything beyond its cited claims (embellishment, added detail, "
        "stronger certainty, invented cause or motive)? Flag only beats that do.\n\n"
        "CLAIMS:\n" + "\n".join(claim_lines) + "\n\nBEATS:\n" + "\n".join(beat_lines) + "\n\n"
        "Return ONLY JSON listing problems (an empty list if none):\n"
        '{"issues":[{"kind":"claim","id":"C3","verdict":"partial","note":"why"},'
        '{"kind":"beat","id":"B7","verdict":"embellished","note":"why"}]}'
    )


def _validate_review(data) -> None:
    items = data.get("issues") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise BrainError('Expected {"issues": [...]}.')
    for it in items:
        if not isinstance(it, dict) or it.get("kind") not in ("claim", "beat") or not it.get("id"):
            raise BrainError('Each issue needs "kind" (claim or beat), "id", "verdict" and "note".')


def ai_review(llm: LLMRunner, script: dict, claims: Sequence[Claim], attempt: int) -> dict:
    try:
        data = llm.ask_json("review_script", build_review_prompt(script, claims), _validate_review,
                            salt=f"attempt{attempt}", temperature=0.2)
    except QuotaExceeded as exc:
        return {"status": "skipped", "reason": "free allowance used up: " + str(exc), "issues": []}
    except BrainError as exc:
        return {"status": "skipped", "reason": str(exc), "issues": []}
    return {"status": "done", "reason": "", "issues": data["issues"]}


# ------------------------------------------------------------------ report
def render_factcheck_md(result: dict) -> str:
    errors = [i for i in result["issues"] if i["severity"] == "error"]
    warnings = [i for i in result["issues"] if i["severity"] == "warning"]
    L = [f"# Fact-check: {result['status'].upper()}", "",
         f"**Errors (block approval):** {len(errors)} | **Warnings:** {len(warnings)} | "
         f"**AI review:** {result['ai_review']['status']}", "",
         "> The mechanical checks are reliable but narrow: they verify citations, numbers, quotes, hedging and "
         "balance, not whether a source is correct. The AI review is advisory only. A human read of the script "
         "and research report is still the final check.", ""]
    if result["ai_review"]["status"] == "skipped":
        L += [f"*AI review skipped: {result['ai_review']['reason']}*", ""]
    for title, items in (("Errors", errors), ("Warnings", warnings)):
        L += [f"## {title}", ""]
        L += [f"- `{i['code']}` {('(' + i['beat'] + ') ') if i['beat'] else ''}{i['message']}" for i in items] or ["None."]
        L.append("")
    review = result["ai_review"]["issues"]
    if review:
        L += ["## AI reviewer's concerns (advisory)", ""]
        L += [f"- {i['kind']} {i['id']} - {i.get('verdict', '?')}: {i.get('note', '')}" for i in review]
        L.append("")
    return "\n".join(L)


# ------------------------------------------------------------------ stage
def run_factcheck(job, llm: LLMRunner, claims: Sequence[Claim], attempt: int = 0, use_ai: bool = True) -> dict:
    script = read_json(Path(job.dir) / "script" / "script.json")
    providers = []
    sources_file = Path(job.dir) / "research" / "sources.json"
    if sources_file.is_file():
        providers = [s["provider"] for s in read_json(sources_file)]
    issues = mechanical_checks(script, claims, providers)
    review = ai_review(llm, script, claims, attempt) if use_ai else {
        "status": "skipped", "reason": "not requested", "issues": []}
    for it in review["issues"]:
        issues.append(_issue("warning", "AI_REVIEW", f"{it['kind']} {it['id']} ({it.get('verdict', '?')}): "
                                                    f"{it.get('note', '')}", it["id"] if it["kind"] == "beat" else ""))
    errors = [i for i in issues if i["severity"] == "error"]
    result = {"status": "failed" if errors else "passed", "issues": issues, "ai_review": review,
              "stats": {"errors": len(errors), "warnings": len(issues) - len(errors), "words": script["words"]}}
    out = Path(job.dir) / "script"
    write_json(out / "factcheck.json", result)
    (out / "factcheck.md").write_text(render_factcheck_md(result), encoding="utf-8")
    if errors:
        top = "; ".join(f"{i['code']}{('@' + i['beat']) if i['beat'] else ''}" for i in errors[:6])
        raise BrainError(f"Fact-check FAILED with {len(errors)} error(s): {top}. See script/factcheck.md. "
                         f"Run 'script --rewrite' to write a fresh draft.")
    return result
