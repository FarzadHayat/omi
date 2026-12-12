"""Shared test setup."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _private_task_list(tmp_path, monkeypatch):
    """Tests that start T3 threads must never write to the real list of Omi's tasks."""
    from omi.tools import dev

    monkeypatch.setattr(dev, "_tasks_path", lambda: tmp_path / "t3_tasks.json")


@pytest.fixture(autouse=True)
def _no_real_overlay(tmp_path, monkeypatch):
    """Screen captures in tests must never hide the overlay of the real, running Omi."""
    from omi import config
    from omi.tools import capture

    monkeypatch.setattr(config, "SOCKET_PATH", tmp_path / "no-daemon.sock")
    monkeypatch.setattr(capture, "_local", None)


@pytest.fixture(autouse=True)
def _private_phone_list(tmp_path, monkeypatch):
    """Tests must never read or write the real list of paired phones (DATA_DIR/phones.json)."""
    from omi import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")


@pytest.fixture
def sock_dir():
    """A short private folder under /tmp (Unix socket paths have a length limit)."""
    import shutil
    import tempfile
    from pathlib import Path

    d = Path(tempfile.mkdtemp(prefix="hk", dir="/tmp"))
    yield d
    shutil.rmtree(d, ignore_errors=True)
