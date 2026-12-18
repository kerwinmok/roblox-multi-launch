"""Local Windows session manager for running multiple Roblox instances."""

from .errors import (
    ConfigError,
    InvalidPathError,
    LauncherError,
    LaunchFailedError,
    NotInstalledError,
    PlatformUnsupportedError,
    PrivilegeError,
    SingletonGuardError,
    SlotAlreadyRunningError,
    SlotExistsError,
    SlotNotFoundError,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "ConfigError",
    "InvalidPathError",
    "LauncherError",
    "LaunchFailedError",
    "NotInstalledError",
    "PlatformUnsupportedError",
    "PrivilegeError",
    "SingletonGuardError",
    "SlotAlreadyRunningError",
    "SlotExistsError",
    "SlotNotFoundError",
]
