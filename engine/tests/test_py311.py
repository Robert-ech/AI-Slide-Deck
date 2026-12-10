"""The team runs Python 3.11 (pyproject: requires-python >= 3.11). Every module must compile there."""
import shutil
import subprocess
from pathlib import Path

import pytest

PY311 = shutil.which("python3.11")


@pytest.mark.skipif(PY311 is None, reason="python3.11 not installed here")
def test_all_modules_compile_on_python_311():
    files = [str(p) for p in Path("memo_metrics").rglob("*.py")] + ["pull_sec_data.py"]
    r = subprocess.run([PY311, "-m", "py_compile", *files], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
