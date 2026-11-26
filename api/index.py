import sys
from pathlib import Path

# Add project root and repo directory to sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

REPO_DIR = ROOT_DIR / "repo"
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from server import app

# Vercel Serverless Function entry point
app = app
