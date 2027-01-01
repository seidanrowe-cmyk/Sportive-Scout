"""Starts Sportive Scout and opens it in the web browser:  python app.py

The pages are in src/web/. Only this computer can open them (not others on the
same Wi-Fi). Close the window, or press Ctrl+C, to stop.
"""
import json
import os
import socket
import sys
import threading
import urllib.request
import webbrowser

HOST, FIRST_PORT = "127.0.0.1", 8501


def already_running(port):
    """Is Sportive Scout itself already answering on this port?"""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/hello", timeout=1) as answer:
            return json.load(answer).get("app") == "Sportive Scout"
    except (OSError, ValueError, AttributeError):
        return False


def free(port):
    with socket.socket() as s:
        if os.name != "nt":                  # a just-closed app may still hold the port
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((HOST, port))
            return True
        except OSError:
            return False


def open_browser(port):
    if "--no-browser" not in sys.argv and os.environ.get("CODESPACES") != "true":
        webbrowser.open(f"http://localhost:{port}")


def main():
    port = FIRST_PORT
    while not free(port):
        if already_running(port):
            print(f"Sportive Scout is already open at http://localhost:{port}")
            return open_browser(port)
        port += 1
        if port > FIRST_PORT + 20:
            sys.exit("Couldn't find a free spot to run in. Restart the computer and try again.")
    from waitress import serve

    from src.web import create_app
    print(f"Sportive Scout is open at http://localhost:{port}")
    print("Keep this window open while you use it. Close it to stop.")
    threading.Timer(0.7, open_browser, [port]).start()
    serve(create_app(), host=HOST, port=port, threads=8)


if __name__ == "__main__":
    main()
