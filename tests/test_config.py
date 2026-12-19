"""Unit tests for SlotStore and SlotConfig validation."""

from pathlib import Path

import pytest

from roblox_multi_launcher.config import SlotStore
from roblox_multi_launcher.errors import ConfigError, SlotExistsError, SlotNotFoundError
from roblox_multi_launcher.models import SlotConfig, SlotKind


def test_default_slots_created_when_missing(tmp_path: Path) -> None:
    store = SlotStore(config_path=tmp_path / "slots.json")
    slots = store.load()

    assert [s.id for s in slots] == ["slot-a", "slot-b"]
    assert slots[0].kind == SlotKind.UWP
    assert slots[1].kind == SlotKind.WIN32_WEB
    assert slots[1].isolate_profile is True
    assert store.config_path.is_file()


def test_add_get_remove_roundtrip(tmp_path: Path) -> None:
    store = SlotStore(config_path=tmp_path / "slots.json")
    store.load()

    slot_c = SlotConfig(id="slot-c", name="Alt Win32", kind=SlotKind.WIN32_APP)
    store.add(slot_c)

    loaded = store.get("slot-c")
    assert loaded.name == "Alt Win32"
    assert loaded.kind == SlotKind.WIN32_APP

    with pytest.raises(SlotExistsError):
        store.add(slot_c)

    store.remove("slot-c")
    with pytest.raises(SlotNotFoundError):
        store.get("slot-c")


def test_remove_missing_raises(tmp_path: Path) -> None:
    store = SlotStore(config_path=tmp_path / "slots.json")
    store.load()
    with pytest.raises(SlotNotFoundError):
        store.remove("does-not-exist")


def test_malformed_json_raises_config_error(tmp_path: Path) -> None:
    cfg = tmp_path / "slots.json"
    cfg.write_text("{not valid json", encoding="utf-8")
    store = SlotStore(config_path=cfg)
    with pytest.raises(ConfigError):
        store.load()


def test_duplicate_id_in_file_raises_config_error(tmp_path: Path) -> None:
    cfg = tmp_path / "slots.json"
    cfg.write_text(
        '{"slots": ['
        '{"id": "slot-a", "name": "One", "kind": "uwp"},'
        '{"id": "slot-a", "name": "Two", "kind": "win32_app"}'
        "]}",
        encoding="utf-8",
    )
    store = SlotStore(config_path=cfg)
    with pytest.raises(ConfigError):
        store.load()


def test_profile_dir_default_and_custom(tmp_path: Path) -> None:
    store = SlotStore(config_path=tmp_path / "slots.json", data_dir=tmp_path / "data")
    default_slot = SlotConfig(id="slot-b", name="Chrome", kind=SlotKind.WIN32_WEB)
    assert store.profile_dir_for(default_slot) == tmp_path / "data" / "profiles" / "slot-b"

    custom_dir = tmp_path / "custom-profile"
    custom_slot = SlotConfig(
        id="slot-c",
        name="Chrome Custom",
        kind=SlotKind.WIN32_WEB,
        profile_dir=str(custom_dir),
    )
    assert store.profile_dir_for(custom_slot) == custom_dir
