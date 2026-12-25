"""
The engine must never touch the network.

Presidio's email recogniser asks tldextract whether an address has a real
domain. Left alone, tldextract downloads the public suffix list the first time
it is used on a computer and writes it under ~/.cache/python-tldextract.

Run in a fresh process: tldextract picks its cache folder when it is imported,
and a real cached list on the developer's own computer would hide the download.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

_CHILD = r"""
import json, socket, sys

attempts = []

def _blocked(name):
    def refuse(*args, **kwargs):
        attempts.append(name + " " + repr(args[-1] if args else kwargs))
        raise OSError("network access is blocked in this test")
    return refuse

socket.socket.connect = _blocked("connect")
socket.socket.connect_ex = _blocked("connect_ex")
socket.create_connection = _blocked("create_connection")
socket.getaddrinfo = _blocked("getaddrinfo")

from pii_orchestrator import PIIOrchestrator

orch = PIIOrchestrator("Billy Bob", require_ner=True)
text = "Contact the office at front.desk@example.com.au about the meeting."
presidio = [m.text for m in orch._run_presidio(text, 1) if m.category == "Email address"]
merged = [m.text for m in orch.detect_pii_in_text(text, 1) if m.category == "Email address"]
bogus = [m.text for m in orch._run_presidio("See a.b@c.notarealsuffix now", 1)
         if m.category == "Email address"]
print("RESULT" + json.dumps(
    {"attempts": attempts, "presidio": presidio, "merged": merged, "bogus": bogus}))
"""


def test_email_detection_makes_no_connection_and_writes_no_cache(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "TLDEXTRACT_CACHE"}
    env.update({
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "PYTHONPATH": str(REPO / "src" / "core"),
    })
    done = subprocess.run([sys.executable, "-c", _CHILD], cwd=REPO, env=env,
                          capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-3000:]
    line = next(l for l in done.stdout.splitlines() if l.startswith("RESULT"))
    result = json.loads(line[len("RESULT"):])

    assert result["attempts"] == []
    assert result["presidio"] == ["front.desk@example.com.au"]
    assert "front.desk@example.com.au" in result["merged"]
    # The bundled list is really in use, not switched off.
    assert result["bogus"] == []
    assert list(tmp_path.rglob("*tldextract*")) == []
