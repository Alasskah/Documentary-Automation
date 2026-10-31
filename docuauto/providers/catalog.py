"""Plain list of services we have looked at, what they cost, and the free alternative.

This is information only: nothing here makes a network call. `status` is
honest about what has and has not been verified. Prices and limits change,
so always re-check before relying on a number.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

from .base import CostClass, Kind


@dataclass(frozen=True)
class CatalogEntry:
    name: str
    kind: Kind
    cost_class: CostClass
    free_alternative: str
    note: str


CATALOG: List[CatalogEntry] = [
    CatalogEntry("gemini-text", Kind.LLM, CostClass.FREE_TIER, "",
                 "Free tier, rate-limited per project; numeric limits are only in your AI Studio dashboard. "
                 "Official terms: unpaid content is used to improve Google products and human reviewers may "
                 "read it, so send only public text. Use a key from a project with NO billing. Free model "
                 "names could not be verified from official pages: run 'gemini-models'. Search grounding is "
                 "NOT used."),
    CatalogEntry("wikipedia", Kind.SOURCE, CostClass.FREE_TIER, "local-files",
                 "Official MediaWiki API, no key. CC BY-SA 4.0 text; tertiary source, a starting point only."),
    CatalogEntry("local-files", Kind.SOURCE, CostClass.LOCAL_FREE, "",
                 "Public text you add to a job's inputs/ folder."),
    CatalogEntry("gemini-tts", Kind.VOICE, CostClass.FREE_TIER, "kokoro",
                 "TTS models reported free (third-party source, verify limits)."),
    CatalogEntry("kokoro", Kind.VOICE, CostClass.LOCAL_FREE, "",
                 "Apache-2.0 model weights, MIT wrapper; runs on CPU. Speed on a free runner NOT yet measured."),
    CatalogEntry("cloudflare-flux-schnell", Kind.IMAGE, CostClass.FREE_TIER, "",
                 "10,000 neurons/day free, FLUX.1 schnell is Apache-2.0. Whether an account needs a card "
                 "is NOT confirmed: do not add one."),
    CatalogEntry("ai-horde", Kind.IMAGE, CostClass.FREE_TIER, "",
                 "Volunteer-run, anonymous key allowed, can be slow or switched off. Output license/terms "
                 "NOT verified."),
    CatalogEntry("pexels", Kind.STOCK, CostClass.FREE_TIER, "",
                 "Free license allows commercial use without attribution, with limits on logos, people "
                 "and resale. API limits NOT verified."),
    CatalogEntry("public-archives", Kind.STOCK, CostClass.FREE_TIER, "",
                 "NASA, Library of Congress, Wikimedia Commons, Internet Archive: rights vary per item, "
                 "so each item's license is checked and recorded."),
    CatalogEntry("ffmpeg-ambient", Kind.MUSIC, CostClass.LOCAL_FREE, "",
                 "Tones synthesized by FFmpeg: no license issue, simple sound."),
    CatalogEntry("elevenlabs", Kind.VOICE, CostClass.PAID, "kokoro",
                 "Commercial use needs a paid plan."),
    CatalogEntry("gemini-image", Kind.IMAGE, CostClass.PAID, "cloudflare-flux-schnell",
                 "Reported to have no free tier."),
    CatalogEntry("veo / lyria", Kind.VIDEO, CostClass.PAID, "pexels + public-archives (real footage)",
                 "Reported to have no free tier."),
    CatalogEntry("runway / kling / sora", Kind.VIDEO, CostClass.PAID, "pexels + public-archives (real footage)",
                 "Paid per second."),
]
