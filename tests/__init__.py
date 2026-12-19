import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "social-planner"))
os.environ["SOCIAL_PLANNER_HOME"] = tempfile.mkdtemp(prefix="social-planner-test-home-")
