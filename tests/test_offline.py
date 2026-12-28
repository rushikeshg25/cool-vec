"""Importing the embedded engine requires no service settings."""
import os
import subprocess
import sys


def test_offline(tmp_path):
    """Use the documented workflow without database or provider credentials."""
    env = {"PYTHONPATH": os.getcwd()}
    subprocess.run([sys.executable, "-c", """
import sys
from vec_db import VecDB
with VecDB('data/example', dim=2, capacity=8) as store:
    store.add([0, 1])
with VecDB('data/example', dim=2, capacity=8) as store:
    assert store.search([0, 1])[0]['id'] == 0
assert not {'sqlalchemy', 'fastapi', 'google.genai', 'dotenv'} & set(sys.modules)
"""], env=env, cwd=tmp_path, check=True)
