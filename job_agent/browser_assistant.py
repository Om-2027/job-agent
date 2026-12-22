import queue
import re
import threading

from job_agent.discovery import identify_job_portal, validate_public_job_url


SUPPORTED_PORTALS = {"greenhouse", "lever", "ashby"}
SUPPORTED_INPUT_TYPES = {"", "text", "email", "tel", "url"}


def _normalized_hint(value):
    value = re.sub(r"([a-z])([A-Z])", r"\1 \2", value or "")
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def profile_key_for_field(field):
    input_type = (field.get("type") or "").casefold()
    if input_type not in SUPPORTED_INPUT_TYPES:
        return None
    if field.get("readonly") or field.get("disabled"):
        return None

    autocomplete = _normalized_hint(field.get("autocomplete", ""))
    label = _normalized_hint(field.get("label", ""))
    aria_label = _normalized_hint(field.get("aria_label", ""))
    if not (label or aria_label or autocomplete):
        return None
    hints = _normalized_hint(" ".join((label, aria_label)))

    if autocomplete == "given name" or re.search(
        r"\b(first|given) name\b", hints
    ):
        return "first_name"
    if autocomplete == "family name" or re.search(
        r"\b(last|family) name\b", hints
    ):
        return "last_name"
    if autocomplete == "name" or re.search(
        r"\b(full|applicant) name\b", hints
    ) or label == "name":
        return "full_name"
    if autocomplete == "email" or input_type == "email" or re.search(
        r"\bemail\b", hints
    ):
        return "email"
    if autocomplete == "tel" or input_type == "tel" or re.search(
        r"\b(phone|telephone|mobile number)\b", hints
    ):
        return "phone"
    if re.search(r"\blink(?:ed)?\s*in\b", hints):
        return "linkedin_url"
    if re.search(r"\b(portfolio|personal website|website|web site)\b", hints):
        return "website_url"
    if autocomplete == "address level2" or re.search(r"\b(city|town)\b", hints):
        return "city"
    return None


def fill_supported_fields(page, profile):
    from playwright.sync_api import Error as PlaywrightError

    fields = page.locator("input, textarea")
    filled = []
    errors = []
    skipped_existing = 0

    for index in range(fields.count()):
        element = fields.nth(index)
        if not element.is_visible() or element.is_disabled():
            continue
        attributes = element.evaluate(
            """element => {
                const referencedLabels = (
                    element.getAttribute("aria-labelledby") || ""
                )
                    .split(/\\s+/)
                    .map(id => document.getElementById(id))
                    .filter(label => label)
                    .map(label => label.textContent || "");
                return {
                    type: element.tagName.toLowerCase() === "textarea"
                        ? "text"
                        : element.type || "",
                    autocomplete: element.autocomplete || "",
                    label: Array.from(element.labels || [])
                        .map(label => label.textContent || "")
                        .concat(referencedLabels)
                        .join(" "),
                    aria_label: element.getAttribute("aria-label") || "",
                    placeholder: element.getAttribute("placeholder") || "",
                    name: element.getAttribute("name") || "",
                    id: element.id || "",
                    readonly: Boolean(element.readOnly),
                    disabled: Boolean(element.disabled)
                };
            }"""
        )
        key = profile_key_for_field(attributes)
        value = profile.get(key, "").strip() if key else ""
        if not value:
            continue
        if element.input_value():
            skipped_existing += 1
            continue
        label = (
            attributes["label"].strip()
            or attributes["aria_label"].strip()
            or attributes["autocomplete"].strip()
            or attributes["name"].strip()
            or f"field {index + 1}"
        )
        try:
            element.fill(value)
        except PlaywrightError as error:
            errors.append({"field": label, "message": str(error)})
        else:
            filled.append(label)

    return {
        "filled": filled,
        "errors": errors,
        "skipped_existing": skipped_existing,
    }


class BrowserAssistant:
    def __init__(self, url, portal):
        self.url = validate_public_job_url(url)
        self.portal = portal
        if portal not in SUPPORTED_PORTALS or identify_job_portal(self.url) != portal:
            raise ValueError("The visible helper supports only verified ATS URLs")

        self._commands = queue.Queue()
        self._lock = threading.Lock()
        self._status = {
            "state": "starting",
            "message": "Starting a normal visible Chromium browser.",
            "url": self.url,
            "last_result": None,
        }
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def get_status(self):
        with self._lock:
            return dict(self._status)

    def fill(self, profile):
        with self._lock:
            if self._status["state"] != "open":
                raise RuntimeError("The browser helper is not ready to fill fields")
            self._status["state"] = "filling"
            self._status["message"] = "Filling blank, supported profile fields."
        self._commands.put(("fill", dict(profile)))

    def stop(self):
        with self._lock:
            state = self._status["state"]
            if state in {"closed", "error", "stopping"}:
                return
            self._status["state"] = "stopping"
            self._status["message"] = "Closing the visible browser."
        self._commands.put(("stop", None))

    def _set_status(self, state, message, last_result=None):
        with self._lock:
            self._status.update(
                {
                    "state": state,
                    "message": message,
                    "last_result": last_result,
                }
            )

    def _run(self):
        try:
            from playwright.sync_api import Error as PlaywrightError
            from playwright.sync_api import sync_playwright
        except ModuleNotFoundError:
            self._set_status(
                "error",
                "Playwright is missing. Install project requirements, then run "
                "`python -m playwright install chromium`.",
            )
            return

        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=False)
                page = browser.new_page()
                page.goto(self.url, wait_until="domcontentloaded", timeout=30000)
                if identify_job_portal(page.url) != self.portal:
                    self._set_status(
                        "needs_review",
                        "The page redirected outside its verified ATS portal. "
                        "Autofill is disabled for this page.",
                    )
                else:
                    self._set_status(
                        "open",
                        "Visible browser is ready. Review the page and handle "
                        "any challenge yourself before requesting autofill.",
                    )

                while True:
                    try:
                        command, payload = self._commands.get(timeout=0.5)
                    except queue.Empty:
                        if page.is_closed():
                            break
                        continue

                    if command == "stop":
                        break
                    if command == "fill":
                        if identify_job_portal(page.url) != self.portal:
                            self._set_status(
                                "needs_review",
                                "The current page is outside its verified ATS "
                                "portal. Autofill is disabled.",
                            )
                            continue
                        result = fill_supported_fields(page, payload)
                        self._set_status(
                            "open",
                            "Autofill finished. Review every field; nothing "
                            "was submitted.",
                            last_result=result,
                        )
                browser.close()
                self._set_status("closed", "The visible browser is closed.")
        except PlaywrightError as error:
            self._set_status(
                "error",
                "The visible browser stopped with a Playwright error: "
                f"{error}. If Chromium is missing, run "
                "`python -m playwright install chromium`.",
            )
