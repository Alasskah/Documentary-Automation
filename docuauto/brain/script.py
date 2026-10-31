"""Script stage: outline the story, then write it section by section.

Every beat (a paragraph of 1-3 spoken sentences) must list the claim IDs it
rests on. That tagging is what lets the fact-checker prove the script only
says what the research supports.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Sequence

from ..errors import BrainError
from .llm import LLMRunner
from .models import DISPUTED, SPECULATION, USABLE_LABELS, VERIFIED, Beat, Claim, Section, write_json
from .research import WORDS_PER_MINUTE
from .textutil import word_count

ROLES = ("hook", "context", "rising", "turn", "dispute", "theory", "conclusion")
WEIGHTS = {"hook": 1.0, "context": 2.0, "rising": 3.0, "turn": 3.0, "dispute": 2.5, "theory": 2.5, "conclusion": 1.5}
MIN_SECTIONS = 3
MAX_BEAT_WORDS = 90

NARRATOR_SYSTEM = """You are the writer-narrator of a prestige television documentary (the calm authority and curiosity of BBC or PBS at their best). You write to be HEARD.

VOICE
- Vary rhythm: mostly short and medium sentences; a long sentence only when it builds momentum.
- Concrete over abstract: use the names, places, objects and numbers in the supplied claims. NEVER invent details, quotes, dialogue, thoughts, weather, colours, smells or motives that are not in the claims.
- Build forward pull: plant a question early, keep it alive, pay it off. End sections on a turn or an unanswered question.
- Use natural spoken transitions that grow out of the story (for example "But the logbook told a different story."). Never use "In this video", "Let's dive in", "Buckle up", "Without further ado", "Join us", "delve", "tapestry", "a testament to", "little did they know".
- Let uncertainty be part of the drama: for disputed or speculative claims say WHO says what and that it is unproven. Never present speculation as fact.
- No moralising, no encyclopedia lists, no repeated sentence openings, no sign-off or calls to action."""

STYLE_GUIDES = {
    "history": "Tone: grounded and humane. Anchor events in time and place; show how ordinary people met extraordinary pressure.",
    "mystery": "Tone: measured suspense. Lay out the puzzle, the evidence, the dead ends and the competing theories; withhold nothing that is known, but pace the revelations.",
    "true-story": "Tone: intimate and character-led. Follow the people; let stakes and choices drive the pace.",
    "nature": "Tone: awe and precision. Make the natural world vivid using only the supplied facts; let scale and consequence create wonder.",
}


def direction(notes: str) -> str:
    """The owner's optional steer for a rewrite. It can change emphasis, never the factual rules."""
    notes = " ".join(notes.split())[:500]
    if not notes:
        return ""
    return (f"OWNER'S DIRECTION (follow it for tone, emphasis and structure, but it never overrides the "
            f"rules about using only the supplied claims): {notes}\n\n")


def claims_block(claims: Sequence[Claim]) -> str:
    lines = []
    for c in claims:
        tag = c.label + (", single-source" if c.single_source else "")
        lines.append(f"{c.id} [{tag}; {c.role}] {c.text}")
        if c.label == DISPUTED:
            for a in c.accounts:
                if a.get("verified"):
                    lines.append(f"    - account ({a['source_id']}): {a['summary']}")
    return "\n".join(lines)


# ------------------------------------------------------------------ outline
def build_outline_prompt(topic: str, style: str, total_words: int, claims: Sequence[Claim], notes: str = "") -> str:
    has_disputes = any(c.label == DISPUTED for c in claims)
    has_theories = any(c.label == SPECULATION for c in claims)
    return (
        "[TASK:outline]\n"
        f"Topic: {topic}\nStyle: {style}. {STYLE_GUIDES[style]}\n"
        f"Target length: about {total_words} spoken words (about {round(total_words / WORDS_PER_MINUTE)} minutes).\n\n"
        "AVAILABLE CLAIMS (the ONLY material you may build the story from):\n" + claims_block(claims) + "\n\n"
        "Design the documentary's structure. Rules:\n"
        '1. The FIRST section has role "hook": a cold open that starts inside the most gripping moment the claims '
        "support and poses the central question within its first lines. No greeting, no title announcement.\n"
        f'2. The LAST section has role "conclusion": it calls back to the hook and lands the central question '
        "honestly, including what remains unknown.\n"
        f'3. Middle sections use roles from: context, rising, turn{", dispute" if has_disputes else ""}'
        f'{", theory" if has_theories else ""}. Escalate tension; place at least one turn or reveal.\n'
        + ('4. Give disputed claims their own section(s) with role "dispute".\n' if has_disputes else "")
        + ('5. Give speculative claims a "theory" section, clearly framed as unproven.\n' if has_theories else "")
        + "6. Plan 5-9 sections for a 10-15 minute film (3-4 for a short one). Assign each section the claim_ids it "
        "will use; use each verified claim at most once across sections when possible.\n"
        '7. For each section give a "purpose" (what the viewer learns) and a "tension" (the question or turn it '
        "leaves open).\n\n"
        "Return ONLY JSON:\n"
        '{"title":"...","logline":"one sentence","sections":[{"name":"Cold Open","role":"hook","purpose":"...",'
        '"tension":"...","claim_ids":["C1","C2"]}]}'
    )


def make_outline_validator(valid_ids: set):
    def validate(data) -> None:
        if not isinstance(data, dict) or not str(data.get("title", "")).strip():
            raise BrainError('Expected an object with a "title".')
        sections = data.get("sections")
        if not isinstance(sections, list) or len(sections) < MIN_SECTIONS:
            raise BrainError(f"Need at least {MIN_SECTIONS} sections.")
        for i, s in enumerate(sections, 1):
            if not isinstance(s, dict) or s.get("role") not in ROLES:
                raise BrainError(f"Section {i} role must be one of: {', '.join(ROLES)}.")
            for key in ("name", "purpose", "tension"):
                if not str(s.get(key, "")).strip():
                    raise BrainError(f'Section {i} is missing "{key}".')
            ids = s.get("claim_ids")
            if not isinstance(ids, list) or not ids:
                raise BrainError(f"Section {i} must list claim_ids.")
            unknown = [x for x in ids if x not in valid_ids]
            if unknown:
                raise BrainError(f"Section {i} uses claim ids that do not exist or are rejected: {unknown}.")
        if sections[0]["role"] != "hook":
            raise BrainError('The first section must have role "hook".')
        if sections[-1]["role"] != "conclusion":
            raise BrainError('The last section must have role "conclusion".')
    return validate


def allocate_words(roles: Sequence[str], total: int) -> List[int]:
    weights = [WEIGHTS[r] for r in roles]
    scale = total / sum(weights)
    return [max(40, round(w * scale)) for w in weights]


# ------------------------------------------------------------------ sections
def build_section_prompt(topic: str, style: str, sec: Section, claims: Dict[str, Claim], previous_tail: str,
                         next_hint: str, index: int, count: int, notes: str = "") -> str:
    role_rules = {
        "hook": "COLD OPEN. Start mid-moment. Pose the central question within the first two beats. No greeting.",
        "conclusion": "CLOSE. Call back to the opening image or question, state honestly what is known and unknown, "
                      "end on a resonant final line (not a summary list, not a sign-off).",
    }.get(sec.role, "Advance the story; keep tension alive; hand off naturally to what comes next.")
    return (
        "[TASK:write_section]\n"
        f"Documentary: {topic}  |  Style: {style}. {STYLE_GUIDES[style]}\n"
        f"Section {index} of {count}: \"{sec.name}\" (role: {sec.role})\n"
        f"Purpose: {sec.purpose}\nTension to leave open: {sec.tension}\n"
        f"Target length: about {sec.target_words} words in total.\n"
        f"{role_rules}\n"
        + (f"The previous section ended with: \"{previous_tail}\"\n" if previous_tail else "")
        + (f"The next section is: {next_hint}. End by pulling the viewer toward it.\n" if next_hint else "")
        + "\nCLAIMS YOU MAY USE (the ONLY facts allowed):\n" + claims_block([claims[i] for i in sec.claim_ids]) + "\n\n"
        + direction(notes) +
        "RULES\n"
        f"- Write beats: each beat is 1-3 spoken sentences (at most {MAX_BEAT_WORDS} words).\n"
        '- Every beat lists in "claim_ids" the claim(s) it draws on. Use ONLY the claim ids above.\n'
        "- Every number, year and name must come from the cited claims. Do not add any other specifics.\n"
        "- Claims tagged speculation MUST be worded as unproven (may, might, some believe, no one knows...). "
        "Claims tagged disputed MUST show that accounts conflict, saying who says what.\n"
        '- Do not put words in quotation marks unless they are an exact quote from a cited claim.\n'
        '- A beat with no claim must have kind "transition": at most 22 words, no numbers, no new facts.\n\n'
        "Return ONLY JSON:\n"
        '{"beats":[{"text":"...","claim_ids":["C1"],"kind":"narration"}]}'
    )


def make_section_validator(allowed: set):
    def validate(data) -> None:
        beats = data.get("beats") if isinstance(data, dict) else None
        if not isinstance(beats, list) or not beats:
            raise BrainError('Expected {"beats": [...]} with at least one beat.')
        for i, b in enumerate(beats, 1):
            text = str(b.get("text", "")).strip() if isinstance(b, dict) else ""
            if not text:
                raise BrainError(f"Beat {i} has no text.")
            if word_count(text) > MAX_BEAT_WORDS:
                raise BrainError(f"Beat {i} is longer than {MAX_BEAT_WORDS} words; split it.")
            ids = b.get("claim_ids", [])
            if not isinstance(ids, list):
                raise BrainError(f"Beat {i}: claim_ids must be a list.")
            bad = [x for x in ids if x not in allowed]
            if bad:
                raise BrainError(f"Beat {i} cites claims not assigned to this section: {bad}.")
            if b.get("kind", "narration") not in ("narration", "transition"):
                raise BrainError(f'Beat {i}: kind must be "narration" or "transition".')
    return validate


# ------------------------------------------------------------------ render
def render_script_md(script: dict) -> str:
    L = [f"# {script['title']}", "", f"*{script['logline']}*", "",
         f"**Style:** {script['style']} | **Words:** {script['words']} | "
         f"**Estimated narration time:** {script['est_minutes']:.1f} min at {WORDS_PER_MINUTE} words/min", "",
         "> Tags like [C3] show which research claims each paragraph rests on. "
         "Read research/report.md for the evidence behind each claim.", ""]
    for sec in script["sections"]:
        L += [f"## {sec['name']}  *({sec['role']})*", ""]
        for beat in sec["beats"]:
            tag = f" *[{', '.join(beat['claim_ids'])}]*" if beat["claim_ids"] else " *[transition]*"
            L += [f"{beat['text']}{tag}", ""]
    return "\n".join(L)


# ------------------------------------------------------------------ stage
def run_script(job, llm: LLMRunner, claims: Sequence[Claim], attempt: int = 0, notes: str = "") -> dict:
    req = job.manifest.data["request"]
    topic, style, minutes = req["topic"], req["style"], req["target_minutes"]
    usable = [c for c in claims if c.label in USABLE_LABELS]
    by_id = {c.id: c for c in usable}
    total_words = minutes * WORDS_PER_MINUTE
    salt = f"attempt{attempt}"

    outline = llm.ask_json("outline", build_outline_prompt(topic, style, total_words, usable, notes),
                           make_outline_validator(set(by_id)), system=NARRATOR_SYSTEM, salt=salt)
    roles = [s["role"] for s in outline["sections"]]
    targets = allocate_words(roles, total_words)
    sections = [Section(name=s["name"].strip(), role=s["role"], purpose=s["purpose"].strip(),
                        tension=s["tension"].strip(), target_words=t, claim_ids=list(dict.fromkeys(s["claim_ids"])))
                for s, t in zip(outline["sections"], targets)]

    beat_number, tail = 0, ""
    for index, sec in enumerate(sections, 1):
        nxt = sections[index] if index < len(sections) else None
        prompt = build_section_prompt(topic, style, sec, by_id, tail,
                                      f'"{nxt.name}" ({nxt.purpose})' if nxt else "", index, len(sections), notes)
        data = llm.ask_json(f"section{index}", prompt, make_section_validator(set(sec.claim_ids)),
                            system=NARRATOR_SYSTEM, salt=salt)
        for b in data["beats"]:
            beat_number += 1
            ids = list(dict.fromkeys(b.get("claim_ids", [])))
            kind = b.get("kind", "narration")
            sec.beats.append(Beat(id=f"B{beat_number}", text=" ".join(str(b["text"]).split()), claim_ids=ids, kind=kind))
        tail = sec.beats[-1].text

    words = sum(word_count(b.text) for s in sections for b in s.beats)
    script = {"title": str(outline["title"]).strip(), "logline": str(outline.get("logline", "")).strip(),
              "topic": topic, "style": style, "target_words": total_words, "words": words,
              "est_minutes": words / WORDS_PER_MINUTE, "attempt": attempt,
              "sections": [s.to_dict() for s in sections]}
    out = Path(job.dir) / "script"
    write_json(out / "script.json", script)
    (out / "script.md").write_text(render_script_md(script), encoding="utf-8")
    return script
