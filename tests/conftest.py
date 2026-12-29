"""Tests use a throwaway folder, never the real accounts."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["GRADPATH_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).parent.parent))
