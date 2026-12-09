import json
import logging
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"


@dataclass
class AppConfig:
    id: str
    name: str
    type: str  # "browser" or "native"
    urlPattern: Optional[str] = None
    domain: Optional[str] = None
    windowClass: Optional[str] = None
    desktopId: Optional[str] = None  # .desktop file ID for gtk-launch (Wayland native apps)
    matchKeywords: list[str] = field(default_factory=list)  # for matching D-Bus notifications by title/body
    # Rooms of this app that get their own view instead of the primary channel.
    # [{key, label, rooms: [room name]}]
    roomGroups: list[dict] = field(default_factory=list)
    group: str = ""  # "work" or "personal" for sidebar grouping
    icon: str = "🔔"
    sound: str = "default"
    enabled: bool = True


@dataclass
class TrackedRepo:
    """One watched repository and the paths that mean payroll in it."""

    name: str  # "workspace/repo"
    pathPatterns: list[str] = field(default_factory=list)  # substring match on changed paths


@dataclass
class PayrollTrackerConfig:
    """What the payroll tracker polls, and what it counts as payroll."""

    enabled: bool = False
    repos: list[TrackedRepo] = field(default_factory=list)
    intervalSeconds: int = 300
    lookbackDays: int = 14
    # Defaults for a repository that does not declare its own path patterns:
    # the three repos keep payroll in different places.
    pathPatterns: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)  # substring match on title/description/branch
    jev: bool = True  # ask Jev about PRs the rules did not match
    jevThreshold: float = 0.6


@dataclass
class MailErrorsConfig:
    """Which mailbox folders feed the error analytics board."""

    enabled: bool = False
    host: str = "imap.gmail.com"
    port: int = 993
    login: str = ""
    passwordFile: str = ""  # read at poll time, never logged
    folders: list[str] = field(default_factory=list)
    intervalSeconds: int = 600
    backfillDays: int = 14
    # Subject substrings whose mail is not an error worth tracking: content-free
    # log lines the relay forwards with no stack or request.
    ignoreSubjects: list[str] = field(default_factory=list)


class Config:
    def __init__(self, path: str | Path = CONFIG_PATH):
        self._path = str(path)
        self.apps: dict[str, AppConfig] = {}
        self.payroll_tracker: PayrollTrackerConfig | None = None
        self.mail_errors: MailErrorsConfig | None = None

    def load(self):
        try:
            with open(self._path) as f:
                raw = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError) as e:
            logger.warning(f"Cannot load config: {e}. Using empty config.")
            self.apps = {}
            self.payroll_tracker = None
            self.mail_errors = None
            return

        tracker = raw.get("payrollTracker")
        self.payroll_tracker = None
        if isinstance(tracker, dict):
            default_paths = tracker.get("pathPatterns", [])
            self.payroll_tracker = PayrollTrackerConfig(
                enabled=tracker.get("enabled", False),
                repos=[
                    TrackedRepo(
                        name=entry if isinstance(entry, str) else entry.get("name", ""),
                        pathPatterns=(
                            default_paths
                            if isinstance(entry, str)
                            else entry.get("pathPatterns", default_paths)
                        ),
                    )
                    for entry in tracker.get("repos", [])
                    if (entry if isinstance(entry, str) else entry.get("name"))
                ],
                intervalSeconds=int(tracker.get("intervalSeconds", 300)),
                lookbackDays=int(tracker.get("lookbackDays", 14)),
                pathPatterns=default_paths,
                keywords=tracker.get("keywords", []),
                jev=tracker.get("jev", True),
                jevThreshold=float(tracker.get("jevThreshold", 0.6)),
            )

        mail = raw.get("mailErrors")
        self.mail_errors = None
        if isinstance(mail, dict):
            self.mail_errors = MailErrorsConfig(
                enabled=mail.get("enabled", False),
                host=mail.get("host", "imap.gmail.com"),
                port=int(mail.get("port", 993)),
                login=mail.get("login", ""),
                passwordFile=mail.get("passwordFile", ""),
                folders=mail.get("folders", []),
                intervalSeconds=int(mail.get("intervalSeconds", 600)),
                backfillDays=int(mail.get("backfillDays", 14)),
                ignoreSubjects=mail.get("ignoreSubjects", []),
            )

        apps_raw = raw.get("apps", {})
        for app_id, app_data in apps_raw.items():
            self.apps[app_id] = AppConfig(
                id=app_id,
                name=app_data.get("name", app_id),
                type=app_data.get("type", "browser"),
                urlPattern=app_data.get("urlPattern"),
                domain=app_data.get("domain"),
                windowClass=app_data.get("windowClass"),
                desktopId=app_data.get("desktopId"),
                matchKeywords=app_data.get("matchKeywords", []),
                roomGroups=app_data.get("roomGroups", []),
                group=app_data.get("group", ""),
                icon=app_data.get("icon", "🔔"),
                sound=app_data.get("sound", "default"),
                enabled=app_data.get("enabled", True),
            )
        logger.info(f"Loaded {len(self.apps)} app config(s)")

    def get(self, app_id: str) -> AppConfig | None:
        return self.apps.get(app_id)

    def get_enabled(self) -> list[AppConfig]:
        return [a for a in self.apps.values() if a.enabled]

    def get_by_url(self, url: str) -> AppConfig | None:
        """Match a URL against known urlPatterns (for extension tab matching)."""
        for app in self.apps.values():
            if app.urlPattern and app.urlPattern in url:
                return app
        return None

    def to_dict(self) -> list[dict]:
        return [
            {
                "id": a.id,
                "name": a.name,
                "type": a.type,
                "group": a.group,
                "icon": a.icon,
                "sound": a.sound,
                "enabled": a.enabled,
                "roomGroups": a.roomGroups,
            }
            for a in self.get_enabled()
        ]


config = Config()
