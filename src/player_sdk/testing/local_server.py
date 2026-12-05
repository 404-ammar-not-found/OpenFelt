from __future__ import annotations

import atexit
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from .._http import http_json

_SERVER_PROCESS: Optional[subprocess.Popen] = None


def _healthcheck(base_url: str, timeout_seconds: float = 1.0) -> bool:
    try:
        payload = http_json(
            base_url, "GET", "/health", timeout_seconds=timeout_seconds
        )
        return bool(payload.get("ok", False))
    except Exception:
        return False


def _build_uvicorn_command(base_url: str) -> list[str]:
    """uvicorn command that serves on the host and port of ``base_url``."""
    parsed = urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 8000)
    return [
        sys.executable,
        "-m",
        "uvicorn",
        "server.run_poker_server:app",
        "--host",
        host,
        "--port",
        str(port),
    ]


def _terminate_server() -> None:
    """Stops the spawned server process when the script exits."""
    global _SERVER_PROCESS
    if _SERVER_PROCESS is None:
        return
    if _SERVER_PROCESS.poll() is not None:
        _SERVER_PROCESS = None
        return

    _SERVER_PROCESS.terminate()
    try:
        _SERVER_PROCESS.wait(timeout=3.0)
    except subprocess.TimeoutExpired:
        _SERVER_PROCESS.kill()
    finally:
        _SERVER_PROCESS = None


def ensure_server_running(
    base_url: str,
    *,
    startup_timeout_seconds: float = 15.0,
) -> None:
    """Ensures the poker server is running, starting one when needed.

    When the server at ``base_url`` is unreachable, a local uvicorn
    process is spawned (and terminated on interpreter exit).
    """
    global _SERVER_PROCESS

    if _healthcheck(base_url):
        return

    if _SERVER_PROCESS is not None and _SERVER_PROCESS.poll() is None:
        # Process is still booting or running; continue to readiness wait.
        pass
    else:
        # src/, where ``server`` is importable from a repo checkout.
        src_root = Path(__file__).resolve().parents[2]
        command = _build_uvicorn_command(base_url)
        _SERVER_PROCESS = subprocess.Popen(
            command,
            cwd=src_root,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        atexit.register(_terminate_server)

    deadline = time.time() + startup_timeout_seconds
    while time.time() < deadline:
        if _SERVER_PROCESS is not None and _SERVER_PROCESS.poll() is not None:
            raise RuntimeError("Server process exited before becoming healthy")
        if _healthcheck(base_url):
            return
        time.sleep(0.2)

    raise RuntimeError(
        "Server did not become healthy within"
        f" {startup_timeout_seconds} seconds"
    )
