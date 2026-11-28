from types import SimpleNamespace

import pytest

from blc import paths
from blc.config import load_config
from blc.errors import ConfigError


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    monkeypatch.setenv("BLC_CONFIG_DIR", str(tmp_path / "config"))
    return paths.config_path()


def test_missing_config_is_implicit_without_writing(config_file):
    config = load_config()
    assert config.path == config_file
    assert config.implicit
    (instance,) = config.instances.values()
    assert instance.launch is None
    assert not config_file.parent.exists()


def test_explicit_config_preserves_order_and_argv(tmp_path):
    path = tmp_path / "manual.toml"
    path.write_text('''
[instances.zeta]
host = "blender.test"
port = 10314
launch = ["/path with spaces/blender", "--background", "场景.blend"]

[instances.alpha]
host = "another.test"
port = 10315
''', encoding="utf-8")
    config = load_config(path)
    assert config.path == path
    assert not config.implicit
    assert list(config.instances) == ["zeta", "alpha"]
    zeta, alpha = config.instances.values()
    assert (zeta.name, zeta.host, zeta.port, zeta.launch) == (
        "zeta", "blender.test", 10314, ("/path with spaces/blender", "--background", "场景.blend"),
    )
    assert alpha.launch is None


@pytest.mark.parametrize("contents", [b"", b"[instances]", b"instances = []", b"[instances", b"\xff"],
                         ids=["empty-file", "empty-table", "not-table", "invalid-toml", "invalid-utf8"])
def test_bad_config_does_not_fall_back(config_file, contents):
    config_file.parent.mkdir()
    config_file.write_bytes(contents)
    with pytest.raises(ConfigError) as error:
        load_config()
    assert error.value.stage == "config"
    assert error.value.details["path"] == str(config_file)


def test_unreadable_config_does_not_fall_back(config_file):
    config_file.mkdir(parents=True)
    with pytest.raises(ConfigError) as error:
        load_config()
    assert error.value.stage == "config"


@pytest.mark.parametrize("entry", [
    "broken = true",
    'broken = { port = 10314 }',
    'broken = { host = "box" }',
    'broken = { host = "", port = 10314 }',
    'broken = { host = 12, port = 10314 }',
    'broken = { host = "box", port = true }',
    'broken = { host = "box", port = 0 }',
    'broken = { host = "box", port = 65536 }',
    'broken = { host = "box", port = 10314, launch = "blender" }',
    'broken = { host = "box", port = 10314, launch = [] }',
    'broken = { host = "box", port = 10314, launch = ["blender", 3] }',
], ids=["not-table", "missing-host", "missing-port", "empty-host", "not-string-host", "bool-port",
        "low-port", "high-port", "string-launch", "empty-launch", "mixed-launch"])
def test_invalid_entry_names_instance(config_file, entry):
    config_file.parent.mkdir()
    config_file.write_text("[instances]\n" + entry, encoding="utf-8")
    with pytest.raises(ConfigError) as error:
        load_config()
    assert error.value.stage == "config"
    assert "broken" in error.value.message


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
def test_platform_directories(tmp_path, monkeypatch, platform):
    for category in ("CONFIG", "CACHE", "STATE"):
        monkeypatch.delenv(f"BLC_{category}_DIR", raising=False)
    monkeypatch.setattr(paths, "sys", SimpleNamespace(platform=platform))
    for variable in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(variable, str(tmp_path / variable))
    if platform == "win32":
        assert paths.config_dir().is_relative_to(tmp_path / "APPDATA")
        assert paths.cache_dir().is_relative_to(tmp_path / "LOCALAPPDATA")
        assert paths.state_dir().is_relative_to(tmp_path / "LOCALAPPDATA")
    else:
        assert paths.config_dir().is_relative_to(tmp_path / "XDG_CONFIG_HOME")
        assert paths.cache_dir().is_relative_to(tmp_path / "XDG_CACHE_HOME")
        assert paths.state_dir().is_relative_to(tmp_path / "XDG_STATE_HOME")


def test_directory_overrides(tmp_path, monkeypatch):
    for category, locate in (("CONFIG", paths.config_dir), ("CACHE", paths.cache_dir), ("STATE", paths.state_dir)):
        directory = tmp_path / category
        monkeypatch.setenv(f"BLC_{category}_DIR", str(directory))
        assert locate() == directory
