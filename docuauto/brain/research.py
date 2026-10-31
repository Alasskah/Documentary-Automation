"""Research stage: fetch real sources, extract claims, VERIFY quotes, label, report.

The AI never browses and never uses its own memory as evidence. It only reads
the source text we fetched and must quote it. Our code then checks each quote
exists in the saved source. Claims that cannot be verified are rejected.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from ..errors import BrainError
from ..providers.base import SourceDoc, SourceProvider
from .llm import LLMRunner
from .models import (DISPUTED, REJECTED, SPECULATION, VERIFIED, Claim, Evidence, Source, load_claims,
                     read_json, write_json)
from .textutil import MAX_QUOTE_CHARS, normalize, quote_in_text

WORDS_PER_MINUTE = 150
MAX_PROMPT_SOURCE_CHARS = 90_000
LABELS = (VERIFIED, DISPUTED, SPECULATION)
ROLES = ("setup", "context", "event", "turning_point", "outcome", "mystery", "theory")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def min_verified_needed(target_minutes: int) -> int:
    """Enough solid material that we are not tempted to pad: about one claim per 120 spoken words."""
    return max(4, round(target_minutes * WORDS_PER_MINUTE / 120))


# ---------------------------------------------------------------- sources
def gather_sources(job_dir: Path, providers: Sequence[SourceProvider], topic: str, limit: int = 3) -> List[Source]:
    """Fetch documents, save each as research/sources/S#.txt, keep IDs stable across re-runs."""
    research = Path(job_dir) / "research"
    index_path = research / "sources.json"
    existing: List[Source] = [Source(**s) for s in read_json(index_path)] if index_path.is_file() else []
    by_key = {(s.url or s.title): s for s in existing}
    next_number = max([int(s.id[1:]) for s in existing] or [0]) + 1
    (research / "sources").mkdir(parents=True, exist_ok=True)

    for provider in providers:
        for doc in provider.find(topic, limit=limit):
            key = doc.url or doc.title
            digest = hashlib.sha256(doc.text.encode("utf-8")).hexdigest()
            known = by_key.get(key)
            if known and known.sha256 == digest:
                continue
            sid = known.id if known else f"S{next_number}"
            if not known:
                next_number += 1
            rel = f"sources/{sid}.txt"
            (research / rel).write_text(doc.text, encoding="utf-8")
            by_key[key] = Source(id=sid, title=doc.title, url=doc.url, provider=doc.provider, kind=doc.kind,
                                 retrieved_at=_now(), license_note=doc.license_note, sha256=digest,
                                 chars=len(doc.text), file=rel)
    sources = sorted(by_key.values(), key=lambda s: int(s.id[1:]))
    write_json(index_path, [s.to_dict() for s in sources])
    return sources


def load_source_texts(job_dir: Path, sources: Sequence[Source]) -> Dict[str, str]:
    return {s.id: (Path(job_dir) / "research" / s.file).read_text(encoding="utf-8") for s in sources}


# ---------------------------------------------------------------- prompt
EXTRACT_SYSTEM = (
    "You are a meticulous research analyst preparing a factual documentary. You work ONLY from the source "
    "text you are given. You never add facts from your own memory, and you never guess."
)


def build_extract_prompt(topic: str, sources: Sequence[Source], texts: Dict[str, str], wanted: int) -> str:
    per_source = max(2_000, MAX_PROMPT_SOURCE_CHARS // max(1, len(sources)))
    blocks = []
    for s in sources:
        blocks.append(f"=== {s.id}: {s.title} ({s.url or 'no URL'}) [{s.kind}] ===\n{texts[s.id][:per_source]}")
    return (
        "[TASK:extract_claims]\n"
        f"Documentary topic: {topic}\n\n"
        "SOURCES:\n" + "\n\n".join(blocks) + "\n\n"
        "INSTRUCTIONS\n"
        "1. Extract the claims a documentary on this topic needs. EVERY claim must be stated in the sources above. "
        "If you know something that is not in the sources, leave it out.\n"
        "2. Give each claim 1-2 evidence quotes copied VERBATIM, character for character, from the source text "
        f"(between 12 and {MAX_QUOTE_CHARS} characters each), with the source_id. Never paraphrase inside a quote.\n"
        "3. label each claim:\n"
        '   - "verified": a source states it as established fact.\n'
        '   - "disputed": accounts conflict. Put at least 2 conflicting accounts in "accounts", each with a '
        'short "summary", its "source_id" and a verbatim "quote". Leave "evidence" empty.\n'
        '   - "speculation": a theory, hypothesis, rumour, or "may/might/possibly" statement. The quote must show '
        "that it is uncertain.\n"
        "4. Prefer concrete, checkable, story-driving claims: who, what, when, where, numbers, turning points, "
        "unanswered questions, competing explanations. Each claim = ONE idea, one sentence.\n"
        f'5. "role" is one of: {", ".join(ROLES)}.\n'
        f"6. Aim for about {wanted} claims. Quality over quantity; fewer is fine if the sources are thin.\n\n"
        "Return ONLY JSON in exactly this shape:\n"
        '{"claims":[{"text":"...","label":"verified","role":"event",'
        '"evidence":[{"source_id":"S1","quote":"..."}],"accounts":[]}]}'
    )


def validate_extract(data) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("claims"), list) or not data["claims"]:
        raise BrainError('Expected a JSON object with a non-empty "claims" list.')
    for i, c in enumerate(data["claims"], 1):
        if not isinstance(c, dict) or not str(c.get("text", "")).strip():
            raise BrainError(f"Claim {i} has no text.")
        if c.get("label") not in LABELS:
            raise BrainError(f'Claim {i} has label {c.get("label")!r}; it must be one of {", ".join(LABELS)}.')
        for key in ("evidence", "accounts"):
            items = c.get(key, [])
            if not isinstance(items, list):
                raise BrainError(f'Claim {i}: "{key}" must be a list.')
            for item in items:
                if not isinstance(item, dict) or "source_id" not in item or "quote" not in item:
                    raise BrainError(f'Claim {i}: each item in "{key}" needs "source_id" and "quote".')


# ---------------------------------------------------------------- verification
def _check_quote(source_id: str, quote: str, texts: Dict[str, str]) -> bool:
    text = texts.get(str(source_id))
    quote = str(quote)
    return bool(text) and len(quote) <= MAX_QUOTE_CHARS and quote_in_text(quote, text)


def verify_claims(raw_claims: Sequence[dict], texts: Dict[str, str]) -> List[Claim]:
    """Turn the AI's claims into labelled, evidence-checked claims. This is the trust boundary."""
    claims: List[Claim] = []
    seen = set()
    for number, raw in enumerate(raw_claims, 1):
        text = " ".join(str(raw["text"]).split())
        norm = normalize(text)
        evidence = [Evidence(str(e["source_id"]), str(e["quote"]),
                             _check_quote(e["source_id"], e["quote"], texts)) for e in raw.get("evidence", [])]
        accounts = [{"summary": str(a.get("summary", "")), "source_id": str(a["source_id"]), "quote": str(a["quote"]),
                     "verified": _check_quote(a["source_id"], a["quote"], texts)} for a in raw.get("accounts", [])]
        model_label = raw["label"]
        role = raw.get("role") if raw.get("role") in ROLES else "context"
        label, note = model_label, ""
        good_evidence = [e for e in evidence if e.verified]
        good_accounts = [a for a in accounts if a["verified"]]

        if norm in seen:
            label, note = REJECTED, "Duplicate of an earlier claim."
        elif model_label == DISPUTED:
            if len(good_accounts) >= 2:
                label = DISPUTED
            elif len(good_accounts) == 1:
                label, note = SPECULATION, "Only one of the conflicting accounts could be verified in the sources."
            else:
                label, note = REJECTED, "None of the quoted accounts could be found verbatim in the sources."
        else:   # verified or speculation: both need at least one real quote
            if not good_evidence:
                label, note = REJECTED, "No quote could be found verbatim in the sources, so it is not trusted."
        seen.add(norm)
        single = label == VERIFIED and len({e.source_id for e in good_evidence}) == 1
        claims.append(Claim(id=f"C{number}", text=text, label=label, role=role, evidence=evidence,
                            accounts=accounts, single_source=single, model_label=model_label, note=note))
    return claims


# ---------------------------------------------------------------- report
def render_report(topic: str, sources: Sequence[Source], claims: Sequence[Claim], needed: int) -> str:
    by_label = {k: [c for c in claims if c.label == k] for k in (VERIFIED, DISPUTED, SPECULATION, REJECTED)}
    src = {s.id: s for s in sources}

    def cite(sid: str) -> str:
        s = src.get(sid)
        return f"[{sid}]({s.url})" if s and s.url else f"[{sid}]"

    L = [f"# Research report: {topic}", "",
         f"**Verified:** {len(by_label[VERIFIED])} (need at least {needed}) | "
         f"**Disputed:** {len(by_label[DISPUTED])} | **Speculation:** {len(by_label[SPECULATION])} | "
         f"**Rejected:** {len(by_label[REJECTED])}", "",
         "> **How to read this.** \"Verified\" means the AI's supporting quote was found word for word in the saved "
         "source text. It does NOT prove the source is right or that the quote means exactly what the claim says. "
         "Wikipedia is a starting point, not a final authority: confirm anything important elsewhere.", "",
         "## Sources", "", "| ID | Title | Type | Provider | Retrieved | License note |", "|---|---|---|---|---|---|"]
    for s in sources:
        title = f"[{s.title}]({s.url})" if s.url else s.title
        L.append(f"| {s.id} | {title} | {s.kind} | {s.provider} | {s.retrieved_at[:10]} | {s.license_note} |")

    L += ["", "## Verified facts", ""]
    for c in by_label[VERIFIED]:
        flag = " *(single source)*" if c.single_source else ""
        L.append(f"- **{c.id}** ({c.role}){flag}: {c.text}")
        for e in c.evidence:
            if e.verified:
                L.append(f"  - {cite(e.source_id)}: \"{e.quote}\"")
    L += ["", "## Disputed claims (accounts conflict)", ""]
    for c in by_label[DISPUTED]:
        L.append(f"- **{c.id}**: {c.text}")
        for a in c.accounts:
            mark = "" if a["verified"] else " *(quote not verified)*"
            L.append(f"  - {a['summary']} ({cite(a['source_id'])}: \"{a['quote']}\"){mark}")
    L += ["", "## Speculation (must be worded as speculation)", ""]
    for c in by_label[SPECULATION]:
        extra = f" *({c.note})*" if c.note else ""
        L.append(f"- **{c.id}**: {c.text}{extra}")
        for e in c.evidence:
            if e.verified:
                L.append(f"  - {cite(e.source_id)}: \"{e.quote}\"")
    L += ["", "## Rejected (never used in the script)", ""]
    for c in by_label[REJECTED]:
        L.append(f"- **{c.id}**: {c.text} - *{c.note}*")
    L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------- stage
def run_research(job, llm: LLMRunner, providers: Sequence[SourceProvider]) -> Tuple[List[Claim], int]:
    """Research stage. Writes research/sources.json, claims.json, report.md. Raises BrainError if too thin."""
    req = job.manifest.data["request"]
    topic, minutes = req["topic"], req["target_minutes"]
    sources = gather_sources(job.dir, providers, topic)
    if not sources:
        raise BrainError(
            "No source material was found. Add text files to the job's inputs/ folder (first lines "
            "'TITLE: ...' and 'URL: ...', then the text), or check the topic spelling, then run research again.")
    texts = load_source_texts(job.dir, sources)
    wanted = min(60, max(15, minutes * 3))
    data = llm.ask_json("extract_claims", build_extract_prompt(topic, sources, texts, wanted), validate_extract,
                        system=EXTRACT_SYSTEM, max_output_tokens=16384, temperature=0.2)
    claims = verify_claims(data["claims"], texts)
    needed = min_verified_needed(minutes)
    write_json(Path(job.dir) / "research" / "claims.json", {
        "topic": topic, "generated_at": _now(), "claims": [c.to_dict() for c in claims]})
    (Path(job.dir) / "research" / "report.md").write_text(render_report(topic, sources, claims, needed),
                                                         encoding="utf-8")
    verified = sum(1 for c in claims if c.label == VERIFIED)
    if verified < needed:
        raise BrainError(
            f"Only {verified} verified claims were found; a ~{minutes}-minute documentary needs at least {needed}. "
            f"Rather than pad the script, the job is paused. Read research/report.md, add more source text to "
            f"inputs/, and run research again.")
    return claims, needed
