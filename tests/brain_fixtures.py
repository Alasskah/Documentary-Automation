"""Shared fake material for brain tests. The story is FICTIONAL on purpose, so no real fact is ever invented."""
import json

from docuauto.providers.base import (CostClass, Kind, LLMProvider, LLMResult, ProviderInfo, SourceDoc,
                                     SourceProvider)

SOURCE_TEXT = (
    "The Brightwater Lighthouse stood on Gull Rock, off the coast of the fictional island of Marren. "
    "It was completed in 1871 after four years of construction. The keeper, Edda Falk, had tended the lamp "
    "for nineteen years when the light failed on the night of 3 March 1904. Her logbook records that "
    "\"the lamp went dark at ten past nine and I could not relight it\". The supply ship Corrin arrived two "
    "days later and found the tower empty. Some historians argue that Falk rowed to the mainland in the storm. "
    "Others point out that her rowing boat was still tied at the rock when the Corrin arrived. The inquiry of "
    "1905 concluded that the keeper was lost to the sea, but it named no cause. A local legend says the lamp "
    "was extinguished by a wave taller than the tower, although no record of such a wave exists. The tower's "
    "lamp used 40 gallons of oil each month. The lighthouse was automated in 1938 and decommissioned in 1971."
)


def claim(text, label="verified", quote=None, role="event", accounts=None):
    return {"text": text, "label": label, "role": role,
            "evidence": [{"source_id": "S1", "quote": quote}] if quote else [], "accounts": accounts or []}


GOOD_CLAIMS = [
    claim("The Brightwater Lighthouse was completed in 1871.", quote="It was completed in 1871 after four years of construction.", role="setup"),
    claim("Edda Falk had tended the lamp for nineteen years.", quote="The keeper, Edda Falk, had tended the lamp for nineteen years", role="setup"),
    claim("The light failed on the night of 3 March 1904.", quote="the light failed on the night of 3 March 1904", role="turning_point"),
    claim("Falk's logbook records the lamp went dark at ten past nine.", quote="the lamp went dark at ten past nine and I could not relight it", role="event"),
    claim("The supply ship Corrin found the tower empty two days later.", quote="The supply ship Corrin arrived two days later and found the tower empty.", role="event"),
    claim("Falk's fate is disputed.", label="disputed", role="mystery", accounts=[
        {"summary": "Some historians say she rowed to the mainland", "source_id": "S1",
         "quote": "Some historians argue that Falk rowed to the mainland in the storm"},
        {"summary": "Others note her boat was still tied at the rock", "source_id": "S1",
         "quote": "her rowing boat was still tied at the rock when the Corrin arrived"}]),
    claim("The inquiry concluded the keeper was lost to the sea but named no cause.", quote="The inquiry of 1905 concluded that the keeper was lost to the sea, but it named no cause.", role="outcome"),
    claim("A local legend blames a giant wave, though no record of one exists.", label="speculation", role="theory",
          quote="A local legend says the lamp was extinguished by a wave taller than the tower"),
    claim("The lighthouse was automated in 1938.", quote="The lighthouse was automated in 1938 and decommissioned in 1971.", role="outcome"),
    claim("The lamp used 40 gallons of oil each month.", quote="The tower's lamp used 40 gallons of oil each month.", role="context"),
]
BAD_CLAIMS = [
    claim("Falk left a note saying she was leaving forever.", quote="Falk left a note saying she was leaving forever"),   # fabricated
    claim("The Brightwater Lighthouse was completed in 1871.", quote="It was completed in 1871 after four years of construction."),  # duplicate
]
EXTRACT_REPLY = {"claims": GOOD_CLAIMS + BAD_CLAIMS}   # C11 fabricated, C12 duplicate

OUTLINE = {"title": "The Light That Went Dark", "logline": "A keeper, a failed lamp and a question nobody can answer.",
           "sections": [
               {"name": "Cold Open", "role": "hook", "purpose": "Pose the puzzle", "tension": "Where is Falk?", "claim_ids": ["C3", "C4"]},
               {"name": "The Tower", "role": "context", "purpose": "Set the scene", "tension": "Why a keeper?", "claim_ids": ["C1", "C2", "C10"]},
               {"name": "The Empty Tower", "role": "rising", "purpose": "The discovery", "tension": "Who was there?", "claim_ids": ["C5"]},
               {"name": "Two Accounts", "role": "dispute", "purpose": "Conflicting stories", "tension": "Which is true?", "claim_ids": ["C6"]},
               {"name": "The Legend", "role": "theory", "purpose": "A folk explanation", "tension": "Is it possible?", "claim_ids": ["C8"]},
               {"name": "What Remains", "role": "conclusion", "purpose": "Land it honestly", "tension": "Still unknown", "claim_ids": ["C7", "C9"]}]}

SECTIONS = {
    "Cold Open": [("On the night of 3 March 1904, the light on Gull Rock went out. The keeper's logbook says "
                   "\"the lamp went dark at ten past nine and I could not relight it\". So where did she go?", ["C3", "C4"])],
    "The Tower": [("The tower was built in 1871, and for nineteen years Edda Falk had kept its lamp burning. "
                   "It drank 40 gallons of oil every month.", ["C1", "C2", "C10"])],
    "The Empty Tower": [("Two days later the supply ship Corrin arrived and found the tower empty. "
                         "Nobody was left to explain.", ["C5"])],
    "Two Accounts": [("Some historians say Falk rowed to the mainland, while others note her boat was still tied "
                      "at the rock.", ["C6"])],
    "The Legend": [("Islanders tell another story. They say a wave taller than the tower may have put out the lamp, "
                    "though no record of one exists.", ["C8"])],
    "What Remains": [("The inquiry decided the keeper was lost to the sea, but it named no cause. The light was "
                      "automated in 1938, and the question it left behind is still open.", ["C7", "C9"])],
}


def beats_for(name):
    return {"beats": [{"text": t, "claim_ids": ids, "kind": "narration"} for t, ids in SECTIONS[name]]}


class FakeSource(SourceProvider):
    info = ProviderInfo("fake-source", Kind.SOURCE, CostClass.LOCAL_FREE)

    def __init__(self, text=SOURCE_TEXT, url="https://example.org/brightwater"):
        self.text, self.url = text, url

    def find(self, topic, *, limit=3):
        return [SourceDoc("Brightwater Lighthouse (fictional)", self.url, self.text, "fake-source", "encyclopedia")]


class ScriptedLLM(LLMProvider):
    """Answers by the [TASK:...] tag in the prompt. Counts calls. Never touches the network."""
    model = "fake-model"
    info = ProviderInfo("fake-gemini", Kind.LLM, CostClass.FREE_TIER, daily_quota=100, quota_reset_tz="America/Los_Angeles")

    def __init__(self, **overrides):
        self.calls = []
        self.replies = {"extract_claims": EXTRACT_REPLY, "outline": OUTLINE, "review_script": {"issues": []}}
        self.section_beats = beats_for
        self.queue = {}          # task -> list of raw replies consumed first (for repair tests)
        self.replies.update(overrides)

    def generate(self, prompt, *, system="", json_mode=False, max_output_tokens=8192, temperature=0.7):
        task = prompt.split("]", 1)[0].replace("[TASK:", "")
        self.calls.append(task)
        if self.queue.get(task):
            return LLMResult(self.queue[task].pop(0))
        if task == "write_section":
            name = prompt.split('"', 1)[1].split('"', 1)[0]
            return LLMResult(json.dumps(self.section_beats(name)))
        return LLMResult(json.dumps(self.replies[task]))
