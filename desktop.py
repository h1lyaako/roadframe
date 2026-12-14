"""Standalone desktop window launcher for Roadframe (no browser chrome)."""
import argparse
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from werkzeug.serving import make_server

from server import app


def find_free_port(preferred: int = 18065) -> int:
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return sock.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("Не удалось выбрать свободный локальный порт.")


def wait_ready(url: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as resp:
                if resp.status == 200:
                    return
        except OSError:
            time.sleep(0.1)


def find_app_shell() -> str | None:
    if sys.platform == "win32":
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
        ]
        for path in candidates:
            if path.is_file():
                return str(path)
        return shutil.which("msedge") or shutil.which("chrome")
    return (
        shutil.which("chromium")
        or shutil.which("chromium-browser")
        or shutil.which("google-chrome")
        or shutil.which("microsoft-edge")
    )


def launch_window(url: str, title: str = "Дорожный кадр") -> None:
    # 1. Native desktop WebView window if pywebview is installed.
    try:
        import webview  # type: ignore

        webview.create_window(title, url, width=1320, height=860, min_size=(960, 640))
        webview.start()
        return
    except Exception:
        pass

    # 2. Standalone frameless desktop app window (no address bar, no tabs) via OS Edge/Chrome runtime.
    shell = find_app_shell()
    if shell:
        proc = subprocess.Popen(
            [shell, f"--app={url}", "--window-size=1320,860"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        proc.wait()
        return

    # 3. Last-resort fallback: print local address and keep running until Ctrl+C.
    print(f"«Дорожный кадр» запущен локально: {url} (нажмите Ctrl+C для выхода)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


def main():
    parser = argparse.ArgumentParser(description="Настольная программа «Дорожный кадр»")
    parser.add_argument("--port", type=int, default=18065)
    args = parser.parse_args()

    if not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
        raise SystemExit("Добавьте FFmpeg и FFprobe в PATH.")

    port = find_free_port(args.port)
    url = f"http://127.0.0.1:{port}"
    httpd = make_server("127.0.0.1", port, app, threaded=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        wait_ready(url)
        launch_window(url)
    finally:
        httpd.shutdown()


if __name__ == "__main__":
    main()
