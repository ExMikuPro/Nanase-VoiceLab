"""Launch and stop only this checkout's loopback server."""

import errno
import fcntl
import json
import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import API_PORT, DEFAULT, LOGS, MODELS, ROOT, USE_CUDA

SCRIPT = Path(__file__).resolve()
STATE = LOGS / "service.json"


def listen(port):
    sock = socket.socket()
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        sock.listen(128)
        return sock
    except BaseException:
        sock.close()
        raise


def serve():
    import uvicorn

    if DEFAULT not in MODELS:
        raise ValueError(f"Unknown VOICELAB_MODEL: {DEFAULT}")
    with ExitStack() as stack:
        api = stack.enter_context(listen(API_PORT))
        port = int(os.getenv("VOICELAB_UI_PORT", "3000"))
        try:
            ui = listen(port)
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE or "VOICELAB_UI_PORT" in os.environ:
                raise
            port = 3001
            ui = listen(port)
        stack.enter_context(ui)
        os.environ["VOICELAB_BOUND_UI_PORT"] = str(port)
        if not USE_CUDA:
            os.environ["MLX_AUDIO_ALLOWED_ORIGINS"] = f"http://127.0.0.1:{port}"
            os.environ["MLX_AUDIO_TTS_MAX_BATCH_SIZE"] = "1"
        logging.basicConfig(level=logging.INFO)
        from app.web import app

        record = {
            "pid": os.getpid(),
            "ui": f"http://127.0.0.1:{port}",
            "api": f"http://127.0.0.1:{API_PORT}",
        }
        temp = STATE.with_suffix(".tmp")
        temp.write_text(json.dumps(record))
        temp.replace(STATE)
        uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", proxy_headers=False)).run(
            sockets=[api, ui]
        )


def running(state):
    if not state:
        return False
    cmd = subprocess.run(
        ["ps", "-p", str(state["pid"]), "-o", "command="],
        capture_output=True,
        text=True,
        check=False,
    )
    return cmd.returncode == 0 and cmd.stdout.rstrip().endswith(f"{SCRIPT} serve")


def manage(action):
    import requests

    LOGS.mkdir(exist_ok=True)
    with (LOGS / "manage.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
        if action == "stop":
            if running(state):
                os.kill(state["pid"], signal.SIGTERM)
                for _ in range(600):
                    if not running(state):
                        break
                    time.sleep(0.1)
                else:
                    raise RuntimeError(
                        "服务仍在完成请求，请查看 logs/service.log 后再次停止"
                    )
            STATE.unlink(missing_ok=True)
            print("Nanase VoiceLab 已停止")
            return
        if not running(state):
            STATE.unlink(missing_ok=True)
            with (LOGS / "service.log").open("ab") as logfile:
                child = subprocess.Popen(
                    [sys.executable, str(SCRIPT), "serve"],
                    cwd=ROOT,
                    stdin=subprocess.DEVNULL,
                    stdout=logfile,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            with requests.Session() as session:
                session.trust_env = False
                for _ in range(300):
                    if child.poll() is not None:
                        raise RuntimeError("启动失败，请查看 logs/service.log")
                    if STATE.exists():
                        state = json.loads(STATE.read_text())
                        try:
                            if session.get(state["ui"] + "/lab/config", timeout=1).ok:
                                break
                        except requests.ConnectionError:
                            pass
                    time.sleep(0.1)
                else:
                    child.terminate()
                    raise RuntimeError("服务未就绪，请查看 logs/service.log")
        print(f"Nanase VoiceLab  {state['ui']}\n语音 API         {state['api']}")
        if os.getenv("VOICELAB_OPEN_BROWSER", "1") != "0":
            if sys.platform == "darwin":
                subprocess.run(["open", state["ui"]], check=True)
            elif os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"):
                if browser := shutil.which("xdg-open"):
                    subprocess.run([browser, state["ui"]], check=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"]:
        serve()
    elif sys.argv[1:] in (["start"], ["stop"]):
        manage(sys.argv[1])
    else:
        sys.exit("Usage: service.py start|stop")
