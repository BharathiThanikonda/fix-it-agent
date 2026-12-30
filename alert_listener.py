"""Waits for alerts from Alertmanager and starts the agent for each new problem.

Run it in a terminal and leave it open: python alert_listener.py
"""

import json
import queue
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import settings
from agent import investigate
from tools import ALLOWED_APPS

MAX_MESSAGE_BYTES = 200_000

to_do = queue.Queue()     # problems waiting for the agent
open_problems = set()     # problems we already know about
lock = threading.Lock()   # messages and the agent run at the same time


def receive(message):
    """Decide what to do with one message, and say what we decided."""
    labels = message["groupLabels"]
    name, app = labels["alertname"], labels["app"]
    # Use only short, checked names, so a message can't slip instructions to the agent
    if app not in ALLOWED_APPS or not re.fullmatch(r"[A-Za-z0-9]{1,50}", name):
        return "ignored: unknown app or alert name"

    problem = (name, app)
    with lock:
        if message["status"] == "resolved":
            open_problems.discard(problem)
            return f"{name} is over"
        if problem in open_problems:
            return f"{name} is still firing, the agent already knows"
        open_problems.add(problem)
    to_do.put(problem)
    return f"{name} is new, calling the agent"


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", 0))
            if self.path != "/alerts" or not 0 < size <= MAX_MESSAGE_BYTES:
                raise ValueError("wrong address or size")
            result, code = receive(json.loads(self.rfile.read(size))), 200
        except (ValueError, KeyError, TypeError):
            result, code = "ignored: not a message I understand", 400
        print(f"[alert] {result}", flush=True)
        self.send_response(code)
        self.end_headers()

    def log_message(self, format, *args):
        pass  # we print our own, shorter lines


def handle(problem):
    """Run the agent for one problem."""
    name, app = problem
    with lock:
        if problem not in open_problems:
            print(f"{name} ended before the agent started, so there is nothing to do.")
            return
    try:
        print(investigate(f"The alert '{name}' is firing for the app '{app}'. Find out why."))
    except Exception as error:  # one failed run must not stop the listener
        print(f"The agent could not finish: {error}")
        with lock:
            open_problems.discard(problem)  # so that the next reminder tries again


def main():
    # 127.0.0.1 means other computers on your network can't send messages here
    server = ThreadingHTTPServer(("127.0.0.1", settings.ALERT_PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"Waiting for alerts on port {settings.ALERT_PORT}. Press Ctrl+C to stop.")
    try:
        while True:
            handle(to_do.get())  # one at a time, so approval questions never mix
            print("\nWaiting for the next alert.", flush=True)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
