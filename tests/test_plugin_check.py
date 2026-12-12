"""Le bot signale un plugin installé mais périmé (Réparer le met à jour)."""

from bot import checks


def _install(data_dir, content: bytes):
    mod = data_dir / "mods" / "contents" / checks.TITLE_ID / "skyline"
    (mod / "exefs").mkdir(parents=True)
    (mod / "exefs" / "subsdk9").write_bytes(b"skyline")
    plug = mod / "romfs" / "skyline" / "plugins"
    plug.mkdir(parents=True)
    (plug / "libssbu_ai_telemetry.nro").write_bytes(content)


def test_outdated_plugin_is_flagged(tmp_path):
    shipped = (checks.app_root() / "plugin" / "prebuilt" / "plugins" / "libssbu_ai_telemetry.nro").read_bytes()
    _install(tmp_path / "old", b"ancien plugin")
    _install(tmp_path / "new", shipped)
    assert checks.plugin_up_to_date(tmp_path / "old") is False
    assert checks.plugin_up_to_date(tmp_path / "new") is True
    old = next(c for c in checks.run_checks(True, str(tmp_path / "old"), None) if c.name.startswith("Plugin"))
    assert not old.ok and old.fix == "plugin" and "ancienne version" in old.detail
    new = next(c for c in checks.run_checks(True, str(tmp_path / "new"), None) if c.name.startswith("Plugin"))
    assert new.ok
