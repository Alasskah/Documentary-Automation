"""Phase 1 safety guard: nothing in the package may be able to upload."""
import re
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "docuauto"
FORBIDDEN = re.compile(r"googleapiclient|google_auth|oauth|youtube|requests|urllib\.request|http\.client|socket", re.I)


def test_package_has_no_network_or_upload_code():
    offenders = []
    for path in PKG.glob("*.py"):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#", 1)[0]
            if line.lstrip().startswith(('"', "'")):
                continue
            if re.match(r"\s*(import|from)\s", code) and FORBIDDEN.search(code):
                offenders.append(f"{path.name}:{n}: {line.strip()}")
    assert not offenders, offenders
