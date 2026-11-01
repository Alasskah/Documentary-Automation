# Phase 2B: set up and use the documentary brain from your iPhone

Everything is free. **Never pay, never add a card, never paste a key into chat.**

## 1. Understand the privacy trade-off (important)
Google's official Gemini API terms say that on the **unpaid** tier, Google uses submitted content to improve
its products and **human reviewers may read it**, and tell you not to submit sensitive, confidential or personal
information. So this system sends only the **topic** and **public source text**. Do not put private text in a job's
`inputs/` folder.

## 2. Get a free Gemini key (Safari)
1. Open **aistudio.google.com** and sign in with a Google account. Accept the terms.
2. Open the **API keys** page. Google's docs say AI Studio creates a default project and key after you accept
   the terms. (Menu names can change.)
3. **Do not link a billing account or add a card to that project.** Without billing, going over the free
   allowance makes requests fail instead of costing money. That is your real $0 protection.
4. Look at the **rate limits** page in AI Studio and note your free request-per-day limit. Google's public docs
   do not list these numbers; only your dashboard does.

## 3. Save the key safely on GitHub
1. In Safari open your repo, then **Settings > Secrets and variables > Actions > New repository secret**.
2. Name: `GEMINI_API_KEY` (exactly). Value: paste the key. Tap **Add secret**.
3. If you ever paste the key anywhere else (chat, a file, a comment), go back to AI Studio, delete that key and
   create a new one.
4. Optional (Variables tab): `GEMINI_DAILY_REQUEST_LIMIT` = a little under your real daily limit (default 20),
   and `GEMINI_MODEL`. Default model: `gemini-3.8-flash` (Google told us on 2026-10-31 that `gemini-2.5-flash` is closed to new users). **Model names change.** If a run says the model is not
   found, run the action **gemini-models** (below) to see what your key can use, then set `GEMINI_MODEL` to a
   "flash" model and check in AI Studio that it is free for you.

## 4. Run it
1. Repo > **Actions** > **Documentary brain** > **Run workflow**.
2. Choose **new-and-brain**, type a **public** topic, pick a style and length (10 to 15 for a full film).
3. Wait a few minutes. Tap the finished run. The **summary** shows the job name and status.
4. Your files are on the branch **jobs-data** (tap the branch menu on the repo's Code tab), in
   `jobs/<job name>/`:
   - `research/report.md`: sources with links, and every claim sorted into **Verified / Disputed / Speculation /
     Rejected**, with the quoted evidence.
   - `script/script.md`: the narration. Tags like `[C3]` show which claim supports each paragraph.
   - `script/factcheck.md`: PASSED or FAILED, with errors and warnings.

## 5. Review and approve (you are the final check)
- Read `research/report.md` first, then `script/script.md`. "Verified" means the quote was found **word for word**
  in the saved source. It does **not** prove the source is right. Wikipedia is a starting point.
- If a script FAILED the fact-check, run **script** with **rewrite** ticked (and optional notes such as "more
  suspense"), then **factcheck**.
- Happy? Run **approve-script** with the job name. This unlocks the next stage (not built yet). If you change
  the script afterwards, the approval is cancelled automatically.

## If the free allowance runs out (HTTP 429)
The run stops with a clear message and charges nothing. Saved answers are reused, so run **brain** again after the
allowance resets (**midnight Pacific time**) and it continues where it stopped.
- A **per-minute** limit: the system waits up to 90 seconds once and retries once.
- A **daily** limit: it stops at once and remembers, so later runs that day make no calls.
- If Google's reply is unclear it stops safely rather than retrying.
- This wording of Google's replies is built from what Google is known to send and is **not verified against the
  live service**; the first time you hit a limit, tell Claude exactly what the run's error said.
- Our own cap (`GEMINI_DAILY_REQUEST_LIMIT`, default 20) is counted per attempt and saved on the `jobs-data` branch.

## If a run says "The read operation timed out"
Google took too long to answer. The system now waits up to 180 seconds per answer, and after a timeout or a Google-side
error (HTTP 500/502/503/504) it pauses 15 seconds and tries **once** more. Both attempts count against your daily cap, so
there is no hidden extra use. Errors like 400 or 404 are never retried. If it still fails, run **brain** again later;
saved steps are reused. Not verified against the live service.

## Your first live test (recommended settings)
Use a harmless, well-documented public topic and a SHORT film so it uses little free allowance:
1. Run **gemini-models** first. It proves your key works and shows the model names you can use. If
   `gemini-3.8-flash` is not listed, set the repository variable `GEMINI_MODEL` to a listed "flash" model and
   check in AI Studio that it is free for you.
2. Run **new-and-brain** with topic **Mary Celeste**, style **mystery**, minutes **5**. A 5-minute film needs about
   10 AI calls, which fits the default cap of 20 even with a repair or two.
3. Read the run summary, then `research/report.md`, `script/script.md` and `script/factcheck.md` on `jobs-data`.
4. Approve only if you are satisfied. Nothing is ever approved automatically, and nothing after the script exists yet.

What a successful live test shows: the sources table lists real Wikipedia links; "Verified" claims quote text you
can find on that page; the script tags cite claim numbers; the fact-check says PASSED or lists exact problems.
Please report any red error text to Claude; never include the key.

## Adding your own sources
On the **jobs-data** branch open `jobs/<job name>/inputs/`, tap **Add file > Create new file**, name it
`something.txt`, and start with `TITLE:` and `URL:` lines, a blank line, then the public text (200+ characters).
Then run **research** again.

## What is and is not verified
Tested: all logic with fake AI and fake web (no key needed). **Not yet tested: a real Gemini call, a real Wikipedia
call, and this workflow on GitHub.** Your first real run is that test. If it fails, copy the red error text (never
the key) to Claude.
