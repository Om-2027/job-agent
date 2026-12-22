import html
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


BOARD_SLUG_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
GREENHOUSE_API = "https://boards-api.greenhouse.io/v1/boards"


def fetch_greenhouse_jobs(board, timeout=15):
    """Fetch jobs from a named Greenhouse public job board."""
    if not BOARD_SLUG_PATTERN.fullmatch(board):
        raise ValueError("Invalid Greenhouse board slug")

    url = f"{GREENHOUSE_API}/{board}/jobs?content=true"
    request = Request(url, headers={"User-Agent": "JobFitAgent/1.0"})
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise RuntimeError(
            f"Greenhouse returned HTTP {error.code} for board '{board}'"
        ) from error
    except URLError as error:
        raise RuntimeError(f"Could not reach Greenhouse board '{board}'") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError(
            f"Greenhouse returned invalid JSON for board '{board}'"
        ) from error

    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise RuntimeError(f"Greenhouse returned an invalid job list for '{board}'")

    jobs = []
    for item in payload["jobs"]:
        if not isinstance(item, dict) or "id" not in item:
            raise RuntimeError(f"Greenhouse returned an invalid job for board '{board}'")
        location = item.get("location") or {}
        if not isinstance(location, dict):
            raise RuntimeError(f"Greenhouse returned an invalid location for '{board}'")
        content = item.get("content") or ""
        if not isinstance(content, str):
            raise RuntimeError(f"Greenhouse returned invalid job content for '{board}'")
        description = html.unescape(re.sub(r"<[^>]+>", " ", content))
        jobs.append(
            {
                "id": f"greenhouse:{board}:{item['id']}",
                "board": board,
                "title": item.get("title", "Untitled role"),
                "company": board,
                "location": location.get("name", "Not specified"),
                "url": item.get("absolute_url", ""),
                "description": description,
            }
        )
    return jobs


def send_ntfy_message(topic, title, message, timeout=10):
    if not topic or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", topic):
        raise ValueError("Set a valid NTFY_TOPIC before sending notifications")

    request = Request(
        f"https://ntfy.sh/{topic}",
        data=message.encode("utf-8"),
        headers={
            "Title": title,
            "Content-Type": "text/plain; charset=utf-8",
            "User-Agent": "JobFitAgent/1.0",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            if response.status < 200 or response.status >= 300:
                raise RuntimeError(f"ntfy returned HTTP {response.status}")
    except HTTPError as error:
        raise RuntimeError(f"ntfy returned HTTP {error.code}") from error
    except URLError as error:
        raise RuntimeError("Could not reach ntfy.sh") from error
