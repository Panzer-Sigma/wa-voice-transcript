"""Default Parakeet model path follows HERMES_HOME, the same rule install.sh uses.

    python tests/test_model_path.py
"""
import importlib.util, os, tempfile
from pathlib import Path

root = Path(__file__).resolve().parent.parent
home = Path(tempfile.mkdtemp()) / "hermes"
os.environ["HERMES_HOME"] = str(home)
spec = importlib.util.spec_from_file_location("parakeet_engine", root / "parakeet_engine.py")
pe = importlib.util.module_from_spec(spec); spec.loader.exec_module(pe)

assert Path(pe.DEFAULT_MODEL) == home / "models" / "parakeet" / "parakeet-ultra-Q8_0.gguf", pe.DEFAULT_MODEL
assert pe.ParakeetEngine()._model == pe.DEFAULT_MODEL
assert pe.ParakeetEngine("/x/custom.gguf")._model == "/x/custom.gguf"
print("model path: 3 passed, 0 failed")
