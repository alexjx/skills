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
while True:
    if a.cwd_file:
        requested_cwd = a.cwd_file.read_text().strip()
        if requested_cwd != current_cwd:
            os.chdir(requested_cwd)
            current_cwd = requested_cwd
    state = "working" if time.monotonic() < working_until else a.control.read_text().strip()
    if state != previous:
        # OSC 7501 uses colon-delimited key=value fields, not JSON.
        record = "app=watchdog-fixture:state=" + state
        os.write(sys.stdout.fileno(), ("\x1b]7501;" + record + "\x07").encode())
        previous = state
    if select.select([sys.stdin], [], [], 0.05)[0]:
        chunk = os.read(sys.stdin.fileno(), 65536)
        if not chunk:
            break
        buffer += chunk
        working_reminder = b"WATCHDOG_ORCHESTRATOR_WORKING" in buffer
        if (working_reminder or b"WATCHDOG_RECONCILE" in buffer) and (b"\r" in chunk or b"\n" in chunk):
            with a.received.open("ab") as stream:
                stream.write(buffer + b"\n")
            marker = b"WATCHDOG_WORKING_REMINDER_RECEIVED" if working_reminder else b"WATCHDOG_REMINDER_RECEIVED"
            os.write(sys.stdout.fileno(), b"\r\n" + marker + b"\r\n")
            buffer = b""
            working_until = time.monotonic() + 1
