"""Serve the Windows backend on loopback, optionally owned by Electron."""

import argparse
import logging
import os
import sys
from threading import Thread
from time import sleep

import uvicorn


class DesktopServer(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets)
        if self.started:
            Thread(target=stop_on_pipe_close, args=(self,), daemon=True).start()
            print(f"VOICELAB_READY http://127.0.0.1:{self.config.port}", flush=True)


def stop_on_pipe_close(server):
    from ctypes import WinDLL, WinError, get_last_error, wintypes
    from msvcrt import get_osfhandle

    peek = WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    peek.argtypes = [
        wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
        wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPDWORD,
    ]
    peek.restype = wintypes.BOOL
    handle = get_osfhandle(sys.stdin.fileno())
    try:
        # Pending reads on inherited stdin can block DLL initialization on Windows.
        while not server.should_exit:
            if not peek(handle, None, 0, None, None, None):
                error = get_last_error()
                if error not in (109, 232, 233):  # Broken, closing, or disconnected pipe.
                    raise WinError(error)
                return
            sleep(0.2)
    finally:
        server.should_exit = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    parser.add_argument("--watch-stdin", action="store_true")
    args = parser.parse_args()
    if args.port is not None:
        os.environ["VOICELAB_API_PORT"] = str(args.port)

    from app.config import API_PORT

    if not 1 <= API_PORT <= 65535:
        parser.error("port must be in the range 1–65535")

    os.environ["VOICELAB_BOUND_UI_PORT"] = str(API_PORT)
    logging.basicConfig(level=logging.INFO)
    config = uvicorn.Config(
        "app.web:app", host="127.0.0.1", port=API_PORT,
        proxy_headers=False, timeout_graceful_shutdown=5,
    )
    server = DesktopServer(config) if args.watch_stdin else uvicorn.Server(config)
    server.run()
    return 0 if server.started else 1


if __name__ == "__main__":
    sys.exit(main())
