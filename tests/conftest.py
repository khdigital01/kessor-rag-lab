"""Repository-level pytest configuration: make tests/support importable."""
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))  # for `support`; never shadow real packages
