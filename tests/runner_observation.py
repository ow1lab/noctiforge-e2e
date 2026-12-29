"""Bounded ownership and public report polling for real runner acceptance tests."""

from contextlib import contextmanager
import json
import signal
import subprocess
import time


@contextmanager
def running_runner(command, *, cleanup_timeout, resume_on_cleanup=False):
    process = subprocess.Popen(command)
    try:
        yield process
    finally:
        if process.poll() is None:
            if resume_on_cleanup:
                process.send_signal(signal.SIGCONT)
            process.terminate()
            process.wait(timeout=cleanup_timeout)


def wait_for_report(process, results, ready, *, timeout, description):
    end = time.monotonic() + timeout
    path = results / "result.json"
    while True:
        assert process.poll() is None, f"Runner exited before {description}: {results}"
        if path.exists():
            report = json.loads(path.read_text())
            if ready(report):
                return report
        assert time.monotonic() < end, f"Runner did not reach {description} within deadline: {results}"
        time.sleep(0.01)
