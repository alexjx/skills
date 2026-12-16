"""Synthetic OSC-7501 agent for isolated hc integration; never runs a model."""
import argparse
import os
from pathlib import Path
import select
import sys
import time
import tty

p = argparse.ArgumentParser()
p.add_argument("control", type=Path)
p.add_argument("received", type=Path)
p.add_argument("--cwd-file", type=Path)
a = p.parse_args()
tty.setraw(sys.stdin.fileno())
previous = None
buffer = b""
working_until = 0
current_cwd = None
notification_markers = {
    b"Type: WATCHDOG_WORKER_ERROR": b"WORKER_ERROR_RECEIVED",
    b"Type: TEAM_SERVER_WORKER_ERROR": b"WORKER_ERROR_RECEIVED",
    b"Team session. Ignore template instructions": b"TEAM_STARTUP_RECEIVED",
    b"Type: TEAM_SERVER_WORKER_RECONCILE": b"WORKER_RECONCILE_RECEIVED",
    b"Type: WATCHDOG_RECONCILE": b"WATCHDOG_REMINDER_RECEIVED",
    b"Type: WATCHDOG_ORCHESTRATOR_WORKING": b"WATCHDOG_WORKING_REMINDER_RECEIVED",
    b"Type: PLAN_TASK": b"PLAN_TASK_RECEIVED",
    b"Type: DESIGN_TASK": b"DESIGN_TASK_RECEIVED",
    b"Type: IMPLEMENTATION_TASK": b"IMPLEMENTATION_TASK_RECEIVED",
    b"Type: REVIEW_REQUEST": b"REVIEW_REQUEST_RECEIVED",
    b"Type: WORKER_OUTCOME": b"WORKER_OUTCOME_RECEIVED",
}
while True:
    if a.cwd_file:
        requested_cwd = a.cwd_file.read_text().strip()
        if requested_cwd != current_cwd:
            os.chdir(requested_cwd)
            current_cwd = requested_cwd
    state = "working" if time.monotonic() < working_until else a.control.read_text().strip()
    if state == "exit":
        break
    if state != previous:
        # OSC 7501 uses colon-delimited key=value fields, not JSON.
        record = "app=watchdog-fixture:state=" + state
        os.write(sys.stdout.fileno(), ("\x1b]7501;" + record + "\x07").encode())
        if state == "error":
            os.write(sys.stdout.fileno(), b"\r\nFixture API error: upstream timed out\r\n")
        previous = state
    if select.select([sys.stdin], [], [], 0.05)[0]:
        chunk = os.read(sys.stdin.fileno(), 65536)
        if not chunk:
            break
        buffer += chunk
        # A direct assignment can span several PTY reads. Only acknowledge
        # it after the final reply command has arrived.
        if any(kind in buffer for kind in (b"Type: DESIGN_TASK", b"Type: IMPLEMENTATION_TASK", b"Type: REVIEW_REQUEST")):
            if b".outcome.md" not in buffer.partition(b"--outcome-file ")[2]:
                continue
        marker = next((marker for kind, marker in notification_markers.items() if kind in buffer), None)
        if marker and (b"\r" in buffer or b"\n" in buffer):
            with a.received.open("ab") as stream:
                stream.write(buffer + b"\n")
            if marker == b"REVIEW_REQUEST_RECEIVED":
                marker += b" " + buffer.split(b"Message ID: ", 1)[1].splitlines()[0]
            os.write(sys.stdout.fileno(), b"\r\n" + marker + b"\r\n")
            buffer = b""
            working_until = time.monotonic() + 1
        elif b"\r" in buffer:
            os.write(sys.stdout.fileno(), "\r\n› ".encode() + buffer.rstrip(b"\r\n") + b"\r\n")
            buffer = b""
