import pytest

from blc.config import load_config
from blc.errors import ConfigError
from blc.paths import config_path
from blc.selection import resolve_instance, use_instance
from blc.state import get_session_instance


@pytest.fixture(autouse=True)
def isolate_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("BLC_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("BLC_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("BLC_INSTANCE", raising=False)
    monkeypatch.delenv("DSH_SESSION_ID", raising=False)


@pytest.fixture
def config():
    path = config_path()
    path.parent.mkdir()
    path.write_text('''
[instances.first]
host = "first.test"
port = 12331
[instances.second]
host = "second.test"
port = 12332
[instances.third]
host = "third.test"
port = 12333
''', encoding="utf-8")
    return load_config()


def test_selection_precedence(config, monkeypatch):
    monkeypatch.setenv("DSH_SESSION_ID", "session")
    use_instance(config, "third")
    monkeypatch.setenv("BLC_INSTANCE", "second")
    assert resolve_instance(config, "first") == (config.instances["first"], "flag")
    assert resolve_instance(config, None) == (config.instances["second"], "env")
    monkeypatch.delenv("BLC_INSTANCE")
    assert resolve_instance(config, None) == (config.instances["third"], "session")


def test_single_explicit_and_single_implicit_have_distinct_sources():
    implicit = load_config()
    assert resolve_instance(implicit, None) == (next(iter(implicit.instances.values())), "implicit")
    path = config_path()
    path.parent.mkdir()
    path.write_text('[instances.gui]\nhost = "box.test"\nport = 12414\n', encoding="utf-8")
    explicit = load_config()
    assert resolve_instance(explicit, None) == (explicit.instances["gui"], "only")


def test_session_selection_is_isolated(config, monkeypatch):
    monkeypatch.setenv("DSH_SESSION_ID", "session-one")
    use_instance(config, "first")
    monkeypatch.setenv("DSH_SESSION_ID", "session-two")
    with pytest.raises(ConfigError):
        resolve_instance(config, None)
    use_instance(config, "second")
    assert resolve_instance(config, None)[0] == config.instances["second"]
    monkeypatch.setenv("DSH_SESSION_ID", "session-one")
    assert resolve_instance(config, None)[0] == config.instances["first"]


def test_deleted_instance_does_not_fall_back(config, monkeypatch):
    monkeypatch.setenv("DSH_SESSION_ID", "session")
    use_instance(config, "first")
    config.path.write_text('[instances.second]\nhost = "second.test"\nport = 12332\n', encoding="utf-8")
    config = load_config()
    with pytest.raises(ConfigError) as error:
        resolve_instance(config, None)
    assert error.value.details["instance"] == "first"
    assert error.value.details["instance_source"] == "session"


def _assert_choices(error, config):
    assert [(item["name"], item["host"], item["port"]) for item in error.details["instances"]] == [
        (instance.name, instance.host, instance.port) for instance in config.instances.values()
    ]


@pytest.mark.parametrize("source", ["flag", "env"])
def test_unknown_selected_instance_lists_configured_choices(config, monkeypatch, source):
    monkeypatch.setenv("DSH_SESSION_ID", "session")
    use_instance(config, "first")
    name = "not-configured"
    if source == "env":
        monkeypatch.setenv("BLC_INSTANCE", name)
    with pytest.raises(ConfigError) as error:
        resolve_instance(config, name if source == "flag" else None)
    _assert_choices(error.value, config)


def test_ambiguous_selection_lists_choices_and_hints(config):
    with pytest.raises(ConfigError) as error:
        resolve_instance(config, None)
    _assert_choices(error.value, config)
    hints = " ".join(error.value.details["hints"]).split()
    assert {"use", "-i", "BLC_INSTANCE"} <= set(hints)


def test_use_requires_session(config):
    with pytest.raises(ConfigError) as error:
        use_instance(config, "first")
    assert error.value.stage == "session"
    hints = " ".join(error.value.details["hints"]).split()
    assert {"-i", "BLC_INSTANCE"} <= set(hints)


def test_use_rejects_unknown_instance_without_writing(config, monkeypatch):
    monkeypatch.setenv("DSH_SESSION_ID", "session")
    use_instance(config, "first")
    with pytest.raises(ConfigError):
        use_instance(config, "not-configured")
    assert get_session_instance(("dsh", "session")) == "first"
