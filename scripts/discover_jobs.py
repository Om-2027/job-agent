import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from job_agent.core import score_match
from job_agent.discovery import fetch_greenhouse_jobs, send_ntfy_message


STATE_PATH = Path(os.environ.get("JOB_STATE_PATH", "data/seen_jobs.json"))


def load_seen_jobs():
    if not STATE_PATH.exists():
        return set()
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Could not read job state from {STATE_PATH}") from error
    if not isinstance(state, list) or not all(isinstance(item, str) for item in state):
        raise RuntimeError(f"Job state at {STATE_PATH} must be a list of IDs")
    return set(state)


def main():
    board_names = [
        board.strip()
        for board in os.environ.get("JOB_BOARDS", "").split(",")
        if board.strip()
    ]
    resume = os.environ.get("RESUME_TEXT", "").strip()
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not board_names:
        raise RuntimeError("Set JOB_BOARDS to one or more Greenhouse board slugs")
    if not resume:
        raise RuntimeError("Set RESUME_TEXT to your resume text")
    if not topic:
        raise RuntimeError("Set NTFY_TOPIC to your private ntfy topic")
    try:
        match_threshold = int(os.environ.get("MATCH_THRESHOLD", "35") or "35")
    except ValueError as error:
        raise RuntimeError("MATCH_THRESHOLD must be an integer from 0 to 100") from error
    if not 0 <= match_threshold <= 100:
        raise RuntimeError("MATCH_THRESHOLD must be between 0 and 100")

    seen = load_seen_jobs()
    newly_seen = set()
    matches = []
    for board in board_names:
        for job in fetch_greenhouse_jobs(board):
            if job["id"] in seen:
                continue
            newly_seen.add(job["id"])
            score, matched, _ = score_match(resume, job["description"])
            if score >= match_threshold:
                matches.append((score, job, matched))

    if matches:
        lines = []
        for score, job, matched in sorted(matches, reverse=True, key=lambda item: item[0]):
            lines.append(
                f"{score}% — {job['title']} ({job['company']}, {job['location']})\n"
                f"{job['url']}\nMatched keywords: {', '.join(sorted(matched))}"
            )
        send_ntfy_message(
            topic,
            f"{len(matches)} new job match(es)",
            "\n\n".join(lines)[:4000],
        )

    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        STATE_PATH.write_text(
            json.dumps(sorted(seen | newly_seen), indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as error:
        raise RuntimeError(f"Could not save job state to {STATE_PATH}") from error
    print(f"Checked {len(board_names)} board(s); found {len(matches)} new match(es).")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError) as error:
        print(f"Job discovery failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
