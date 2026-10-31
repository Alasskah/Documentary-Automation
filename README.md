# Documentary Automation

An automated pipeline that produces and publishes faceless YouTube documentary videos (5–15 minutes each) on a schedule, with no manual editing.

## Goal

Turn a topic into a finished, uploaded documentary video automatically:

1. **Research and script**: gather source material on a topic and write a documentary-style narration script.
2. **Narration**: convert the script to voiceover audio using text-to-speech.
3. **Subtitles**: generate timed subtitles (SRT) from the narration.
4. **Visuals**: find and download licensed stock footage and images that match each part of the script.
5. **Assembly**: combine footage, narration, subtitles and background music into a finished video.
6. **Thumbnail**: generate a thumbnail image for the video.
7. **Upload**: publish the video to YouTube with a title, description, tags and thumbnail, on a set schedule.

## Principles

- **Faceless**: no on-camera presenter; narration plus footage only.
- **Licensed content only**: footage, images and music come from sources whose licenses permit use in monetized YouTube videos. Every asset's source and license is recorded.
- **Low cost**: free or low-cost services and the free tier of GitHub Actions wherever possible.
- **Beginner friendly**: built and managed from a phone using GitHub and cloud services, with no local setup required.
- **Safe with secrets**: API keys and YouTube credentials are stored only as GitHub Actions secrets, never in the repository.

## Status

**Phase 1 (foundation and safe test) is built.** It makes a ~60 second sample video from
self-generated content to prove the machinery works. It uploads nothing, needs no secrets and
costs nothing. Phases 2-4 (real research, scripts, narration, visuals, YouTube private upload,
scheduling) are not started.

- Full plan: [docs/PLAN.md](docs/PLAN.md)
- Phase 2 ($0 design): [docs/PHASE2_PLAN.md](docs/PHASE2_PLAN.md)
- Documentary brain (research, script, fact-check) from your iPhone: [docs/GEMINI_SETUP_IPHONE.md](docs/GEMINI_SETUP_IPHONE.md)
- iPhone guide (merge, run, download): [docs/SETUP_IPHONE.md](docs/SETUP_IPHONE.md)

Local commands (optional): `python -m docuauto check`, `python -m docuauto sample`, `python -m pytest`.

## Planned Stack

- GitHub Actions for scheduling and running the pipeline
- Python for the pipeline scripts
- Text-to-speech service for narration
- Speech-to-text or timing data for subtitles
- Stock footage APIs with commercial-use licenses
- FFmpeg for video assembly
- YouTube Data API for uploads
