#!/usr/bin/env python3
import subprocess, sys
cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed",
       "--name", "puppy-db", "--collect-all", "dbcore", "puppy_db.py"]
print("Running:", " ".join(cmd)); raise SystemExit(subprocess.call(cmd))
