"""Safety guard: nothing in the package may upload, and web access lives in ONE file."""
import re
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "docuauto"
NEVER = re.compile(r"googleapiclient|google_auth|oauth|youtube|smtplib|ftplib|paramiko|boto3", re.I)
NETWORK = re.compile(r"\b(requests|httpx|aiohttp|urllib\.request|http\.client|socket|websocket)\b", re.I)
NETWORK_ALLOWED = {"net.py"}


def _import_lines(path):
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        code = line.split("#", 1)[0]
        if re.match(r"\s*(import|from)\s", code):
            yield n, code.strip()


def test_no_upload_or_publishing_imports():
    offenders = [f"{p.relative_to(PKG)}:{n}: {c}" for p in PKG.rglob("*.py")
                 for n, c in _import_lines(p) if NEVER.search(c)]
    assert not offenders, offenders


def test_web_access_only_in_net_py():
    offenders = [f"{p.relative_to(PKG)}:{n}: {c}" for p in PKG.rglob("*.py") if p.name not in NETWORK_ALLOWED
                 for n, c in _import_lines(p) if NETWORK.search(c)]
    assert not offenders, offenders
