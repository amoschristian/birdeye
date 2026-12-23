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
    # Sender names that are the owner, per app; used for server-side mine marking.
    selfSenders: list[str] = field(default_factory=list)
    mutedGuilds: list[str] = field(default_factory=list)

    def is_muted_guild(self, guild_id) -> bool:
        cleaned = str(guild_id or "").strip()
        if not cleaned:
            return False
        return cleaned in self.mutedGuilds

    def is_self_sender(self, sender: str) -> bool:
        cleaned = str(sender or "").strip().casefold()
        if not cleaned:
            return False
        return any(
            cleaned == str(name).strip().casefold()
            for name in self.selfSenders
            if str(name).strip()
        )


@dataclass
class OlympusConfig:
    """Where Birdeye reads its payroll-error status from."""

    enabled: bool = False
    url: str = "http://127.0.0.1:9733"
    intervalSeconds: int = 60
    range: str = "24h"
    env: str = "prod,uat"  # comma-separated; Olympus splits it server-side


@dataclass
class TtsConfig:
    """Local Piper text-to-speech for spoken todo proposals."""

    enabled: bool = False
    voice: str = "en_US-bryce-medium"
    binary: str = ""
    sink: str = ""
    fx: bool = False
    duck_spotify: bool = False


@dataclass
class ArgusConfig:
    """Where Birdeye reads its payroll pull requests from (Argus)."""

    enabled: bool = False
    url: str = "http://127.0.0.1:9735"
    intervalSeconds: int = 60


class Config:
    def __init__(self, path: str | Path = CONFIG_PATH):
        self._path = str(path)
        self.apps: dict[str, AppConfig] = {}
        self.argus: ArgusConfig | None = None
        self.olympus: OlympusConfig | None = None
        self.tts: TtsConfig | None = None

    def load(self):
        try:
            with open(self._path) as f:
                raw = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError) as e:
            logger.warning(f"Cannot load config: {e}. Using empty config.")
            self.apps = {}
            self.argus = None
            self.olympus = None
            self.tts = None
            return

        argus = raw.get("argus")
        self.argus = ArgusConfig()
        if isinstance(argus, dict):
            self.argus = ArgusConfig(
                enabled=argus.get("enabled", False),
                url=argus.get("url", "http://127.0.0.1:9735"),
                intervalSeconds=int(argus.get("intervalSeconds", 60)),
            )

        olympus = raw.get("olympus")
        self.olympus = OlympusConfig()
        if isinstance(olympus, dict):
            self.olympus = OlympusConfig(
                enabled=olympus.get("enabled", False),
                url=olympus.get("url", "http://127.0.0.1:9733"),
                intervalSeconds=int(olympus.get("intervalSeconds", 60)),
                range=olympus.get("range", "24h"),
                env=olympus.get("env", "prod,uat"),
            )

        tts = raw.get("tts")
        self.tts = TtsConfig()
        if isinstance(tts, dict):
            self.tts = TtsConfig(
                enabled=tts.get("enabled", False),
                voice=tts.get("voice", "en_US-bryce-medium"),
                binary=tts.get("binary", ""),
                sink=tts.get("sink", ""),
                fx=bool(tts.get("fx", False)),
                duck_spotify=bool(tts.get("duckSpotify", False)),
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
                selfSenders=app_data.get("selfSenders", []),
                mutedGuilds=[
                    str(v).strip()
                    for v in (app_data.get("mutedGuilds") or [])
                    if str(v).strip()
                ],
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
                "selfSenders": a.selfSenders,
            }
            for a in self.get_enabled()
        ]


config = Config()
