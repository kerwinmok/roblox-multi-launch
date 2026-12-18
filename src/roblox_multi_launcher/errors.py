"""Typed exception hierarchy for launcher operations."""


class LauncherError(Exception):
    """Base error with an optional user-facing hint."""

    def __init__(self, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def format_user_message(self) -> str:
        if self.hint:
            return f"{self.message}\nHint: {self.hint}"
        return self.message


class PlatformUnsupportedError(LauncherError):
    """Raised when a Windows-only operation is invoked on another OS."""


class ConfigError(LauncherError):
    """Raised when slot configuration is invalid or unreadable."""


class SlotNotFoundError(LauncherError):
    """Raised when referencing a slot ID that does not exist."""


class SlotExistsError(LauncherError):
    """Raised when creating a slot whose ID is already configured."""


class SlotAlreadyRunningError(LauncherError):
    """Raised when trying to launch a slot that already has live processes."""


class NotInstalledError(LauncherError):
    """Raised when Roblox or a required launcher browser is not found."""


class InvalidPathError(LauncherError):
    """Raised when a user-provided executable path does not exist or is invalid."""


class PrivilegeError(LauncherError):
    """Raised when Windows denies access to inspect or close a process/handle."""


class SingletonGuardError(LauncherError):
    """Raised when acquiring or releasing the Roblox singleton guard fails."""


class LaunchFailedError(LauncherError):
    """Raised when spawning a Roblox client or browser session fails."""
