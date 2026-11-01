# Automatic weekly documentaries (research, script, fact-check only)

**What this is:** once a week the system picks a topic, starts ONE new documentary job and runs research, script and
fact-check. Then it **stops and waits for you**. It never approves a script, and there is no upload, publish or
YouTube code in it. Narration, pictures, sound and video are **not built yet**, so this is not full production
automation.

## Turn it ON (it is OFF until you do this)
1. Repo > **Settings > Secrets and variables > Actions > Variables > New repository variable**.
2. Name `AUTO_SCHEDULE`, value `on` (exactly, lowercase). Save.
3. The workflow runs every day at 06:23 UTC (07:23 in Lagos) but only starts a **new** film when 7 days have passed
   since the last one. Other days it checks and does nothing (no AI calls).

## PAUSE or STOP it (iPhone, Safari)
- **Pause (easiest):** Settings > Secrets and variables > Actions > Variables > `AUTO_SCHEDULE` > edit > change `on` to
  `off` (or delete the variable). Scheduled runs then do nothing at all.
- **Disable completely:** **Actions** > **Automatic documentary (weekly)** > the **...** menu (top right) >
  **Disable workflow**. Use the same menu to enable it again.
- GitHub itself also switches schedules off after 60 days with no activity in the repo; re-enable from the Actions tab.
- **Cancel a run in progress:** Actions > open the run > **Cancel workflow**. The job's progress stays saved and the
  cut-off run is recorded as failed (it is not retried automatically).

## Test it safely (no AI calls)
Actions > **Automatic documentary (weekly)** > **Run workflow** > leave **mode = dry-run** > Run. It only prints what it
would do. Choose **real** only when you want it to start a documentary now (this makes real, free Gemini calls).

## What it does on a real run
1. **Finds topics:** 1 Gemini call proposes 8 ideas across history, mysteries, true stories and nature.
2. **Scores them:** audience interest, originality and storytelling potential (the AI's 1-10 ratings), plus
   **research availability measured from Wikipedia** (pages and amount of text found). Weights: interest 30%,
   originality 25%, storytelling 25%, sources 20%. Topics that repeat an earlier job (including The Mary Celeste) are
   dropped. If nothing scores at least 6/10, it starts nothing.
3. **Creates one job** and runs research, script and fact-check using your configured model.
4. **Records everything** in `state/schedule.json` on the `jobs-data` branch: topic, scores, job name, sources,
   AI calls used, status and any failure reason. `state/schedule-last-run.md` has a readable summary of the latest run.

## Budget and safety
- Free Gemini only. At most **20 requests a day**, retries included, shared with your manual runs
  (even if `GEMINI_DAILY_REQUEST_LIMIT` is higher, the scheduler refuses to exceed 20).
- A new film only starts if about 12 calls remain that day. If the allowance runs out mid-job the job is **paused**
  (not failed); a later daily check resumes it and reuses saved answers, so nothing is repeated.
- **A failed job is never retried automatically.** After 2 failed runs in a row the schedule pauses itself. After you
  fix the cause, run the workflow by hand with **clear_failures** ticked.
- Existing jobs (such as the Mary Celeste job) are never changed by the scheduler.
- Every status you may see: `awaiting_review` (finished; your turn), `paused_quota`, `failed`.

## Your part
Open the run summary, then on the `jobs-data` branch read `jobs/<job>/research/report.md`, `script/script.md` and
`script/factcheck.md`. Approve only if you are happy, using the manual workflow's **approve-script** action.

## What is NOT verified
Everything above was tested with a fake Gemini, fake Wikipedia and a fake clock. A real scheduled run on GitHub has
not happened yet, and topic quality from the real model is unknown until the first real run.
