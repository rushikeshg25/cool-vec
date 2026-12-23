"""Configuration tests in fresh processes with isolated working directories."""
import os
import subprocess
import sys
from pathlib import Path


def run_app(directory, **settings):
    """Import the service without inheriting database credentials."""
    env = {"PYTHONPATH": str(Path(__file__).resolve().parents[1]),
           "EMBEDDING_PROVIDER": "demo", "SECRET_KEY": os.environ["SECRET_KEY"], **settings}
    return subprocess.run(
        [sys.executable, "-c", "import main; from vec_db import db; print(db.engine.url)"],
        cwd=directory, env=env, capture_output=True, text=True, check=False,
    )


def test_database_configuration(tmp_path):
    """Environment overrides the local settings file."""
    missing = run_app(tmp_path)
    assert missing.returncode and "DB_URI" in missing.stderr
    (tmp_path / ".env").write_text("DB_URI=sqlite:///local.db\n", encoding="utf8")
    assert "local.db" in run_app(tmp_path).stdout
    assert "override.db" in run_app(tmp_path, DB_URI="sqlite:///override.db").stdout
