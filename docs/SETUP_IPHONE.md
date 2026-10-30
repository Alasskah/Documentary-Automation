# Setup and Testing from Your iPhone

You do not need a computer. Everything below works in Safari on github.com.
Nothing in Phase 1 needs a password, API key or payment.

## 1. Merge the Phase 1 changes
1. Open github.com/Alasskah/documentary-automation in Safari.
2. Tap **Pull requests**, open the one titled **Phase 1: foundation and safe test**.
3. Scroll down and wait for the green check (the test runs by itself). Then tap **Merge pull request**, then **Confirm merge**.

## 2. Run the test yourself
1. Tap **Actions**.
2. Tap **Phase 1 - test and sample video** on the list.
3. Tap **Run workflow**, then the green **Run workflow** button. Wait about 2-3 minutes.
4. Tap the new run. A green tick means every step passed; a red cross means something failed.

## 3. Read the result
- Scroll down on the run page to see the **report** (a table of pass/fail checks).
- Under **Artifacts**, tap **sample-video-and-report** to download a zip. Open it in the Files app to play `sample_video.mp4`.
- If it fails, open the red step and copy the error message to Claude. Never paste passwords or keys.

## What to expect in the video
Twelve 5-second scenes labelled "SAMPLE TEST CONTENT", slow zoom, burned-in subtitles and a soft humming tone. It is deliberately plain: Phase 1 only proves the machinery works.

## Keeping secrets safe (needed from Phase 3)
- Never type a key or token into chat, an issue, a file or a commit.
- Add secrets only at: repo **Settings > Secrets and variables > Actions > New repository secret**.
- The names we will use are listed (as placeholders) in `.env.example`.

## Costs
Phase 1 costs nothing. Private-repo Actions minutes are included up to a monthly allowance; each run uses roughly 2-3 minutes. See docs/PLAN.md for limits.
