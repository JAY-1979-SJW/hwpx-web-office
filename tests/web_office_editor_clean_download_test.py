"""editor_clean «편집본 다운로드» 404 회귀 시험.

결함: 공용 save_apply_bridge 가 editInPlace:true 를 고정 전송 → 서버가 sandbox
사본을 원본에 덮어쓴 뒤 사본을 삭제(§4.3) → 응답 outputFileName 은 남아 있는데
파일은 없어 GET /download/<name> 이 404(OUTPUT_NOT_FOUND). editor_clean 은
«sandbox 사본 · 원본 무수정» 흐름이므로 editInPlace:false 로 저장해야 한다.
"""
from __future__ import annotations

import io
import sys
import uuid
import zipfile
from pathlib import Path

import pytest

PR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PR))
sys.path.insert(0, str(PR / "scripts/hwpx"))

from scripts.hwpx.web_office.edit_command_model import (
    make_set_cell_text_command,
)
from scripts.hwpx.web_office.editor_api_route import create_app

FIXTURE = PR / "tests/fixtures/hwpx/corpus/fx_metadata_form.hwpx"
VIEWER = PR / "frontend/web_office_viewer"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    app = create_app()
    if app is None:
        pytest.skip("fastapi 없음")
    from fastapi.testclient import TestClient
    # verify7 V6 은 프로젝트 내부 sandbox 만 인정 → PR/tmp 아래 고유 폴더
    tag = uuid.uuid4().hex[:8]
    out = PR / "tmp" / f"dl_test_out_{tag}"
    up = PR / "tmp" / f"dl_test_up_{tag}"
    monkeypatch.setenv("HWPX_WEB_OFFICE_API_OUTPUT_DIR", str(out))
    monkeypatch.setenv("HWPX_WEB_OFFICE_API_UPLOAD_DIR", str(up))
    # 디스크 parse_cache 에 시험 흔적(삭제될 업로드 경로)을 남기지 않는다
    from scripts.hwpx.web_office import parse_cache
    monkeypatch.setattr(parse_cache, "CACHE_ROOT", tmp_path / "parse_cache")
    yield TestClient(app)
    import shutil
    shutil.rmtree(out, ignore_errors=True)
    shutil.rmtree(up, ignore_errors=True)


def _unique_fixture_bytes() -> bytes:
    """zip 주석만 달리한 사본 — 내용 해시가 매번 달라 디스크 parse_cache 의
    낡은 sourcePath(이전 시험 폴더) 적중을 피한다. 문서 내용은 동일."""
    buf = io.BytesIO()
    with zipfile.ZipFile(FIXTURE) as zin, zipfile.ZipFile(
            buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            zout.writestr(info, zin.read(info.filename))
        zout.comment = uuid.uuid4().hex.encode()
    return buf.getvalue()


def _upload_and_edit(client, request_id: str, edit_in_place: bool) -> dict:
    up = client.post(
        "/api/web-office/hwpx-upload",
        files={"file": ("sample.hwpx", _unique_fixture_bytes(),
                        "application/octet-stream")})
    load = up.json()["data"]
    assert load["verdict"] == "PASS", load
    target = next(c for c in load["documentModel"]["cells"]
                  if c["row"] == 3 and c["col"] == 0)
    cmd = make_set_cell_text_command(
        cell_id=target["cellId"], table_index=0, before=target["text"],
        after="DL_FIX_OK", source_document_hash=load["sourceDocumentHash"])
    res = client.post("/api/web-office/cell-save-apply", json={
        "operation": "CELL_SAVE_APPLY", "requestId": request_id,
        "sourcePath": load["sourcePath"],
        "sourceDocumentHash": load["sourceDocumentHash"],
        "commandLog": [cmd.to_dict()], "editInPlace": edit_in_place})
    body = res.json()
    assert body["status"] == "SUCCESS", (body["errors"], body["data"].get("verdict"), body["data"].get("rejected"))
    return body["data"]


def test_sandbox_copy_save_then_download_is_valid_hwpx(client):
    data = _upload_and_edit(client, "dltest-copy", edit_in_place=False)
    assert data["outputFileName"] == "dltest-copy.hwpx"
    assert "outputPath" not in data
    assert not data.get("editedInPlace")
    dl = client.get(f"/api/web-office/download/{data['outputFileName']}")
    assert dl.status_code == 200
    assert dl.content[:2] == b"PK" and len(dl.content) > 0
    assert zipfile.ZipFile(io.BytesIO(dl.content)).testzip() is None
    assert str(PR).encode() not in dl.headers.get(
        "content-disposition", "").encode()


def test_in_place_save_reports_flag_so_client_skips_download(client):
    data = _upload_and_edit(client, "dltest-inplace", edit_in_place=True)
    # 사본은 원본 반영 후 정리되므로 다운로드 대상이 아니다(404 가 정상)
    assert data["editedInPlace"] is True
    dl = client.get(f"/api/web-office/download/{data['outputFileName']}")
    assert dl.status_code == 404


def test_download_blocks_path_escape(client):
    for name in ("..%2F..%2FCLAUDE.md", "..%5C..%5CCLAUDE.md"):
        assert client.get(f"/api/web-office/download/{name}").status_code == 404


def test_editor_clean_saves_as_sandbox_copy():
    html = (VIEWER / "editor_clean.html").read_text(encoding="utf-8")
    assert "editInPlace:false" in html
    assert "d.editedInPlace?null" in html
    bridge = (VIEWER / "save_apply_bridge.mjs").read_text(encoding="utf-8")
    # 12-11 17:32 대표님 결정 — 브리지 기본값도 «새 사본»(원본 직접 수정은 명시 때만)
    assert "DEFAULT_EDIT_IN_PLACE = false" in bridge
    assert "editInPlace = DEFAULT_EDIT_IN_PLACE" in bridge
    assert "editInPlace = true" not in bridge
