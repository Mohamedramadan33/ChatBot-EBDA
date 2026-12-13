import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Keep the developer's .env (API keys, tokens) out of the tests, but honour its
# DATA_DIR so the data-dependent tests run against the private data folder.
os.environ.setdefault("AGRIPULSE_NO_DOTENV", "1")
if not os.environ.get("DATA_DIR"):
    try:
        from dotenv import dotenv_values

        _data_dir = dotenv_values(ROOT / ".env").get("DATA_DIR")
        if _data_dir:
            os.environ["DATA_DIR"] = _data_dir
    except ImportError:
        pass
