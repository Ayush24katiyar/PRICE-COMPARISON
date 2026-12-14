"""Offline checks for the Render/Vercel deployment config.

These read deploy files as text (and parse render.yaml when PyYAML is
available) so they stay fast and never touch the network or a browser.
"""

import re
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
DOCKERFILE = BACKEND_DIR / "Dockerfile"
BROWSER_PY = BACKEND_DIR / "app" / "core" / "browser.py"
RENDER_YAML = REPO_ROOT / "render.yaml"


def test_dockerfile_cmd_honours_port_env() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "${PORT" in text
    assert "--port ${PORT:-8000}" in text
    assert "EXPOSE 8000" in text


def test_container_args_cover_sandbox_and_shm() -> None:
    from app.core.browser import _CONTAINER_ARGS

    assert "--no-sandbox" in _CONTAINER_ARGS
    assert "--disable-dev-shm-usage" in _CONTAINER_ARGS


def test_every_launch_site_uses_shared_container_args() -> None:
    source = BROWSER_PY.read_text(encoding="utf-8")
    # Each container-only flag is defined once, in the shared tuple.
    assert source.count("--no-sandbox") == 1
    assert source.count("--disable-dev-shm-usage") == 1
    # One definition plus one use at each of the two launch sites.
    assert source.count("_CONTAINER_ARGS") == 3
    # No launch site keeps a standalone inline args list: every args=[...]
    # spreads the shared tuple first.
    inline_lists = re.findall(r"args=\[([^\]]*)\]", source)
    assert len(inline_lists) == 2
    assert all(body.lstrip().startswith("*_CONTAINER_ARGS") for body in inline_lists)


def test_render_yaml_blueprint() -> None:
    assert RENDER_YAML.exists()
    text = RENDER_YAML.read_text(encoding="utf-8")
    try:
        import yaml
    except ImportError:  # PyYAML absent: fall back to literal checks.
        assert "plan: free" in text
        assert "healthCheckPath: /health" in text
        assert "dockerfilePath: ./backend/Dockerfile" in text
        return

    data = yaml.safe_load(text)
    assert len(data["services"]) == 1
    service = data["services"][0]
    assert service["type"] == "web"
    assert service["runtime"] == "docker"
    assert service["name"] == "price-comparison-api"
    assert service["plan"] == "free"
    assert service["healthCheckPath"] == "/health"
    assert service["dockerfilePath"] == "./backend/Dockerfile"
    assert service["dockerContext"] == "./backend"
