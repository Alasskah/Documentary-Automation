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

Planning stage. No code has been written yet. The project plan is being drafted and will be added to this repository once approved.

## Planned Stack

- GitHub Actions for scheduling and running the pipeline
- Python for the pipeline scripts
- Text-to-speech service for narration
- Speech-to-text or timing data for subtitles
- Stock footage APIs with commercial-use licenses
- FFmpeg for video assembly
- YouTube Data API for uploads
