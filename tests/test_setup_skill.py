from pathlib import Path

import pytest

from blc import skill
from blc.errors import LocalError


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    source = tmp_path / "bundle"
    (source / "examples").mkdir(parents=True)
    (source / "SKILL.md").write_text("skill v1", encoding="utf-8")
    (source / "examples" / "old.bin").write_bytes(b"\x00\xff")
    monkeypatch.setattr(skill, "_bundle", lambda: source)
    return source


def test_fresh_install_copies_nested_files(tmp_path, bundle):
    dest = tmp_path / "custom" / "blc"
    result = skill.install_skill("dsh", dest=dest)
    expected = {p.relative_to(bundle).as_posix(): p.read_bytes() for p in bundle.rglob("*") if p.is_file()}
    assert Path(result["path"]) == dest
    assert not result["replaced"]
    assert set(result["files"]) == expected.keys()
    for name, data in expected.items():
        assert (dest / name).read_bytes() == data


def test_clean_install_is_replaced_by_new_bundle(tmp_path, bundle):
    dest = tmp_path / "blc"
    skill.install_skill("dsh", dest=dest)
    (bundle / "examples" / "old.bin").unlink()
    (bundle / "SKILL.md").write_text("skill v2", encoding="utf-8")
    result = skill.install_skill("dsh", dest=dest)
    assert result["replaced"]
    assert not (dest / "examples" / "old.bin").exists()
    assert (dest / "SKILL.md").read_bytes() == (bundle / "SKILL.md").read_bytes()


@pytest.mark.parametrize("change", ["unmanaged", "modified", "added", "removed"])
def test_conflicts_preserve_local_tree(tmp_path, bundle, change):
    dest = tmp_path / "blc"
    if change == "unmanaged":
        dest.mkdir()
        (dest / "SKILL.md").write_bytes((bundle / "SKILL.md").read_bytes())
    else:
        skill.install_skill("dsh", dest=dest)
        if change == "modified":
            (dest / "SKILL.md").write_text("local edit", encoding="utf-8")
        elif change == "added":
            (dest / "examples" / "notes.txt").write_text("local notes", encoding="utf-8")
        else:
            (dest / "examples" / "old.bin").unlink()
    before = {p: p.read_bytes() for p in dest.rglob("*") if p.is_file()}
    with pytest.raises(LocalError, match="--force") as error:
        skill.install_skill("dsh", dest=dest)
    assert error.value.stage == "install"
    assert {p: p.read_bytes() for p in dest.rglob("*") if p.is_file()} == before


def test_force_replaces_conflict(tmp_path, bundle):
    dest = tmp_path / "blc"
    dest.mkdir()
    notes = dest / "notes.txt"
    notes.touch()
    assert skill.install_skill("dsh", dest=dest, force=True)["replaced"]
    assert not notes.exists()
    assert (dest / "SKILL.md").read_bytes() == (bundle / "SKILL.md").read_bytes()


@pytest.mark.parametrize(
    "target, env, root",
    [
        ("dsh", None, ".agents"),
        ("dsh", "DSH_AGENTS_HOME", "custom-dsh"),
        ("codex", None, ".codex"),
        ("codex", "CODEX_HOME", "custom-codex"),
        ("claude", None, ".claude"),
        ("opencode", None, ".agents"),
    ],
)
def test_host_path_and_real_bundle(tmp_path, monkeypatch, target, env, root):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("DSH_AGENTS_HOME", raising=False)
    monkeypatch.delenv("CODEX_HOME", raising=False)
    if env:
        monkeypatch.setenv(env, str(tmp_path / root))
    result = skill.install_skill(target)
    dest = tmp_path / root / "skills" / "blc"
    assert Path(result["path"]) == dest
    assert (dest / "SKILL.md").read_bytes() == skill._bundle().joinpath("SKILL.md").read_bytes()


def test_failed_swap_restores_previous_install(tmp_path, bundle, monkeypatch):
    dest = tmp_path / "blc"
    skill.install_skill("dsh", dest=dest)
    previous = (dest / "SKILL.md").read_bytes()
    (bundle / "SKILL.md").write_text("new version", encoding="utf-8")
    rename = Path.rename

    def fail_staged_rename(source, target):
        if source.name == "skill" and target == dest:
            raise OSError("simulated swap failure")
        return rename(source, target)

    monkeypatch.setattr(Path, "rename", fail_staged_rename)
    with pytest.raises(LocalError, match="simulated swap failure") as error:
        skill.install_skill("dsh", dest=dest)
    assert error.value.stage == "install"
    assert (dest / "SKILL.md").read_bytes() == previous
    assert set(tmp_path.iterdir()) == {dest, bundle}

def test_reinstall_through_symlink_keeps_the_link(tmp_path, bundle):
    real = tmp_path / "dotfiles" / "blc"
    real.parent.mkdir()
    skill.install_skill("dsh", dest=real)
    link = tmp_path / "skills" / "blc"
    link.parent.mkdir()
    link.symlink_to(real, target_is_directory=True)
    (bundle / "SKILL.md").write_text("skill v2", encoding="utf-8")

    skill.install_skill("dsh", dest=link)

    assert link.is_symlink()
    assert (real / "SKILL.md").read_text(encoding="utf-8") == "skill v2"

