"""Jarvis himself. Only jarvis.py, which starts him, is outside this folder."""

from pathlib import Path

# Holds .env and the files Jarvis keeps, such as his logs.
MAIN_FOLDER = Path(__file__).parent.parent
