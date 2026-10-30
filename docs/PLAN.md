# Project Plan: Automated Faceless Documentary Channel

**Owner:** Alasskah  **Repo:** Alasskah/documentary-automation (private)
**Working style:** Everything is managed from an iPhone browser. No local computer is assumed.

## Goal

A modular pipeline that turns a topic into a finished 5-15 minute faceless history/mystery
documentary and (eventually) a **private** YouTube draft, with minimal daily involvement.
Public publishing or scheduling always needs the owner's explicit approval until the
owner says otherwise in writing.

## Ground rules (apply to every phase)

1. **No secrets in Git.** Keys and tokens live only in GitHub Secrets. `.env.example` has placeholders only.
2. **No invented facts.** Research findings, sources and licenses are recorded as found. Unknowns are flagged, never filled in.
3. **Licensed assets only.** Every image, clip, sound and font is logged with origin and license. No scraping against a site's terms; no copyrighted footage without permission.
4. **Original scripts and narration.** No reuse of other creators' videos or scripts.
5. **Nothing is "working" until its tests pass.** Reports state exactly what was and was not tested.
6. **Safe retries.** Every job has a record (`job.json`) with status, errors, sources, costs and upload status, so a failed job can be retried without publishing twice.
7. **Costs stay visible.** Each job records paid API calls and estimated cost. Free tiers are never assumed unlimited.

## Phases

### Phase 1: Foundation and safe test  (this phase)
- Python package `docuauto`, config via environment variables, logging with secret redaction, friendly errors.
- A ~60 second sample video built entirely from content the project generates itself (Pillow pictures, FFmpeg-synthesized tones, original test text), with burned-in subtitles.
- Automatic checks on the result (codec, size, length, audio present and audible) and a job record + report.
- Tests (`pytest`) and a GitHub Actions workflow that runs them and saves the video as a downloadable artifact.
- **Out of scope:** research, scripting, TTS, stock footage, thumbnails, YouTube, scheduling.

### Phase 2: Documentary production
Research (with source/claim records), script generation, fact-check flags, narration (free/open-source TTS where practical), licensed visuals, editing with FFmpeg, subtitles from narration timing, thumbnail, quality report, and a sample project.
**Open questions to settle first:** which AI/LLM service writes scripts (cost, and free-tier limits), which TTS engine is acceptable in quality and license, and which visual sources have licenses that allow monetized use.
**Known risk:** a 10-15 minute 1080p render may exceed what is comfortable on a free Actions runner (about 2 CPU cores, 6-hour job cap, 500 MB artifact storage on the Free plan). We will measure real render times before deciding whether a different cloud environment is needed.

### Phase 3: Private upload and approval
Official YouTube Data API with OAuth, credentials in GitHub Secrets only. Uploads are **private** only. A review checklist for approving each video from the iPhone. Idempotency keys so a retry never creates a duplicate.
**Known constraint:** YouTube API projects that have not passed Google's audit may have uploads locked to private. This must be checked against current YouTube documentation before Phase 3 starts.

### Phase 4: Scheduling and controlled automation
Scheduled runs, topic queue, retries, optional publish schedules. Only after Phases 1-3 are tested and approved. Making a video public or scheduling it publicly requires explicit owner authorization.

## Phase 1 technology choices

| Item | Choice | License | Cost |
|---|---|---|---|
| Language | Python 3.9+ (CI uses 3.12) | PSF | Free |
| Pictures | Pillow | MIT-CMU (permissive) | Free |
| Video/audio | FFmpeg, run as a separate program | LGPL/GPL depending on build (we do not redistribute it) | Free |
| Fonts | DejaVu Sans Bold, used only to draw text into generated images | Free font license, not redistributed | Free |
| Tests | pytest | MIT | Free |
| CI | GitHub Actions (hosted Linux runner) | n/a | Free tier, see limits below |

## GitHub Actions limits that matter (private repo, Free plan)
Per GitHub's billing docs: about $12/month of included compute (roughly 2,000 Linux minutes at the 2-core rate, our own arithmetic), 500 MB artifact storage, 10 GB cache. The Phase 1 workflow has a 15-minute hard timeout and 7-day artifact retention to stay well inside this. Limits can change: check GitHub's billing page.
