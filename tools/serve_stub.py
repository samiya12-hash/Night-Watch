"""Local server with the test-only stub compiler, for replaying Night 0 over real HTTP
before the LLM compiler exists. Never deploy this.

    uv run python tools/serve_stub.py [PORT]
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import uvicorn

import app.main
from tests.stub_compiler import stub_compile

app.main.compile_ruleset = stub_compile

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    uvicorn.run(app.main.app, host="127.0.0.1", port=port, workers=1)
