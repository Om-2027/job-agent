# JobFit Agent

JobFit Agent is a local-first job matching and study assistant. It keeps
user-provided resume and study notes in a local SQLite database, retrieves
relevant excerpts with source citations, and tracks job listings. Optional
OpenAI answer generation uses only the excerpts you explicitly choose to send.

## Features

- Resume-to-job keyword coverage with visible matching and missing terms.
- Local knowledge base for verified study dates, tasks, academic history, and
  resume details. The user supplies and verifies these facts.
- Retrieval-augmented question flow that shows the source excerpts and
  citations. Optional generated answers are grounded in retrieved excerpts.
- A local study-task list, plus an optional daily reminder workflow.
- Discovery from named Greenhouse, Lever, and Ashby public job boards, plus a
  local queue for links you add manually.
- Optional daily GitHub Actions job discovery and new-match notifications using
  ntfy.sh.
- A visible, user-controlled form helper for blank, clearly labeled profile
  fields on verified Greenhouse, Lever, and Ashby pages.
- No automatic application submission, stealth browser behavior, CAPTCHA/OTP
  bypass, or scraping of Google/LinkedIn. Review listings and submit yourself.
- Unknown portal URLs are queued for manual review and are never crawled
  automatically.

The basic match score is keyword coverage, not a hiring prediction. The
retriever uses local TF-IDF ranking, not a vector embedding model.

## Run locally

Requires Python 3.8 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
streamlit run app.py
```

The form helper opens a visible Chromium window. Install its browser binary
once with the command above.

The Streamlit app stores its SQLite database at `data/job_agent.sqlite3`, which
is ignored by Git. Back up the database securely if you want to preserve your
local data.

To run tests:

```powershell
python -m unittest discover -s tests -v
```

## Optional generated answers

The study assistant retrieves source excerpts locally by default. To generate
an answer, set `OPENAI_API_KEY` in your local environment, check the explicit
opt-in box, and click **Generate cited answer**. Only the question and retrieved
excerpts are sent to the OpenAI API. The model and API key are not stored in
this repository. The default model is `gpt-4o-mini`; override it with
`OPENAI_MODEL` if needed.

## Public job-board discovery and URL queue

The app can fetch published listings from named Greenhouse, Lever, and Ashby
public job boards. Enter the board/site slug in the app. It adds the resulting
jobs to the local job list and application URL queue.

Links found through Google, LinkedIn, or another source can be pasted into the
queue manually. They are stored as links only; the app does not crawl or
scrape those pages. Unknown portals are flagged for manual review.

Google/LinkedIn integrations require authorized access to a suitable official
API or feed. Access to an API is not guaranteed for every account. This project
does not automate their logged-in pages or bypass their controls.

The queue is stored in the local SQLite database. It is not yet a distributed
queue shared between separate cloud and local workers. The optional visible
helper works only with verified Greenhouse, Lever, and Ashby URLs. It can fill
blank name, email, phone, city, LinkedIn, and website fields using their
accessible labels; it does not overwrite existing values, upload files, click
consent boxes, answer custom questions, or submit forms.

The helper is not stealth automation and does not solve or bypass OTP/CAPTCHA.
Handle verification yourself, and use autofill only when the site permits it.
If a site blocks automation or says not to use it, stop and continue manually.
Profile fields are stored locally in SQLite and are not sent to an LLM.
The database is not encrypted by this app; protect your device and backups.

## Scheduled Greenhouse discovery

The workflow in `.github/workflows/job-discovery.yml` runs daily or manually.
In repository **Settings → Secrets and variables → Actions**, create:

- `JOB_BOARDS`: comma-separated Greenhouse board slugs, such as `exampleco`.
- `RESUME_TEXT`: your resume text, stored only as an encrypted Actions secret.
- `NTFY_TOPIC`: a private ntfy topic name for notifications.
- `STUDY_TASKS_JSON`: a JSON list of tasks for scheduled reminders. Each task
  has `title`, timezone-qualified ISO 8601 `due_at`, and optional `details` and
  `status` (`open` or `done`). Example:
  `[{"title":"Submit assignment","due_at":"2027-01-15T23:59:00+05:30","status":"open"}]`
- Optional variable `MATCH_THRESHOLD`: minimum keyword coverage from 0 to 100
  (defaults to 35).
- Optional variable `REMINDER_WINDOW_HOURS`: upcoming deadline window from 0
  to 720 hours (defaults to 48).

Enable GitHub Actions and run the workflow manually to verify your settings.
Discovery reads Greenhouse's public job-board feed; scheduled job state is
stored in the Actions cache. Reminder workflows run daily at a fixed UTC time.
Never put resume text, task details, API keys, or ntfy credentials in committed
files or logs. For sensitive data, prefer local use instead of storing personal
information in GitHub.

To run the scheduled discovery script locally, set `JOB_BOARDS`, `RESUME_TEXT`,
and `NTFY_TOPIC` in your environment, then run:

```powershell
python scripts/discover_jobs.py
```

For local deadline reminders, set `STUDY_TASKS_JSON` to a JSON list in your
environment along with `NTFY_TOPIC`, then run:

```powershell
python scripts/send_study_reminders.py
```

The task deadlines must include a UTC offset. Avoid saving secrets or private
task data in shell-history commands.

## Limitations

- There is no universal crawler: sources are limited to public feeds you
  explicitly configure and are authorized to use.
- Google and LinkedIn pages are not scraped. Respect each service's terms and
  use official APIs or integrations where available.
- The form helper supports only a limited set of clearly labeled profile fields
  on verified ATS portals; all other application steps remain manual.
- The local keyword matcher can miss synonyms and should be treated as a
  screening aid, not an assessment of candidacy.
- The app's local task list and the scheduled workflow's secret-backed task
  list are separate; update `STUDY_TASKS_JSON` when using cloud reminders.
- No crawler or form automation can guarantee error-free operation or work on
  every website. Site terms, permissions, and technical behavior vary.
