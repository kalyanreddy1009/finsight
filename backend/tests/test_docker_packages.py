"""The Docker image installs requirements.lock, which must stay in step with uv.lock."""

import re
import tomllib
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REFRESH = "uv export --no-dev --no-emit-project --no-header --format requirements-txt -o requirements.lock"


def _locked_for_docker() -> dict[str, str]:
    text = (BACKEND / "requirements.lock").read_text(encoding="utf-8")
    return dict(re.findall(r"^([a-z0-9._-]+)==([^\s;\\]+)", text, re.MULTILINE))


def _uv_packages() -> dict[str, dict]:
    lock = tomllib.loads((BACKEND / "uv.lock").read_text(encoding="utf-8"))
    return {package["name"]: package for package in lock["package"]}


def test_docker_installs_exactly_the_packages_the_app_needs_at_the_locked_versions():
    packages = _uv_packages()
    needed: set[str] = set()
    waiting = [item["name"] for item in packages["finsight-backend"]["dependencies"]]
    while waiting:
        name = waiting.pop()
        if name not in needed:
            needed.add(name)
            waiting.extend(item["name"] for item in packages[name].get("dependencies", []))
            for extra in packages[name].get("optional-dependencies", {}).values():
                waiting.extend(item["name"] for item in extra if item["name"] in _locked_for_docker())

    assert _locked_for_docker() == {name: packages[name]["version"] for name in needed}, REFRESH
