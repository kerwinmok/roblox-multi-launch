"""Data models for slots, processes, sessions, guard status, and install checks."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .errors import ConfigError

SLOT_ID_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}$")
DEFAULT_ROBLOX_URL = "https://www.roblox.com/home"


class SlotKind(str, Enum):
    """Supported launch sources for Roblox slots."""

    UWP = "uwp"
    WIN32_WEB = "win32_web"
    WIN32_APP = "win32_app"
    WIN32_URI = "win32_uri"


class SessionStatus(str, Enum):
    """Lifecycle status for a managed session slot."""

    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    ERROR = "error"


def validate_slot_id(slot_id: str) -> str:
    value = slot_id.strip()
    if not SLOT_ID_PATTERN.match(value):
        raise ConfigError(
            f"invalid slot id: {slot_id!r}",
            hint="use 1-48 letters, digits, hyphens, or underscores",
        )
    return value


@dataclass
class SlotConfig:
    """Persistent configuration for one launchable Roblox slot."""

    id: str
    name: str
    kind: SlotKind
    target_url: str = DEFAULT_ROBLOX_URL
    isolate_profile: bool = True
    profile_dir: str | None = None
    custom_path: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        self.id = validate_slot_id(self.id)
        self.name = self.name.strip()
        if not self.name:
            raise ConfigError(f"slot {self.id!r} needs a non-empty name")
        if not isinstance(self.kind, SlotKind):
            try:
                self.kind = SlotKind(self.kind)
            except ValueError as exc:
                valid = ", ".join(k.value for k in SlotKind)
                raise ConfigError(
                    f"unknown slot kind {self.kind!r} for slot {self.id!r}",
                    hint=f"valid kinds: {valid}",
                ) from exc
        if self.target_url is None:
            self.target_url = DEFAULT_ROBLOX_URL
        self.target_url = self.target_url.strip() or DEFAULT_ROBLOX_URL

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind.value,
            "target_url": self.target_url,
            "isolate_profile": self.isolate_profile,
            "profile_dir": self.profile_dir,
            "custom_path": self.custom_path,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> SlotConfig:
        if not isinstance(raw, dict):
            raise ConfigError("slot entry must be a JSON object")
        for key in ("id", "name", "kind"):
            if key not in raw:
                raise ConfigError(f"slot entry missing required field {key!r}")
        return cls(
            id=str(raw["id"]),
            name=str(raw["name"]),
            kind=raw["kind"],
            target_url=str(raw.get("target_url", DEFAULT_ROBLOX_URL)),
            isolate_profile=bool(raw.get("isolate_profile", True)),
            profile_dir=raw.get("profile_dir") or None,
            custom_path=raw.get("custom_path") or None,
            notes=str(raw.get("notes", "")),
        )


@dataclass
class ProcessInfo:
    """Snapshot of a running Roblox-related OS process."""

    pid: int
    name: str
    exe: str = ""
    started_at: float = 0.0
    slot_hint: str | None = None


@dataclass
class SessionState:
    """Live runtime state for a configured slot."""

    slot: SlotConfig
    status: SessionStatus = SessionStatus.STOPPED
    pids: list[int] = field(default_factory=list)
    roblox_pid: int | None = None
    browser_pid: int | None = None
    started_at: float | None = None
    last_error: str | None = None

    @property
    def uptime_seconds(self) -> float | None:
        if self.started_at is None or self.status not in (
            SessionStatus.STARTING,
            SessionStatus.RUNNING,
        ):
            return None
        return max(0.0, time.time() - self.started_at)


@dataclass
class GuardStatus:
    """State of the Windows singleton mutex/event guard."""

    active: bool
    held_names: list[str] = field(default_factory=list)
    already_held_by_other: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class InstallReport:
    """Auto-discovery results for Roblox builds and Chrome."""

    uwp_available: bool = False
    uwp_aumid: str | None = None
    uwp_install_dir: str | None = None
    win32_available: bool = False
    win32_exe: str | None = None
    chrome_available: bool = False
    chrome_exe: str | None = None
    warnings: list[str] = field(default_factory=list)
