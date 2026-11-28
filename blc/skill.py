"""Install the bundled blc skill into a host's user skill directory."""

import hashlib
import json
import os
import tempfile
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path

from .errors import LocalError

_MANIFEST = ".blc-managed.json"
TARGETS = ("dsh", "codex", "claude", "opencode")


def _default_dest(target: str) -> Path:
    home = Path.home()
    root = {
        "dsh": os.environ.get("DSH_AGENTS_HOME") or home / ".agents",
        "codex": os.environ.get("CODEX_HOME") or home / ".codex",
        "claude": home / ".claude",
        "opencode": home / ".agents",
    }[target]
    return Path(root) / "skills" / "blc"


def _bundle() -> Traversable:
    return files("blc").joinpath("skills", "blc")


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _stage(source: Traversable, staged: Path) -> dict[str, str]:
    """Copy the bundled tree into ``staged``; return relative path -> sha256."""
    staged.mkdir()
    hashes = {}
    for entry in source.iterdir():
        if entry.is_dir():
            for name, digest in _stage(entry, staged / entry.name).items():
                hashes[f"{entry.name}/{name}"] = digest
        else:
            data = entry.read_bytes()
            (staged / entry.name).write_bytes(data)
            hashes[entry.name] = _hash(data)
    return hashes


def _is_unmodified(path: Path) -> bool:
    """True when ``path`` is a blc install whose files match its manifest."""
    marker = path / _MANIFEST
    if not marker.is_file():
        return False
    try:
        recorded = json.loads(marker.read_text(encoding="utf-8"))
    except ValueError:
        return False
    actual = {
        entry.relative_to(path).as_posix(): _hash(entry.read_bytes())
        for entry in path.rglob("*")
        if entry.is_file() and entry != marker
    }
    return recorded == actual


def _swap(staged: Path, path: Path) -> None:
    """Move ``staged`` to ``path``, keeping any previous tree until it succeeds."""
    if not path.exists():
        staged.rename(path)
        return
    previous = staged.with_name("previous")
    path.rename(previous)
    try:
        staged.rename(path)
    except OSError:
        previous.rename(path)
        raise


def install_skill(target: str, *, dest: Path | None = None, force: bool = False) -> dict:
    """Install the bundled skill; ``dest`` overrides the whole skill directory."""
    if target == "claude-code":
        target = "claude"
    if target not in TARGETS:
        raise LocalError("skill_target", f"Unknown skill target: {target}", stage="install")
    # Follow a symlinked skill directory so the user's link stays in place.
    path = (dest if dest is not None else _default_dest(target)).expanduser().resolve()
    replaced = path.exists()
    if replaced and not force and not _is_unmodified(path):
        raise LocalError(
            "skill_conflict",
            f"Skill at {path} was not installed by blc or has local changes; "
            "use --force to replace it.",
            stage="install",
            path=str(path),
        )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=f".{path.name}-", dir=path.parent) as temp:
            staged = Path(temp) / "skill"
            hashes = _stage(_bundle(), staged)
            (staged / _MANIFEST).write_text(json.dumps(hashes, sort_keys=True), encoding="utf-8")
            _swap(staged, path)
    except OSError as exc:
        raise LocalError(
            "skill_install_failed", f"Could not install skill at {path}: {exc}", stage="install"
        ) from exc
    return {"target": target, "path": str(path), "files": sorted(hashes), "replaced": replaced}
