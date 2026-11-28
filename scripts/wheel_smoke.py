"""Smoke-test an installed blc wheel against the loopback fake server.

Run with the Python of an environment where only the wheel is installed
(``--no-deps``), from outside the source tree:

    python scripts/wheel_smoke.py
"""

import ast
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# The fake server uses only the standard library; take it from the checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from fake_blender import FakeBlender  # noqa: E402

IMAGE = bytes(range(256)) * 600  # Several chunks.


def handler(request: dict) -> dict:
    tree = ast.parse(request["code"])
    assignment = next((node for node in tree.body if isinstance(node, ast.Assign)), None)
    if assignment is None or not isinstance(assignment.value, ast.Call):
        return {"status": "ok", "result": {"answer": 42}}
    params = json.loads(ast.literal_eval(assignment.value.args[0]))
    if params["op"] == "screenshot":
        result = {"id": "smoke", "size": len(IMAGE), "width": 2, "height": 1,
                  "sha256": hashlib.sha256(IMAGE).hexdigest()}
    elif params["op"] == "chunk":
        chunk = IMAGE[params["offset"]:params["offset"] + params["size"]]
        result = {"data": base64.b64encode(chunk).decode()}
    else:
        result = {}
    return {"status": "ok", "result": result}


def blc(*args: str, env: dict) -> dict:
    exe = shutil.which("blc", path=str(Path(sys.executable).parent))
    done = subprocess.run([exe, *args], env=env, capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0 or done.stderr:
        raise SystemExit(f"blc {' '.join(args)} failed ({done.returncode}): {done.stderr}")
    return json.loads(done.stdout)


def main() -> None:
    import blc as package

    if "site-packages" not in package.__file__:
        raise SystemExit(f"blc is not imported from an installed wheel: {package.__file__}")
    server = FakeBlender()
    server.set_handler(handler)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "config").mkdir()
        (root / "config" / "config.toml").write_text(
            f'[instances.fake]\nhost = "{server.host}"\nport = {server.port}\n', encoding="utf-8"
        )
        env = {**os.environ, "BLC_CONFIG_DIR": str(root / "config"),
               "BLC_STATE_DIR": str(root / "state"), "BLC_CACHE_DIR": str(root / "cache")}
        env.pop("BLC_INSTANCE", None)
        try:
            subprocess.run([shutil.which("blc", path=str(Path(sys.executable).parent)), "--help"],
                           check=True, capture_output=True)
            assert blc("exec", "-c", "result['answer'] = 42", env=env)["result"] == {"answer": 42}
            out = root / "图 片.png"
            shot = blc("see", "-o", str(out), env=env)
            assert out.read_bytes() == IMAGE and shot["bytes"] == len(IMAGE)
            installed = blc("setup", "skill", "dsh", "--dest", str(root / "skill"), env=env)
            assert (root / "skill" / "SKILL.md").is_file() and "SKILL.md" in installed["files"]
        finally:
            server.close()
    print("wheel smoke ok")


if __name__ == "__main__":
    main()
