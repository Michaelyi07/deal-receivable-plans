"""Probe: the offline fallback must not drag in SQLAlchemy (true self-contained)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BLOCK_SQLALCHEMY = "\n".join([
    "import sys",
    "class Block:",
    "    def find_module(self, name, path=None):",
    "        if name.split('.')[0] == 'sqlalchemy': return self",
    "    def load_module(self, name): raise ImportError('blocked: ' + name)",
    "sys.meta_path.insert(0, Block())",
    "sys.path.insert(0, r'" + str(ROOT) + "')",
    "import sqlite_fallback",
    "print('OK')",
])

IMPORT_PROBE = "\n".join([
    "import sys",
    "before=set(sys.modules)",
    "sys.path.insert(0, r'" + str(ROOT) + "')",
    "import sqlite_fallback",
    "heavy=[m for m in set(sys.modules)-before if m.split('.')[0] in ('sqlalchemy','fastapi','psycopg2')]",
    "print('HEAVY=' + repr(heavy))",
])


def test_fallback_import_does_not_load_sqlalchemy():
    r = subprocess.run([sys.executable, "-c", IMPORT_PROBE], capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, r.stderr
    assert "HEAVY=[]" in r.stdout, r.stdout


def test_fallback_runs_with_sqlalchemy_import_blocked():
    r = subprocess.run([sys.executable, "-c", BLOCK_SQLALCHEMY], capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert "OK" in r.stdout
