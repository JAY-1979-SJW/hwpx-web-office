"""잠금(LOCKED vs baseline) 시험·감리용 — 승인된 변경 파일의 내용 핀.

잠금 시험은 `git diff <기준 커밋> -- <파일>` 이 비어 있어야 통과한다. 기준 커밋은
자기 자신을 가리킬 수 없어, 대표님이 승인한 변경 파일은 기준 커밋 대신 «승인 시점
내용의 sha256 핀» 으로 잠근다. 핀과 다르면(승인 뒤 또 바뀜) 잠금 위반으로 보인다.
잠금 취지(승인 없는 변경 차단)는 그대로다. 핀 변경은 새 승인이 있어야 한다.

승인 기록
  paragraph_save_verify7.py — 문단 저장 V2 의 & < > 오탐 수정(E0 D-6).
  근거: 대표님 12-11 18:14 «권장대로 모두 진행».
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

PINS: dict[str, str] = {
    "scripts/hwpx/web_office/paragraph_save_verify7.py":
        "556433cd3f2580228bf86bc93a8316eb97b66a5dabb2a9e0d85aac60b03476dc",
}

_CHECK = (
    "import hashlib,sys;"
    "d=open(sys.argv[1],'rb').read().replace(b'\\r\\n',b'\\n');"
    "h=hashlib.sha256(d).hexdigest();"
    "print('' if h==sys.argv[2] else 'PIN_MISMATCH '+sys.argv[1]+' '+h)")


def file_pin(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def lock_diff_argv(baseline: str, rel: str) -> list[str]:
    """`git diff <baseline> -- rel` 대신 쓰는 argv. 핀이 있는 파일은 핀 비교
    (일치하면 출력 없음, 불일치하면 한 줄 출력) — 호출부의 «출력 비어야 통과» 와 같다."""
    pin = PINS.get(rel.replace("\\", "/"))
    if pin is None:
        return ["git", "diff", baseline, "--", rel]
    return [sys.executable, "-c", _CHECK, rel, pin]
