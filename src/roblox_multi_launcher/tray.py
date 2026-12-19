"""Optional system-tray integration using pystray and Pillow."""

from __future__ import annotations

import threading
from collections.abc import Callable


def is_tray_available() -> bool:
    """Return True if optional tray dependencies (pystray, Pillow) are installed."""
    try:
        import pystray  # noqa: F401
        from PIL import Image, ImageDraw  # noqa: F401
    except ImportError:
        return False
    return True


def _build_icon_image():
    from PIL import Image, ImageDraw

    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((4, 4, 60, 60), radius=12, fill=(30, 41, 59, 255))
    draw.rectangle((18, 18, 46, 46), outline=(56, 189, 248, 255), width=6)
    draw.rectangle((27, 27, 37, 37), fill=(248, 250, 252, 255))
    return img


class TrayController:
    """Runs a minimal tray icon so the GUI can hide while keeping the guard alive."""

    def __init__(
        self,
        on_show: Callable[[], None],
        on_unlock: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._on_show = on_show
        self._on_unlock = on_unlock
        self._on_quit = on_quit
        self._icon = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._icon is not None and self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.running:
            return True
        if not is_tray_available():
            return False

        import pystray

        menu = pystray.Menu(
            pystray.MenuItem("Show Manager", lambda icon, item: self._on_show(), default=True),
            pystray.MenuItem("Unlock Existing Roblox", lambda icon, item: self._on_unlock()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit (release guard)", lambda icon, item: self._on_quit()),
        )
        self._icon = pystray.Icon(
            "roblox-multi-launch",
            _build_icon_image(),
            "Roblox Multi-Launcher",
            menu,
        )
        self._thread = threading.Thread(target=self._icon.run, daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None
        self._thread = None
