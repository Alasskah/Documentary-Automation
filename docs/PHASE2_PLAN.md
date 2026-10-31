# Phase 2 plan: a documentary engine that costs $0

**Rule:** free-only. No paid API call, no card, no billing, ever. A paid provider cannot be
registered or recorded (`docuauto/providers/registry.py`, enforced by tests). If a service
needs payment, `python -m docuauto providers` says so and names the free alternative.

## What the research found (and how sure we are)
Sources are third-party articles unless stated. **Verify limits in each provider's own dashboard.**

| Need | Free route | Confidence / caveats |
|---|---|---|
| Research + scripts | Gemini API free tier (Flash models). | Limits are per project and shown in Google AI Studio; no fixed numbers verified. Google may use free-tier content to improve its products. Search grounding: 5,000 free requests/month reported for Gemini 3.x. Whether signup needs a card: **not confirmed**. |
| Narration | **Kokoro** (Apache-2.0 weights, MIT wrapper), runs on CPU. Gemini TTS reported free as a fallback. | Quality unjudged until we listen. CPU speed on a free runner **not measured**. |
| Real footage | Pexels free license, plus public archives (NASA, Library of Congress, Wikimedia Commons, Internet Archive). | Pexels: commercial use, no attribution, no resale/logos/endorsement. Archive rights vary **per item**, so each is recorded. API rate limits **not verified**. |
| Images | Cloudflare Workers AI (10,000 neurons/day free; FLUX.1 schnell, Apache-2.0). AI Horde (volunteer, slow) as backup. | Roughly 170-230 images/day by our arithmetic (about 43-58 neurons each), unconfirmed. Card requirement **not confirmed**: do not add a card. Horde output terms **not verified**. |
| AI video | **None verified as free.** Veo/Lyria reported to have no free tier. | So the free design uses real footage, and shows stills honestly as "still with camera move". |
| Music | FFmpeg-synthesized ambience; later a curated folder of CC0/licensed tracks with a license record. | Not yet researched in depth. |
| Rendering | FFmpeg on GitHub Actions. | Free plan: about $12/month included compute, 500 MB artifact storage. 1080p render time **not measured**. |

## Honest consequences of $0
- No generated video clips. Moving footage comes only from real stock/archive clips.
- Images are limited by daily quotas; big jobs may span several days. The job pauses (never pays).
- Free-tier text may be used by Google to improve its products: do not put private material in prompts.
- Voice quality may be lower than paid services.

## Pipeline and gates
research -> script -> fact_check -> **[you approve script]** -> scene_plan -> **[you approve plan]**
-> narration -> visuals -> sound -> preview -> **[you approve preview]** -> final_render.
Re-running an earlier stage cancels later results and approvals.

## Stages
- **2A (this PR):** provider interfaces, free-only guard, quota tracker, cost ledger, honest asset types, gated job state, CLI (`new`, `status`, `approve`, `providers`). No network calls.
- **2B (built):** research, script, fact-check with the free Gemini tier (quota-aware, resumable, approval gate). See [GEMINI_SETUP_IPHONE.md](GEMINI_SETUP_IPHONE.md).
- **2C:** scene planner.
- **2D:** narration with Kokoro, sentence-by-sentence so timing is exact.
- **2E:** visual providers (stock, archives, free image generation) with honest typing and pause-on-failure.
- **2F:** sound mixing.
- **2G:** 1080p assembly, subtitles, preview, render benchmark.
- **2H:** phone-friendly Actions form.
