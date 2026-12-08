"""Starts a private OPA server for the test run and points the engine at a throwaway database."""
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import httpx
import pytest

from engine import ROOT
from engine.storage import Store


def opa_binary():
    winget = Path(os.getenv("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "opa.exe"
    return os.getenv("OPA_BIN") or shutil.which("opa") or (str(winget) if winget.exists() else None)


@pytest.fixture(scope="session")
def opa_url():
    binary = opa_binary()
    if not binary:
        pytest.fail("OPA not found. Install it (winget install open-policy-agent.opa --source winget) or set OPA_BIN.")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([binary, "run", "--server", "--addr", f"127.0.0.1:{port}", str(ROOT / "policy")],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(url + "/health", timeout=1, trust_env=False).raise_for_status()
            break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        proc.kill()
        pytest.fail("OPA did not start.")
    yield url
    proc.kill()
    proc.wait()


@pytest.fixture(autouse=True)
def environment(monkeypatch, opa_url):
    monkeypatch.setenv("OPA_URL", opa_url)
    for name in ("DATA_DIR", "DATABASE_URL", "OPENAI_API_KEY", "INCLUDE_FIXTURES", "LANGFUSE_ENABLED"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / "test.db"))


@pytest.fixture
def fixtures_on(monkeypatch):
    monkeypatch.setenv("INCLUDE_FIXTURES", "true")
