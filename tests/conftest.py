import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hh import config  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setenv("HH_HOME", str(ROOT))
    monkeypatch.setenv("HH_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("HH_LOGS", str(tmp_path / "logs"))
    config.reload()
    yield tmp_path
    config.reload()


@pytest.fixture
def setcfg():
    """Change a setting for one test: setcfg('caps.email_daily_total', 3)."""
    def _set(dotted, value):
        node = config.settings()
        *parents, last = dotted.split(".")
        for p in parents:
            node = node.setdefault(p, {})
        node[last] = value
    return _set


@pytest.fixture
def approved(isolated_state):
    from hh import approvals

    def _make(kind="template", title="Day-0 email template v1"):
        a = approvals.request(kind, title, "Hi {name}, ... (HekayaHaus assistant)")
        approvals.decide(a["approval_id"], True, by="Nimit")
        return a["approval_id"]
    return _make
