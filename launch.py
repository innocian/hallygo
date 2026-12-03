"""폴더 위치에 관계없이 올바른 설정으로 실행. API 키를 요구하지 않는다."""
import importlib.util
import os
from pathlib import Path
import socket
import subprocess
import sys

root = Path(__file__).resolve().parent
os.chdir(root)
missing = [name for name in ["streamlit", "pandas", "folium", "streamlit_folium", "dotenv", "langchain", "langgraph", "langchain_openai"]
           if importlib.util.find_spec(name) is None]
if missing:
    print("Missing packages: " + ", ".join(missing))
    print("Run setup.ps1 first: powershell -ExecutionPolicy Bypass -File setup.ps1")
    raise SystemExit(1)

port = None
for candidate in range(8501, 8511):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", candidate))
            port = candidate
            break
        except OSError:
            continue
if port is None:
    print("Ports 8501-8510 are busy. Close an existing app and retry.")
    raise SystemExit(1)
print(f"Local URL: http://127.0.0.1:{port}", flush=True)
raise SystemExit(subprocess.call([sys.executable, "-m", "streamlit", "run", str(root / "app.py"),
                                  "--server.address", "127.0.0.1", "--server.port", str(port)]))
