"""Linux process-boundary observations for the real command acceptance tests."""

import json
import os
from pathlib import Path
import time


def descendants(pid):
    """Record identities, including new sessions, without inspecting runner internals."""
    processes = {}
    for path in Path("/proc").glob("[0-9]*/stat"):
        try:
            # comm can contain spaces/parentheses; fields after its last ')' are stable.
            fields = path.read_text().rsplit(")", 1)[1].split()
            processes[int(path.parent.name)] = (int(fields[1]), fields[19])
        except (FileNotFoundError, ProcessLookupError):
            continue
    found = {}
    parents = {pid}
    while parents:
        children = {child for child, (parent, _) in processes.items() if parent in parents}
        found.update({str(child): processes[child][1] for child in children})
        parents = children
    return found


def assert_gone(observed):
    end = time.monotonic() + 5
    while True:
        surviving = {}
        for pid, started in observed.items():
            try:
                fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            except (FileNotFoundError, ProcessLookupError):
                continue
            if fields[19] == started:
                surviving[pid] = fields[0]  # Zombies still require reaping.
        if not surviving:
            return
        assert time.monotonic() < end, f"Descendants survived cleanup (PID: state): {surviving}"
        time.sleep(0.05)


def assert_clean_results(results, report):
    for revision in report["revisions"].values():
        if revision["resolved"] is not None:
            assert revision["resolved"] == revision["requested"].lower(), revision
    assert report["cleanup"]["complete"] is True, report
    assert not Path(report["state_dir"]).exists(), report
    for process in report["processes"]:
        assert process["returncode"] is not None, process
        assert (results / "logs" / f'{process["name"]}.stdout').exists(), process
        assert (results / "logs" / f'{process["name"]}.stderr').exists(), process
        try:
            os.killpg(process["pid"], 0)
        except ProcessLookupError:
            continue
        raise AssertionError(f"Process group survived cleanup: {process}")
    for before_path in (results / "sources").glob("*-before.json"):
        before = json.loads(before_path.read_text())
        after = json.loads(before_path.with_name(before_path.name.replace("-before", "-after")).read_text())
        assert before == after, before_path
        assert "Cargo.toml" in before and "Cargo.lock" in before, before_path
    if list((results / "sources").glob("*-before.json")):
        assert report["sources_unchanged"] is True, report
