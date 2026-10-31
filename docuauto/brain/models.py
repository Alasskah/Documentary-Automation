"""Data records saved in each job folder (plain JSON, readable on a phone)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Union

VERIFIED, DISPUTED, SPECULATION, REJECTED = "verified", "disputed", "speculation", "rejected"
USABLE_LABELS = (VERIFIED, DISPUTED, SPECULATION)


def write_json(path: Union[str, Path], data: Any) -> None:
    """Atomic write: a half-written file can never replace a good one."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, target)


def read_json(path: Union[str, Path]) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


@dataclass
class Source:
    id: str
    title: str
    url: str
    provider: str
    kind: str
    retrieved_at: str
    license_note: str
    sha256: str
    chars: int
    file: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Evidence:
    source_id: str
    quote: str
    verified: bool = False


@dataclass
class Claim:
    id: str
    text: str
    label: str                       # verified | disputed | speculation | rejected
    role: str = "context"
    evidence: List[Evidence] = field(default_factory=list)
    accounts: List[Dict[str, Any]] = field(default_factory=list)   # for disputed claims
    single_source: bool = False
    model_label: str = ""
    note: str = ""

    def to_dict(self) -> dict:
        data = asdict(self)
        return data

    @staticmethod
    def from_dict(d: dict) -> "Claim":
        return Claim(
            id=d["id"], text=d["text"], label=d["label"], role=d.get("role", "context"),
            evidence=[Evidence(**e) for e in d.get("evidence", [])],
            accounts=list(d.get("accounts", [])), single_source=d.get("single_source", False),
            model_label=d.get("model_label", ""), note=d.get("note", ""))

    def all_quotes(self) -> List[str]:
        return [e.quote for e in self.evidence if e.verified] + \
               [a.get("quote", "") for a in self.accounts if a.get("verified")]

    def reference_text(self) -> str:
        """Everything a script sentence citing this claim may legitimately draw on."""
        parts = [self.text] + self.all_quotes() + [a.get("summary", "") for a in self.accounts]
        return " ".join(parts)


@dataclass
class Beat:
    id: str
    text: str
    claim_ids: List[str]
    kind: str = "narration"          # narration | transition

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Section:
    name: str
    role: str
    purpose: str
    tension: str
    target_words: int
    claim_ids: List[str]
    beats: List[Beat] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["beats"] = [b.to_dict() for b in self.beats]
        return d


def load_claims(job_dir: Union[str, Path]) -> List[Claim]:
    path = Path(job_dir) / "research" / "claims.json"
    return [Claim.from_dict(c) for c in read_json(path)["claims"]]
