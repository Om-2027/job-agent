import sqlite3
from datetime import datetime
from pathlib import Path

from job_agent.discovery import identify_job_portal, validate_public_job_url


DEFAULT_DB_PATH = Path("data/job_agent.sqlite3")


class Store:
    def __init__(self, path=DEFAULT_DB_PATH):
        self.path = Path(path)
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(self.path))
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                board TEXT NOT NULL,
                title TEXT NOT NULL,
                company TEXT NOT NULL,
                location TEXT NOT NULL,
                url TEXT NOT NULL,
                description TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS applications (
                job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
                status TEXT NOT NULL DEFAULT 'saved',
                notes TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS study_tasks (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                due_at TEXT NOT NULL,
                details TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS job_queue (
                id INTEGER PRIMARY KEY,
                url TEXT NOT NULL UNIQUE,
                portal TEXT NOT NULL,
                source TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'queued',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS applicant_profile (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                first_name TEXT NOT NULL DEFAULT '',
                last_name TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                city TEXT NOT NULL DEFAULT '',
                linkedin_url TEXT NOT NULL DEFAULT '',
                website_url TEXT NOT NULL DEFAULT ''
            );
            """
        )
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.commit()

    def get_applicant_profile(self):
        row = self.connection.execute(
            """
            SELECT first_name, last_name, email, phone, city,
                   linkedin_url, website_url
            FROM applicant_profile
            WHERE id = 1
            """
        ).fetchone()
        profile = (
            dict(row)
            if row
            else {
                "first_name": "",
                "last_name": "",
                "email": "",
                "phone": "",
                "city": "",
                "linkedin_url": "",
                "website_url": "",
            }
        )
        profile["full_name"] = " ".join(
            part for part in (profile["first_name"], profile["last_name"]) if part
        )
        return profile

    def save_applicant_profile(
        self,
        first_name="",
        last_name="",
        email="",
        phone="",
        city="",
        linkedin_url="",
        website_url="",
    ):
        linkedin_url = linkedin_url.strip()
        website_url = website_url.strip()
        if linkedin_url:
            validate_public_job_url(linkedin_url)
        if website_url:
            validate_public_job_url(website_url)
        values = (
            first_name.strip(),
            last_name.strip(),
            email.strip(),
            phone.strip(),
            city.strip(),
            linkedin_url,
            website_url,
        )
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO applicant_profile (
                    id, first_name, last_name, email, phone, city,
                    linkedin_url, website_url
                )
                VALUES (1, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    first_name=excluded.first_name,
                    last_name=excluded.last_name,
                    email=excluded.email,
                    phone=excluded.phone,
                    city=excluded.city,
                    linkedin_url=excluded.linkedin_url,
                    website_url=excluded.website_url
                """,
                values,
            )

    def close(self):
        self.connection.close()

    def add_source(self, name, content):
        if not name.strip() or not content.strip():
            raise ValueError("Source name and content are required")
        cursor = self.connection.execute(
            "INSERT INTO sources (name, content) VALUES (?, ?)",
            (name.strip(), content.strip()),
        )
        self.connection.commit()
        return cursor.lastrowid

    def list_sources(self):
        return [
            dict(row)
            for row in self.connection.execute(
                "SELECT id, name, content, created_at FROM sources ORDER BY id DESC"
            )
        ]

    def delete_source(self, source_id):
        self.connection.execute("DELETE FROM sources WHERE id = ?", (source_id,))
        self.connection.commit()

    def upsert_jobs(self, jobs):
        with self.connection:
            for job in jobs:
                job_url = validate_public_job_url(job["url"])
                self.connection.execute(
                    """
                    INSERT INTO jobs (id, board, title, company, location, url, description)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        board=excluded.board, title=excluded.title,
                        company=excluded.company, location=excluded.location,
                        url=excluded.url, description=excluded.description,
                        updated_at=CURRENT_TIMESTAMP
                    """,
                    (
                        job["id"],
                        job["board"],
                        job["title"],
                        job["company"],
                        job["location"],
                        job["url"],
                        job["description"],
                    ),
                )
                self.connection.execute(
                    "INSERT OR IGNORE INTO applications (job_id) VALUES (?)",
                    (job["id"],),
                )
                self.connection.execute(
                    """
                    INSERT OR IGNORE INTO job_queue (url, portal, source, title, status)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        job_url,
                        identify_job_portal(job_url),
                        job["board"],
                        job["title"],
                        (
                            "queued"
                            if identify_job_portal(job_url) != "unknown"
                            else "needs_review"
                        ),
                    ),
                )

    def add_job_link(self, url, source="manual", title=""):
        job_url = validate_public_job_url(url)
        portal = identify_job_portal(job_url)
        status = "queued" if portal != "unknown" else "needs_review"
        with self.connection:
            cursor = self.connection.execute(
                """
                INSERT OR IGNORE INTO job_queue (url, portal, source, title, status)
                VALUES (?, ?, ?, ?, ?)
                """,
                (job_url, portal, source.strip(), title.strip(), status),
            )
        queued = self.connection.execute(
            "SELECT * FROM job_queue WHERE url = ?", (job_url,)
        ).fetchone()
        if cursor.rowcount == 0:
            return dict(queued), False
        return dict(queued), True

    def list_job_queue(self):
        return [
            dict(row)
            for row in self.connection.execute(
                """
                SELECT id, url, portal, source, title, status, notes, created_at, updated_at
                FROM job_queue
                ORDER BY CASE status WHEN 'queued' THEN 0
                                     WHEN 'needs_review' THEN 1
                                     ELSE 2 END,
                         created_at DESC
                """
            )
        ]

    def update_job_queue(self, queue_id, status, notes=""):
        allowed_statuses = {
            "queued",
            "needs_review",
            "reviewed",
            "applied",
            "dismissed",
        }
        if status not in allowed_statuses:
            raise ValueError(f"status must be one of {sorted(allowed_statuses)}")
        with self.connection:
            cursor = self.connection.execute(
                """
                UPDATE job_queue
                SET status = ?, notes = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (status, notes.strip(), queue_id),
            )
        if cursor.rowcount == 0:
            raise ValueError(f"Queued job {queue_id} does not exist")

    def list_jobs(self):
        return [
            dict(row)
            for row in self.connection.execute(
                """
                SELECT j.*, a.status, a.notes, a.updated_at AS application_updated_at
                FROM jobs AS j
                LEFT JOIN applications AS a ON a.job_id = j.id
                ORDER BY j.updated_at DESC, j.title
                """
            )
        ]

    def update_application(self, job_id, status, notes=""):
        allowed_statuses = {"saved", "reviewed", "applied", "rejected"}
        if status not in allowed_statuses:
            raise ValueError(f"status must be one of {sorted(allowed_statuses)}")
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO applications (job_id, status, notes)
                VALUES (?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status=excluded.status, notes=excluded.notes,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (job_id, status, notes.strip()),
            )

    def add_study_task(self, title, due_at, details=""):
        if not title.strip():
            raise ValueError("Task title is required")
        try:
            parsed_due_at = datetime.fromisoformat(due_at)
        except ValueError as error:
            raise ValueError("Deadline must be an ISO 8601 date and time") from error
        if parsed_due_at.tzinfo is None or parsed_due_at.utcoffset() is None:
            raise ValueError("Deadline must include a timezone offset")
        cursor = self.connection.execute(
            "INSERT INTO study_tasks (title, due_at, details) VALUES (?, ?, ?)",
            (title.strip(), parsed_due_at.isoformat(), details.strip()),
        )
        self.connection.commit()
        return cursor.lastrowid

    def list_study_tasks(self):
        return [
            dict(row)
            for row in self.connection.execute(
                """
                SELECT id, title, due_at, details, status, created_at
                FROM study_tasks
                ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, due_at
                """
            )
        ]

    def complete_study_task(self, task_id):
        self.connection.execute(
            "UPDATE study_tasks SET status = 'done' WHERE id = ?", (task_id,)
        )
        self.connection.commit()
