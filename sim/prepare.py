"""Copy the target code into sim/runtime/ WITHOUT secrets, tokens, state files or the real database.

The simulation only ever runs these sanitised copies, so nothing can pick up the real .env, the Drive
refresh token, or the copied rag.db / faiss.index.
"""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CODE = ROOT.parent / "code"
RT = ROOT / "runtime"
EXCLUDE = shutil.ignore_patterns(".env", "*token*.json", "*credentials*.json", "slack_channel_timestamps.json",
                                 "dump.rdb", "*.db", "*.index", "__pycache__", ".venv", ".git", "data")

shutil.rmtree(RT, ignore_errors=True)
shutil.copytree(CODE / "aisco_llm" / "src", RT / "bot", ignore=EXCLUDE)
(RT / "api").mkdir(parents=True)
shutil.copytree(CODE / "aisco_llm_api" / "app", RT / "api" / "app", ignore=EXCLUDE)
shutil.copy(CODE / "aisco_llm_api" / "schema.sql", RT / "api" / "schema.sql")
shutil.copy(ROOT / "api" / "shim.py", RT / "api" / "shim.py")
(RT / "api" / "data").mkdir()

leaks = [p for p in RT.rglob("*") if p.name in (".env", "gdrive_token.json", "gdrive_page_token.json", "rag.db")]
assert not leaks, f"secret/state files copied: {leaks}"
print("runtime prepared:", RT)
