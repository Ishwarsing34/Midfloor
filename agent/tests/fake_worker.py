"""The real agent program with scripted AI services, for tests without paid keys.

    python -m livekit.agents start tests/fake_worker.py
"""
import os
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent.parent), str(Path(__file__).parent)]

for name in ("GOOGLE_API_KEY", "GROQ_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "DEEPGRAM_API_KEY"):
    os.environ[name] = "not-used"  # the scripted services never call out

import fake_call  # noqa: E402
import main  # noqa: E402

server = main.server
server.setup_fnc = fake_call.prewarm
