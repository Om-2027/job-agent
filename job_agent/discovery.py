import html
import ipaddress
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


BOARD_SLUG_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
GREENHOUSE_API = "https://boards-api.greenhouse.io/v1/boards"
LEVER_API_HOSTS = {"global": "api.lever.co", "eu": "api.eu.lever.co"}


def validate_public_job_url(url):
    if not isinstance(url, str) or not url.strip():
        raise ValueError("A job URL is required")
    try:
        parsed = urlsplit(url.strip())
        port = parsed.port
    except ValueError as error:
        raise ValueError("Invalid job URL") from error

    host = parsed.hostname
    if (
        parsed.scheme.lower() != "https"
        or not host
        or parsed.username
        or parsed.password
        or (port is not None and port != 443)
    ):
        raise ValueError("Job URLs must be public HTTPS links")
    host = host.lower().rstrip(".")
    if host == "localhost" or host.endswith(
        (".localhost", ".local", ".internal", ".test", ".invalid", ".example")
    ):
        raise ValueError("Local and internal URLs cannot be queued")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise ValueError("Private and non-public IP addresses cannot be queued")
    return url.strip()


def identify_job_portal(url):
    try:
        host = urlsplit(validate_public_job_url(url)).hostname.lower().rstrip(".")
    except (ValueError, AttributeError):
        return "unknown"

    if host == "greenhouse.io" or host.endswith(".greenhouse.io"):
        return "greenhouse"
    if host == "lever.co" or host.endswith(".lever.co"):
        return "lever"
    if host == "ashbyhq.com" or host.endswith(".ashbyhq.com"):
        return "ashby"
    return "unknown"


def _request_json(url, source, timeout):
    request = Request(url, headers={"User-Agent": "JobFitAgent/1.0"})
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise RuntimeError(f"{source} returned HTTP {error.code}") from error
    except URLError as error:
        raise RuntimeError(f"Could not reach {source}") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError(f"{source} returned invalid JSON") from error


def _plain_description(plain_text, html_text):
    if isinstance(plain_text, str) and plain_text.strip():
        return plain_text.strip()
    if isinstance(html_text, str):
        return html.unescape(re.sub(r"<[^>]+>", " ", html_text)).strip()
    return ""


def fetch_greenhouse_jobs(board, timeout=15):
    """Fetch jobs from a named Greenhouse public job board."""
    if not isinstance(board, str) or not BOARD_SLUG_PATTERN.fullmatch(board):
        raise ValueError("Invalid Greenhouse board slug")

    url = f"{GREENHOUSE_API}/{board}/jobs?content=true"
    payload = _request_json(url, f"Greenhouse board '{board}'", timeout)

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
        job_url = item.get("absolute_url", "")
        try:
            validate_public_job_url(job_url)
        except ValueError as error:
            raise RuntimeError(f"Greenhouse returned an invalid URL for '{board}'") from error
        jobs.append(
            {
                "id": f"greenhouse:{board}:{item['id']}",
                "board": board,
                "title": item.get("title", "Untitled role"),
                "company": board,
                "location": location.get("name", "Not specified"),
                "url": job_url,
                "description": _plain_description("", content),
            }
        )
    return jobs


def fetch_lever_jobs(site, region="global", timeout=15):
    """Fetch published jobs from Lever's public postings API."""
    if not isinstance(site, str) or not BOARD_SLUG_PATTERN.fullmatch(site):
        raise ValueError("Invalid Lever site slug")
    if region not in LEVER_API_HOSTS:
        raise ValueError("Lever region must be 'global' or 'eu'")

    host = LEVER_API_HOSTS[region]
    url = f"https://{host}/v0/postings/{site}?mode=json"
    payload = _request_json(url, f"Lever site '{site}'", timeout)
    if not isinstance(payload, list):
        raise RuntimeError(f"Lever returned an invalid job list for '{site}'")

    jobs = []
    for item in payload:
        if not isinstance(item, dict) or not item.get("id"):
            raise RuntimeError(f"Lever returned an invalid job for site '{site}'")
        categories = item.get("categories") or {}
        if not isinstance(categories, dict):
            raise RuntimeError(f"Lever returned invalid job categories for '{site}'")
        job_url = item.get("hostedUrl") or item.get("applyUrl")
        try:
            validate_public_job_url(job_url)
        except ValueError as error:
            raise RuntimeError(f"Lever returned an invalid URL for '{site}'") from error
        jobs.append(
            {
                "id": f"lever:{site}:{item['id']}",
                "board": f"lever:{site}",
                "title": item.get("text", "Untitled role"),
                "company": site,
                "location": categories.get("location") or "Not specified",
                "url": job_url,
                "description": _plain_description(
                    item.get("descriptionPlain"), item.get("description")
                ),
            }
        )
    return jobs


def fetch_ashby_jobs(board, timeout=15):
    """Fetch published jobs from Ashby's public job posting API."""
    if not isinstance(board, str) or not BOARD_SLUG_PATTERN.fullmatch(board):
        raise ValueError("Invalid Ashby job-board slug")

    url = f"https://api.ashbyhq.com/posting-api/job-board/{board}"
    payload = _request_json(url, f"Ashby board '{board}'", timeout)
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise RuntimeError(f"Ashby returned an invalid job list for '{board}'")

    jobs = []
    for item in payload["jobs"]:
        if not isinstance(item, dict):
            raise RuntimeError(f"Ashby returned an invalid job for board '{board}'")
        job_url = item.get("applyUrl") or item.get("jobUrl")
        stable_id = item.get("id") or item.get("jobUrl")
        if not stable_id:
            raise RuntimeError(f"Ashby returned a job without an ID for '{board}'")
        try:
            validate_public_job_url(job_url)
        except ValueError as error:
            raise RuntimeError(f"Ashby returned an invalid URL for '{board}'") from error
        jobs.append(
            {
                "id": f"ashby:{board}:{stable_id}",
                "board": f"ashby:{board}",
                "title": item.get("title", "Untitled role"),
                "company": board,
                "location": item.get("location") or "Not specified",
                "url": job_url,
                "description": _plain_description(
                    item.get("descriptionPlain"), item.get("descriptionHtml")
                ),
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
