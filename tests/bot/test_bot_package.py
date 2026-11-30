"""The Functions package carries the engine and its requirements, and nothing private."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import manage

# Import name → distribution, for the third-party packages the app or the engine imports.
DISTRIBUTIONS = {
    "aiohttp": "aiohttp", "yaml": "pyyaml", "bs4": "beautifulsoup4", "requests": "requests",
    "markdown": "markdown", "azure.functions": "azure-functions",
    "azure.data": "azure-data-tables", "azure.identity": "azure-identity", "azure.core": "azure-data-tables",
}


def _stage(tmp_path: Path) -> Path:
    out = tmp_path / "app"
    assert manage.package(out) == 0
    return out


def _imports(root: Path) -> set[str]:
    found: set[str] = set()
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                found.add(node.module)
    return found


def test_the_package_holds_the_app_the_engine_and_its_data_but_no_local_state(tmp_path):
    out = _stage(tmp_path)

    for name in ("function_app.py", "host.json", "requirements.txt", ".funcignore", "config.example.yaml",
                 "dealbot/wardroberun.py", "dealscout/wardrobe.py", "data/market/brand_pages.yaml",
                 "data/market/channels.yaml"):
        assert (out / name).is_file(), name
    names = {p.name for p in out.rglob("*")}
    assert not names & {".env", "manage.py", "__pycache__"}
    assert not any(n.endswith(".sqlite") for n in names)
    assert "data/" not in (out / ".funcignore").read_text().splitlines()


def test_every_third_party_import_in_the_package_is_a_requirement(tmp_path):
    out = _stage(tmp_path)
    required = {line.split(">=")[0].strip().lower() for line in (out / "requirements.txt").read_text().splitlines()
                if line.strip() and not line.startswith("#")}
    local = {"dealbot", "dealscout", "function_app"}

    missing = set()
    for module in _imports(out):
        top = module.split(".")[0]
        if top in sys.stdlib_module_names or top in local or top == "__future__":
            continue
        key = ".".join(module.split(".")[:2]) if top == "azure" else top
        if DISTRIBUTIONS.get(key) not in required:
            missing.add(module)

    assert not missing


def test_the_staged_app_imports_with_nothing_but_itself_on_the_path(tmp_path):
    out = _stage(tmp_path)
    probe = (
        "import json, sys; sys.path.insert(0, sys.argv[1])\n"
        "import function_app, dealscout\n"
        "from dealbot.settings import Settings\n"
        "from dealbot.wardroberun import load_rules\n"
        "from dealscout import brandpages, channels\n"
        "rules = load_rules(Settings())\n"
        "print(json.dumps([dealscout.__file__, len(brandpages.load()), len(channels.load().channels),"
        " rules.natural_fibre_min, [f.get_function_name() for f in function_app.app.get_functions()]]))\n"
    )

    done = subprocess.run([sys.executable, "-I", "-c", probe, str(out)], capture_output=True, text=True,
                          cwd=out, timeout=120)

    assert done.returncode == 0, done.stderr[-2000:]
    engine, brands, channel_count, fibre, functions = json.loads(done.stdout.strip().splitlines()[-1])
    assert engine.startswith(str(out))
    assert brands > 0 and channel_count > 0 and fibre == 0.7
    assert "wardrobe_timer" in functions


def test_package_refuses_to_replace_a_directory_it_did_not_stage(tmp_path):
    keep = tmp_path / "keep"
    keep.mkdir()
    (keep / "notes.txt").write_text("mine")

    assert manage.package(keep) == 2
    assert manage.package(manage.REPO.parent) == 2
    assert (keep / "notes.txt").exists()
