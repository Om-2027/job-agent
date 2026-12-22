import json
from datetime import datetime, timedelta, timezone

from job_agent.discovery import send_ntfy_message


def due_for_reminder(tasks, now=None, window_hours=48):
    if window_hours < 0:
        raise ValueError("window_hours cannot be negative")
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("now must include a timezone")
    current_time = current_time.astimezone(timezone.utc)
    window = timedelta(hours=window_hours)
    overdue_grace = timedelta(hours=24)

    due_tasks = []
    for task in tasks:
        if not isinstance(task, dict):
            raise ValueError("Each study task must be a JSON object")
        status = task.get("status", "open")
        if status not in {"open", "done"}:
            raise ValueError("Task status must be 'open' or 'done'")
        if status == "done":
            continue
        title = task.get("title")
        due_at = task.get("due_at")
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Each study task must have a non-empty title")
        if not isinstance(due_at, str):
            raise ValueError(f"Task '{title}' must have an ISO 8601 due_at value")
        details = task.get("details", "")
        if not isinstance(details, str):
            raise ValueError(f"Task '{title}' details must be text")
        try:
            due_time = datetime.fromisoformat(due_at)
        except ValueError as error:
            raise ValueError(f"Task '{title}' has an invalid due_at value") from error
        if due_time.tzinfo is None or due_time.utcoffset() is None:
            raise ValueError(f"Task '{title}' due_at must include a timezone offset")
        remaining = due_time.astimezone(timezone.utc) - current_time
        if -overdue_grace <= remaining <= window:
            due_tasks.append((task, remaining))
    return due_tasks


def send_due_task_reminders(tasks_json, topic, now=None, window_hours=48):
    try:
        tasks = json.loads(tasks_json)
    except json.JSONDecodeError as error:
        raise ValueError("STUDY_TASKS_JSON must contain valid JSON") from error
    if not isinstance(tasks, list):
        raise ValueError("STUDY_TASKS_JSON must be a JSON list")

    due_tasks = due_for_reminder(tasks, now=now, window_hours=window_hours)
    if not due_tasks:
        return 0

    lines = []
    for task, remaining in due_tasks:
        due_at = datetime.fromisoformat(task["due_at"])
        if remaining.total_seconds() < 0:
            timing = f"overdue by {abs(remaining.days)} day(s)"
        else:
            hours = max(1, int(remaining.total_seconds() // 3600))
            timing = f"due in about {hours} hour(s)"
        line = f"- {task['title']} — {due_at.isoformat()} ({timing})"
        details = task.get("details", "").strip()
        if details:
            line += f"\n  {details}"
        lines.append(line)
    send_ntfy_message(
        topic,
        f"{len(lines)} study deadline reminder(s)",
        "\n".join(lines),
    )
    return len(lines)
