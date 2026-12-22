import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from job_agent.reminders import send_due_task_reminders


def main():
    tasks_json = os.environ.get("STUDY_TASKS_JSON", "")
    if not tasks_json:
        raise RuntimeError("Set STUDY_TASKS_JSON to your task list JSON")
    topic = os.environ.get("NTFY_TOPIC", "")
    window_hours = int(os.environ.get("REMINDER_WINDOW_HOURS", "48") or "48")
    if not 0 <= window_hours <= 720:
        raise RuntimeError("REMINDER_WINDOW_HOURS must be between 0 and 720")
    count = send_due_task_reminders(tasks_json, topic, window_hours=window_hours)
    print(f"Sent reminders for {count} task(s).")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError) as error:
        print(f"Study reminders failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
