import os
from datetime import datetime, time, timezone

import streamlit as st

from job_agent.core import rank_chunks, score_match
from job_agent.discovery import (
    fetch_ashby_jobs,
    fetch_greenhouse_jobs,
    fetch_lever_jobs,
)
from job_agent.llm import generate_grounded_answer
from job_agent.store import Store


st.set_page_config(page_title="JobFit Agent", page_icon="🎯", layout="wide")
st.title("JobFit Agent")
st.caption(
    "A local-first resume, job-search, and study assistant. "
    "You review every match and submit applications yourself."
)

if "store" not in st.session_state:
    st.session_state.store = Store()
store = st.session_state.store

with st.sidebar:
    st.subheader("Your knowledge base")
    st.caption(
        "Sources are stored in a local SQLite database. Add information you "
        "have checked; the assistant does not verify personal facts for you."
    )
    with st.form("resume_form", clear_on_submit=True):
        resume_text = st.text_area("Resume text", height=180)
        save_resume = st.form_submit_button("Save resume")
    if save_resume:
        if not resume_text.strip():
            st.warning("Paste resume text before saving.")
        else:
            for source in store.list_sources():
                if source["name"] == "Resume":
                    store.delete_source(source["id"])
            store.add_source("Resume", resume_text)
            st.success("Resume saved on this device.")

    uploads = st.file_uploader(
        "Add verified study or profile notes (.txt or .md)",
        type=["txt", "md"],
        accept_multiple_files=True,
    )
    if uploads and st.button("Add selected notes"):
        added = 0
        for upload in uploads:
            content = upload.getvalue()
            if len(content) > 1_000_000:
                st.error(f"{upload.name} exceeds the 1 MB per-file limit.")
                continue
            try:
                decoded = content.decode("utf-8")
            except UnicodeDecodeError:
                st.error(f"{upload.name} must be a UTF-8 text file.")
                continue
            store.add_source(upload.name, decoded)
            added += 1
        if added:
            st.success(f"Added {added} note(s) to the local knowledge base.")

    saved_sources = store.list_sources()
    if saved_sources:
        with st.expander(f"Saved sources ({len(saved_sources)})"):
            for source in saved_sources:
                st.write(f"**{source['name']}**")
                if st.button("Remove", key=f"delete_source_{source['id']}"):
                    store.delete_source(source["id"])
                    st.rerun()

jobs_tab, assistant_tab, setup_tab = st.tabs(
    ["Job discovery & tracking", "Study assistant", "Notifications setup"]
)

with jobs_tab:
    st.subheader("Stage 1: discover jobs from public ATS boards")
    st.caption(
        "Use the public Greenhouse, Lever, or Ashby job-board feed. "
        "Google/LinkedIn links can be added manually below; this app does not "
        "scrape their pages or discover unknown portals automatically."
    )
    provider = st.selectbox(
        "Public job board",
        ["Greenhouse", "Lever", "Ashby"],
    )
    board_input = st.text_input(
        "Board/site slug",
        placeholder="Use the slug from the employer's hosted job-board URL",
    )
    lever_region = (
        st.selectbox("Lever region", ["global", "eu"])
        if provider == "Lever"
        else "global"
    )
    if st.button("Discover jobs"):
        if not board_input.strip():
            st.warning("Enter a board or site slug.")
        else:
            try:
                if provider == "Greenhouse":
                    discovered = fetch_greenhouse_jobs(board_input.strip())
                elif provider == "Lever":
                    discovered = fetch_lever_jobs(
                        board_input.strip(), region=lever_region
                    )
                else:
                    discovered = fetch_ashby_jobs(board_input.strip())
                store.upsert_jobs(discovered)
                st.success(
                    f"Added or refreshed {len(discovered)} jobs and queued "
                    "their application links."
                )
            except (RuntimeError, ValueError) as error:
                st.error(str(error))

    st.markdown("#### Add a job URL to the application queue")
    st.caption(
        "Paste a job link from Google, LinkedIn, or another source. URLs are "
        "stored but not fetched automatically. Unknown portals are marked for review."
    )
    with st.form("manual_job_link_form", clear_on_submit=True):
        manual_job_url = st.text_input("Job URL", placeholder="https://...")
        manual_job_title = st.text_input("Job title (optional)")
        add_job_link = st.form_submit_button("Add URL to queue")
    if add_job_link:
        try:
            queued_link, created = store.add_job_link(
                manual_job_url,
                source="manual link",
                title=manual_job_title,
            )
        except ValueError as error:
            st.error(str(error))
        else:
            if created:
                st.success(
                    f"Queued {queued_link['portal']} link as "
                    f"{queued_link['status']}."
                )
            else:
                st.info("That URL is already in the queue.")

    queued_links = store.list_job_queue()
    if queued_links:
        st.subheader("Stage 2: application review queue")
        st.caption(
            "The queue currently organizes links and review status. It does not "
            "fill or submit application forms."
        )
        for queued_link in queued_links:
            heading = queued_link["title"] or queued_link["url"]
            queue_status_options = [
                "queued",
                "needs_review",
                "reviewed",
                "applied",
                "dismissed",
            ]
            queue_status_index = (
                queue_status_options.index(queued_link["status"])
                if queued_link["status"] in queue_status_options
                else 0
            )
            with st.expander(
                f"{heading} — {queued_link['portal']} — {queued_link['status']}"
            ):
                st.write(f"**Source:** {queued_link['source']}")
                st.link_button("Open job application page", queued_link["url"])
                if queued_link["portal"] == "unknown":
                    st.warning(
                        "This portal has no verified adapter. Review it manually; "
                        "the app will not crawl it."
                    )
                with st.form(f"queue_item_{queued_link['id']}"):
                    queue_status = st.selectbox(
                        "Queue status",
                        queue_status_options,
                        index=queue_status_index,
                        key=f"queue_status_{queued_link['id']}",
                    )
                    queue_notes = st.text_input(
                        "Queue notes",
                        value=queued_link["notes"],
                        key=f"queue_notes_{queued_link['id']}",
                    )
                    if st.form_submit_button("Save queue update"):
                        store.update_job_queue(
                            queued_link["id"], queue_status, queue_notes
                        )
                        st.success("Queue update saved.")

    st.subheader("Job matches")
    tracked_jobs = store.list_jobs()
    if tracked_jobs:
        sources = store.list_sources()
        resumes = [source for source in sources if source["name"] == "Resume"]
        resume = resumes[0]["content"] if resumes else ""
        for job in tracked_jobs:
            score, matched, missing = score_match(resume, job["description"])
            title = (
                f"{job['title']} — {job['company']} "
                f"({score}% keyword match)"
            )
            with st.expander(title):
                st.write(f"**Location:** {job['location']}")
                st.write(f"**Status:** {job['status'] or 'saved'}")
                st.write(
                    "**Matched keywords:** "
                    + (", ".join(sorted(matched)) if matched else "None found")
                )
                st.write(
                    "**Other role keywords:** "
                    + (", ".join(sorted(missing)) if missing else "None")
                )
                if job["url"]:
                    st.link_button("Open application page", job["url"])
                with st.form(f"application_{job['id']}"):
                    status = st.selectbox(
                        "Application status",
                        ["saved", "reviewed", "applied", "rejected"],
                        index=(
                            ["saved", "reviewed", "applied", "rejected"].index(
                                job["status"]
                            )
                            if job["status"] in ["saved", "reviewed", "applied", "rejected"]
                            else 0
                        ),
                        key=f"status_{job['id']}",
                    )
                    notes = st.text_input(
                        "Notes", value=job["notes"], key=f"notes_{job['id']}"
                    )
                    if st.form_submit_button("Save tracking update"):
                        store.update_application(job["id"], status, notes)
                        st.success("Tracking update saved.")
    else:
        st.info("No tracked jobs yet. Choose a public board above to discover jobs.")

with assistant_tab:
    st.subheader("Study tasks and deadlines")
    with st.form("study_task_form", clear_on_submit=True):
        task_title = st.text_input("Task title")
        due_date = st.date_input(
            "Deadline date (UTC)",
            value=datetime.now(timezone.utc).date(),
        )
        task_details = st.text_input("Task details (optional)")
        add_task = st.form_submit_button("Add study task")
    if add_task:
        if not task_title.strip():
            st.warning("Enter a task title.")
        else:
            due_at = datetime.combine(
                due_date, time(hour=23, minute=59), tzinfo=timezone.utc
            )
            store.add_study_task(task_title, due_at.isoformat(), task_details)
            st.success("Study task saved locally.")

    tasks = store.list_study_tasks()
    if tasks:
        st.markdown("**Upcoming and completed tasks**")
        for task in tasks:
            due_label = task["due_at"].replace("T", " ")
            label = f"{task['title']} — {due_label} UTC — {task['status']}"
            with st.expander(label):
                st.write(label)
                if task["details"]:
                    st.caption(task["details"])
                if task["status"] == "open" and st.button(
                    "Mark complete", key=f"complete_task_{task['id']}"
                ):
                    store.complete_study_task(task["id"])
                    st.rerun()

    st.subheader("Ask your saved study and profile notes")
    st.caption(
        "Retrieval ranks your saved text and displays source citations. "
        "No information is sent to an LLM unless you opt in below."
    )
    question = st.text_input(
        "Question",
        placeholder="When does my semester start? What topics should I revise?",
    )
    send_to_llm = st.checkbox(
        "Send the question and retrieved excerpts to the OpenAI API to draft an answer",
        value=False,
    )
    if st.button("Search knowledge base"):
        if not question.strip():
            st.warning("Enter a question first.")
        else:
            results = rank_chunks(question, store.list_sources())
            st.session_state.retrieved_results = results
            st.session_state.retrieved_question = question
            if not results:
                st.info("No relevant source text found. Add notes in the sidebar.")

    results = st.session_state.get("retrieved_results", [])
    for item in results:
        st.markdown(f"**Source:** {item['citation']}")
        st.write(item["text"])

    if results and send_to_llm and st.button("Generate cited answer"):
        try:
            answer = generate_grounded_answer(
                st.session_state.get("retrieved_question", question), results
            )
        except RuntimeError as error:
            st.error(str(error))
        else:
            st.markdown("### Answer")
            st.write(answer)

with setup_tab:
    st.subheader("Optional scheduled match notifications")
    st.markdown(
        """
        The repository includes daily GitHub Actions workflows for Greenhouse
        job discovery and study-deadline reminders. Configure the repository
        secrets `JOB_BOARDS`, `RESUME_TEXT`, `STUDY_TASKS_JSON`, and
        `NTFY_TOPIC`, then enable Actions. Set `MATCH_THRESHOLD` and
        `REMINDER_WINDOW_HOURS` as repository variables if you want to change
        the defaults (35% keyword coverage and 48 hours).

        The cloud workflows use the configured GitHub secrets; they do not
        read the local SQLite database used by this app.
        Keep resume text only in an encrypted GitHub Actions secret—not in a
        workflow file, commit, or log. For stronger privacy, run the discovery
        script locally instead. Store task details only in the encrypted
        `STUDY_TASKS_JSON` secret. GitHub-hosted reminders run daily at a fixed
        UTC time; a private ntfy topic is needed for alerts.
        """
    )
    st.code(
        "OPENAI_API_KEY=your-key  # optional; only used after opting in above",
        language="text",
    )
    st.caption(
        f"LLM API key configured: {'yes' if os.environ.get('OPENAI_API_KEY') else 'no'}"
    )
