"""E0(결함 수정) 재현 시험 — SPEC_HWPX_EDITOR_20261211 §5 결함 D-4~D-14.

각 시험은 «수정 전 실패 → 수정 후 통과» 를 확인하려고 먼저 만들었다.
test_*.py 는 .gitignore 가 무시하므로 *_test.py 이름을 쓴다(git add -f 금지).

카드 대응
  E0-1  D-4  : 저장 2회 연속 PASS, in-place 응답으로 재동기화 가능
  E0-2  D-5  : 같은 파일 재업로드가 편집된 사본을 열지 않음
        D-7  : apply-format 의 읽기 전용 구역 검사, 서버 in-place 차단 스위치
        D-8  : CORS 제한, source-extract·prepare-form 경로 이탈 차단
  E0-3  D-6  : & < > 가 든 값 저장 PASS(셀·문단)
        D-9  : FAIL 산출물 다운로드 차단, 접두 비교 우회 차단
        D-14 : 압축 해제 크기·항목 수 상한
  E0-4  D-1  : 문단 ≥2 셀은 inline 편집 차단(단기)
  E0-5  D-3·D-11·D-12·D-13 : 연결 안내, 계약 정합, escape, 임시 파일 uuid
"""
from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
import sys
import uuid
import zipfile
from pathlib import Path

import pytest

PR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PR))
sys.path.insert(0, str(PR / "scripts/hwpx"))

from scripts.hwpx.web_office import editor_api_route as R
from scripts.hwpx.web_office.edit_command_model import (
    make_set_cell_text_command,
)

FIXTURE = PR / "tests/fixtures/hwpx/corpus/fx_metadata_form.hwpx"
VIEWER = PR / "frontend/web_office_viewer"
PARA_ID = "par_t_s0_000_r3_c1_p0"   # 빈 칸(charPr 25) — 문단 저장 시험 대상


# ── 공용 ──────────────────────────────────────────────────────────────

def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _unique_bytes() -> bytes:
    """zip 주석만 달리한 사본 — 내용 해시를 매번 달리해 디스크 캐시 적중을 피한다."""
    buf = io.BytesIO()
    with zipfile.ZipFile(FIXTURE) as zin, zipfile.ZipFile(
            buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            zout.writestr(info, zin.read(info.filename))
        zout.comment = uuid.uuid4().hex.encode()
    return buf.getvalue()


@pytest.fixture()
def dirs(tmp_path, monkeypatch):
    # verify7 V6 은 프로젝트 내부 sandbox(tmp/) 출력만 인정 → PR/tmp 아래 고유 폴더
    tag = uuid.uuid4().hex[:8]
    out = PR / "tmp" / f"e0_test_out_{tag}"
    up = PR / "tmp" / f"e0_test_up_{tag}"
    monkeypatch.setenv("HWPX_WEB_OFFICE_API_OUTPUT_DIR", str(out))
    monkeypatch.setenv("HWPX_WEB_OFFICE_API_UPLOAD_DIR", str(up))
    from scripts.hwpx.web_office import parse_cache
    monkeypatch.setattr(parse_cache, "CACHE_ROOT", tmp_path / "parse_cache")
    yield out, up
    shutil.rmtree(out, ignore_errors=True)
    shutil.rmtree(up, ignore_errors=True)


@pytest.fixture()
def client(dirs):
    app = R.create_app()
    if app is None:
        pytest.skip("fastapi 없음")
    from fastapi.testclient import TestClient
    return TestClient(app)


def _upload(client, content: bytes | None = None) -> dict:
    res = client.post(
        "/api/web-office/hwpx-upload",
        files={"file": ("sample.hwpx", content or _unique_bytes(),
                        "application/octet-stream")})
    body = res.json()
    assert body["status"] == "SUCCESS", body
    return body["data"]


def _cell(load: dict, row: int = 3, col: int = 0) -> dict:
    return next(c for c in load["documentModel"]["cells"]
                if c["row"] == row and c["col"] == col)


def _cell_cmd(load: dict, after: str, *, cmd_id: str | None = None,
              row: int = 3, col: int = 0):
    tgt = _cell(load, row, col)
    cmd = make_set_cell_text_command(
        cell_id=tgt["cellId"], table_index=0, before=tgt["text"],
        after=after, source_document_hash=load["sourceDocumentHash"])
    return cmd.to_dict()


def _save(client, load: dict, cmds: list[dict], *, request_id: str,
          in_place: bool = False) -> dict:
    res = client.post("/api/web-office/cell-save-apply", json={
        "operation": "CELL_SAVE_APPLY", "requestId": request_id,
        "sourcePath": load["sourcePath"],
        "sourceDocumentHash": load["sourceDocumentHash"],
        "commandLog": cmds, "editInPlace": in_place})
    return res.json()


# ══ E0-1 · D-4 ═══════════════════════════════════════════════════════

def test_d4_two_consecutive_copy_saves_both_pass(client):
    """editor_clean 은 저장 뒤 문서를 다시 읽지 않고 같은 hash 로 계속 보낸다.
    사본 저장이면 원본이 안 바뀌므로 연속 저장이 모두 통과해야 한다."""
    load = _upload(client)
    c1 = _cell_cmd(load, "FIRST_EDIT_OK")
    b1 = _save(client, load, [c1], request_id="e0-two-1")
    assert b1["status"] == "SUCCESS", b1["errors"]
    # 두 번째 저장 = 첫 편집 + 둘째 편집(editor_clean 의 commandLog 는 누적)
    c2 = _cell_cmd(load, "SECOND_EDIT_OK", row=4, col=0)
    b2 = _save(client, load, [c1, c2], request_id="e0-two-2")
    assert b2["status"] == "SUCCESS", (b2["errors"], b2["data"].get("rejected"))
    for b in (b1, b2):
        dl = client.get(f"/api/web-office/download/{b['data']['outputFileName']}")
        assert dl.status_code == 200 and dl.content[:2] == b"PK"


def test_d4_in_place_response_lets_client_resync(client):
    """in-place 저장은 파일 sha 를 바꾼다. 응답이 새 문서 해시를 알려 줘야
    클라이언트가 옛 해시로 계속 보내다 거부되는 일을 피할 수 있다."""
    load = _upload(client)
    body = _save(client, load, [_cell_cmd(load, "INPLACE_ONE")],
                 request_id="e0-resync", in_place=True)
    assert body["status"] == "SUCCESS", body["errors"]
    d = body["data"]
    assert d["editedInPlace"] is True
    src = PR / load["sourcePath"]
    assert d["sourceDocumentHash"] == _sha(src)
    assert d["sourceDocumentHash"] != load["sourceDocumentHash"]


def test_e0_5_frontends_default_to_copy_save():
    """저장 기본값 = 새 사본(대표님 12-11 17:32). 원본 직접 수정은 명시 때만."""
    app = (VIEWER / "weboffice/app.mjs").read_text(encoding="utf-8")
    assert "editInPlace: true" not in app
    assert app.count("editInPlace: false") == 2     # 문단 저장·서식 적용
    ctl = (VIEWER / "weboffice/save_controller.mjs").read_text(encoding="utf-8")
    assert "editInPlace: true" not in ctl


def test_e0_5_weboffice_copy_chain_para_then_format_then_para(client, dirs):
    """weboffice 화면은 서버가 돌려준 sourcePath 로 사본을 이어받는다.
    사본 저장으로 바꿔도 문단→서식→문단 연속 편집이 끊기지 않아야 한다."""
    out, _up = dirs
    load = _upload(client)
    src0 = PR / load["sourcePath"]
    before = _sha(src0)
    env = _para_save(load, "FIRST", out)
    assert env["status"] == "SUCCESS", env["errors"]
    chain1 = env["data"]["sourcePath"]
    assert chain1 != load["sourcePath"] and not env["data"].get("editedInPlace")
    # 이어받은 사본을 다시 읽어 갱신된 해시·문서 모델을 얻는다(app.mjs 와 동일)
    l2 = client.post("/api/web-office/hwpx-load", json={
        "operation": "HWPX_EDITOR_LOAD", "sourcePath": chain1}).json()["data"]
    assert l2["sourcePath"] == chain1
    fmt = client.post("/api/web-office/apply-format", json={
        "sourcePath": chain1, "paragraphId": "par_t_s0_000_r1_c0_p0",
        "rangeAnchor": 0, "rangeFocus": 3, "overrides": {"bold": True},
        "editInPlace": False}).json()
    assert fmt["status"] == "SUCCESS", fmt["errors"]
    chain2 = fmt["data"]["sourcePath"]
    assert chain2 not in (load["sourcePath"], chain1)
    l3 = client.post("/api/web-office/hwpx-load", json={
        "operation": "HWPX_EDITOR_LOAD", "sourcePath": chain2}).json()["data"]
    env3 = _para_save(l3, "SECOND", out)
    assert env3["status"] == "SUCCESS", env3["errors"]
    assert _sha(src0) == before                      # 업로드 원본은 끝까지 무수정


# ══ E0-2 · D-5 ═══════════════════════════════════════════════════════

def test_d5_reupload_same_bytes_never_shows_previous_in_place_edit(client):
    content = _unique_bytes()
    first = _upload(client, content)
    body = _save(client, first, [_cell_cmd(first, "E0_POLLUTION")],
                 request_id="e0-pollute", in_place=True)
    assert body["data"]["editedInPlace"] is True
    second = _upload(client, content)
    # 두 번째 업로드는 편집된 사본이 아니라 방금 올린 바이트 그대로여야 한다
    assert _cell(second)["text"] != "E0_POLLUTION"
    assert _sha(PR / second["sourcePath"]) == hashlib.sha256(content).hexdigest()
    # 업로드마다 고유 사본 — 다른 사용자가 같은 내용을 올려도 사본을 공유하지 않는다
    assert second["sourcePath"] != first["sourcePath"]
    assert second["documentModel"]["sourceDocumentPath"] == second["sourcePath"]
    assert second["renderPayload"]["sourceRef"]["path"] == second["sourcePath"]


def test_d5_two_uploads_have_distinct_files_and_correct_paths(client):
    content = _unique_bytes()
    a = _upload(client, content)
    b = _upload(client, content)
    assert a["sourcePath"] != b["sourcePath"]
    assert (PR / a["sourcePath"]).is_file() and (PR / b["sourcePath"]).is_file()
    # 파싱 캐시가 두 번째 업로드에 첫 업로드 경로를 돌려주면 안 된다
    assert b["documentModel"]["sourceDocumentPath"] == b["sourcePath"]


# ══ E0-2 · D-7 ═══════════════════════════════════════════════════════

def _tmp_project(tmp_path: Path, rel: str) -> tuple[Path, Path]:
    proj = tmp_path / "proj"
    src = proj / rel
    src.parent.mkdir(parents=True)
    shutil.copyfile(FIXTURE, src)
    return proj, src


def _apply_fmt(proj: Path, rel: str, **kw):
    return R.call_apply_format(
        {"sourcePath": rel, "paragraphId": "par_t_s0_000_r1_c0_p0",
         "rangeAnchor": 0, "rangeFocus": 3, "overrides": {"bold": True}, **kw},
        project_root=proj, output_dir=proj / "tmp" / "out")


@pytest.mark.parametrize("zone", [
    "data/drafts/form_library/legacy_hwpx/t.hwpx",
    "data/recognition_corpus/t.hwpx",
    "samples/t.hwpx",
    "tests/fixtures/hwpx/t.hwpx",
])
def test_d7_apply_format_refuses_in_place_on_read_only_zones(tmp_path, zone):
    proj, src = _tmp_project(tmp_path, zone)
    before = _sha(src)
    env = _apply_fmt(proj, zone, editInPlace=True)
    assert env["status"] == "SUCCESS", env["errors"]
    d = env["data"]
    assert _sha(src) == before            # 원본(카탈로그 템플릿 등) 무수정
    assert d.get("editedInPlace") is False
    assert d.get("inPlaceRefused") == "READ_ONLY_ZONE"
    # 사본은 보존되고 sourcePath 가 사본으로 체이닝된다
    assert d["sourcePath"] != zone and (proj / d["sourcePath"]).is_file()


def test_d7_apply_format_in_place_still_works_for_user_documents(tmp_path):
    proj, src = _tmp_project(tmp_path, "uploads/mine.hwpx")
    before = _sha(src)
    env = _apply_fmt(proj, "uploads/mine.hwpx", editInPlace=True)
    d = env["data"]
    assert d["editedInPlace"] is True and d["sourcePath"] == "uploads/mine.hwpx"
    assert _sha(src) != before


def test_d7_server_switch_disables_in_place_everywhere(tmp_path, monkeypatch):
    """앱 통합 시 서버에서 in-place 를 끈다(요청값 무시) — 대표님 12-11 17:32."""
    monkeypatch.setenv("HWPX_WEB_OFFICE_DISABLE_IN_PLACE", "1")
    proj, src = _tmp_project(tmp_path, "uploads/mine.hwpx")
    before = _sha(src)
    env = _apply_fmt(proj, "uploads/mine.hwpx", editInPlace=True)
    d = env["data"]
    assert _sha(src) == before
    assert d.get("editedInPlace") is False
    assert d.get("inPlaceRefused") == "DISABLED_BY_SERVER"
    assert d["sourcePath"] != "uploads/mine.hwpx"
    # 셀 저장·문단 저장 경로도 같은 스위치를 따른다
    out = tmp_path / "o.hwpx"
    out.write_bytes(b"EDITED")
    result = {"verdict": "PASS", "outputPath": str(out)}
    R._apply_in_place_if_requested(
        result, source_rel="uploads/mine.hwpx", project_root=proj)
    assert result["editedInPlace"] is False
    assert result["inPlaceRefused"] == "DISABLED_BY_SERVER"
    assert out.is_file() and _sha(src) == before


def test_d7_health_reports_real_in_place_policy(client, monkeypatch):
    on = client.get("/api/web-office/health").json()
    assert on["data"]["inPlaceAllowed"] is True
    monkeypatch.setenv("HWPX_WEB_OFFICE_DISABLE_IN_PLACE", "1")
    off = client.get("/api/web-office/health").json()
    assert off["data"]["inPlaceAllowed"] is False
    # 기본 저장은 새 사본 — 저장소 가드가 보는 계약은 유지
    for b_ in (on, off):
        assert b_["mode"] == "SANDBOX_ONLY"
        assert b_["sourceMutationAllowed"] is False


# ══ E0-2 · D-8 ═══════════════════════════════════════════════════════

def _app_with_env(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("HWPX_WEB_OFFICE_CORS_ORIGINS", raising=False)
    else:
        monkeypatch.setenv("HWPX_WEB_OFFICE_CORS_ORIGINS", value)
    app = R.create_app()
    if app is None:
        pytest.skip("fastapi 없음")
    from fastapi.testclient import TestClient
    return TestClient(app)


def _acao(c, origin):
    r = c.get("/api/web-office/health", headers={"Origin": origin})
    return r.headers.get("access-control-allow-origin")


def test_d8_cors_default_is_localhost_only(monkeypatch):
    c = _app_with_env(monkeypatch, None)
    assert _acao(c, "https://evil.example") is None
    assert _acao(c, "http://localhost:8000") == "http://localhost:8000"
    assert _acao(c, "http://127.0.0.1:18790") == "http://127.0.0.1:18790"


def test_d8_cors_allow_list_from_env(monkeypatch):
    c = _app_with_env(monkeypatch, "https://app.example, https://b.example")
    assert _acao(c, "https://app.example") == "https://app.example"
    assert _acao(c, "https://b.example") == "https://b.example"
    assert _acao(c, "https://evil.example") is None
    assert _acao(c, "http://localhost:8000") is None   # 목록을 주면 그것만


def test_d8_cors_star_only_when_explicit(monkeypatch):
    c = _app_with_env(monkeypatch, "*")
    assert _acao(c, "https://anything.example") in ("*", "https://anything.example")


@pytest.fixture()
def _no_external(monkeypatch):
    """경로 검증 전에 외부 AI·변환이 호출되면 실패시킨다."""
    from scripts.hwpx.web_office import ai_source_extract, form_prepare

    def _boom(*a, **k):
        raise AssertionError("검증 전에 외부 호출됨")
    monkeypatch.setattr(ai_source_extract, "extract_source", _boom)
    monkeypatch.setattr(form_prepare, "prepare_form", _boom)


@pytest.mark.parametrize("bad", [
    "C:/Windows/win.ini", "/etc/passwd", "../../outside.png",
    "tests/../../outside.png", "tmp\\..\\..\\outside.png",
])
def test_d8_source_extract_rejects_paths_outside_project(
        bad, _no_external, monkeypatch):
    monkeypatch.delenv("HWPX_WEB_OFFICE_SOURCE_DIRS", raising=False)
    env = R.call_source_extract({"imagePath": bad})
    assert env["status"] == "FAILED"
    assert env["errors"][0]["code"] == "INVALID_SOURCE_PATH"


def test_d8_source_extract_rejects_non_image_inside_project(_no_external):
    env = R.call_source_extract({"imagePath": "CLAUDE.md"})
    assert env["status"] == "FAILED"
    assert env["errors"][0]["code"] == "INVALID_SOURCE_PATH"


def test_d8_source_extract_allows_configured_source_dir(monkeypatch, tmp_path):
    img = tmp_path / "biz.png"
    img.write_bytes(b"\x89PNG")
    monkeypatch.setenv("HWPX_WEB_OFFICE_SOURCE_DIRS", str(tmp_path))
    from scripts.hwpx.web_office import ai_source_extract
    seen = {}

    def _fake(path, doc_type="x"):
        seen["path"] = path
        return {"ok": True, "source": {}}
    monkeypatch.setattr(ai_source_extract, "extract_source", _fake)
    env = R.call_source_extract({"imagePath": str(img)})
    assert env["status"] == "SUCCESS" and Path(seen["path"]) == img.resolve()


@pytest.mark.parametrize("bad", [
    "C:/Windows/win.hwpx", "/etc/passwd.hwpx", "../../outside.hwpx",
    "tmp/../../outside.hwp", "CLAUDE.md",
])
def test_d8_prepare_form_rejects_paths_outside_project(bad, _no_external):
    env = R.call_prepare_form({"sourcePath": bad})
    assert env["status"] == "FAILED"
    assert env["errors"][0]["code"] == "INVALID_SOURCE_PATH"


def test_d8_prepare_form_accepts_project_relative_hwpx(monkeypatch):
    from scripts.hwpx.web_office import form_prepare
    seen = {}

    def _fake(path, **k):
        seen["path"] = path
        return {"ok": True, "sourcePath": "tmp/x.hwpx", "converted": False}
    monkeypatch.setattr(form_prepare, "prepare_form", _fake)
    rel = "tests/fixtures/hwpx/corpus/fx_metadata_form.hwpx"
    env = R.call_prepare_form({"sourcePath": rel})
    assert env["status"] == "SUCCESS" and seen["path"] == rel


# ══ E0-3 · D-6 ═══════════════════════════════════════════════════════

VALUES = ["R&D", "a<b", "x>y", 'say "hi"', "it's", "😀 emoji", "A&B <x>",
          "a&amp;b", "탭\t있음", "가" * 300]


@pytest.mark.parametrize("value", VALUES)
def test_d6_cell_save_passes_for_xml_special_values(client, value):
    load = _upload(client)
    body = _save(client, load, [_cell_cmd(load, value)],
                 request_id="e0-val-" + uuid.uuid4().hex[:8])
    assert body["status"] == "SUCCESS", (
        body["errors"], body["data"].get("verify7Verdict"),
        body["data"].get("rejected"))
    assert body["data"]["verify7Verdict"] == "PASS"
    # 받은 파일을 다시 읽어 값이 그대로인지 확인(readback)
    dl = client.get(f"/api/web-office/download/{body['data']['outputFileName']}")
    assert dl.status_code == 200
    out = PR / "tmp" / f"e0_rb_{uuid.uuid4().hex[:8]}.hwpx"
    try:
        out.write_bytes(dl.content)
        from scripts.hwpx.parser.object_cell_mapper import _parser_normalize
        from scripts.hwpx.web_office.ro_view_importer import import_hwpx_as_ro_view
        doc = import_hwpx_as_ro_view(out)
        got = next(c.text for c in doc.cells
                   if c.cellId == _cell(load)["cellId"])
        assert _parser_normalize(got) == _parser_normalize(value)
    finally:
        out.unlink(missing_ok=True)


def _para_save(load: dict, after: str, out_dir: Path):
    h = load["sourceDocumentHash"]
    cmd = {
        "commandId": "c1", "commandType": "REPLACE_TEXT_RANGE",
        "target": {"paragraphId": PARA_ID},
        "payload": {"rangeAnchor": 0, "rangeFocus": 0, "afterText": after,
                    "policy": "ANCHOR_CHARPR"},
        "forward": {"kind": "REPLACE_TEXT_RANGE", "paragraphId": PARA_ID,
                    "rangeAnchor": 0, "rangeFocus": 0, "afterText": after,
                    "applyCharPrIDRef": "25", "policy": "ANCHOR_CHARPR"},
        "expectedBefore": "", "sourceDocumentHash": h}
    return R.call_para_save_apply(
        {"operation": "PARA_SAVE_APPLY", "sourcePath": load["sourcePath"],
         "sourceDocumentHash": h, "commandLog": [cmd]},
        project_root=PR, output_dir=out_dir)


# paragraph_save_verify7.py 수정과 잠금 기준선(핀) 갱신: 대표님 12-11 18:14 «권장대로 모두 진행»
@pytest.mark.parametrize("value", [
    "abc", "R&D <x>", "a>b", "A&amp;B", "a<b", "x>y", 'say "hi"', "it's",
    "😀 emoji", "가" * 300,
])
def test_d6_para_save_v2_handles_xml_special_values(client, dirs, value):
    out, _up = dirs
    load = _upload(client)
    env = _para_save(load, value, out)
    d = env["data"]
    assert env["status"] == "SUCCESS", (env["errors"], d.get("verify7Results"))
    assert d["verify7Results"]["V2_NO_CROSS_PARAGRAPH_LEAK"] == "PASS"


def test_d6_blob_text_helper_matches_raw_and_escaped_forms():
    from scripts.hwpx.web_office.cell_save_verify7 import xml_text_count
    assert xml_text_count("<t>R&amp;D</t>", "R&D") == 1
    assert xml_text_count("<t>a&lt;b&gt;c</t>", "a<b>c") == 1
    assert xml_text_count("<t>plain</t><t>plain</t>", "plain") == 2
    assert xml_text_count("<t>x</t>", "y") == 0
    # 값 자체에 엔티티 모양이 있어도(리터럴) 이스케이프된 저장형과 맞는다
    assert xml_text_count("<t>a&amp;amp;b</t>", "a&amp;b") == 1


# ══ E0-3 · D-9 ═══════════════════════════════════════════════════════

def test_d9_failed_output_is_not_downloadable(client, monkeypatch):
    """verify7 FAIL 산출물은 다운로드 200 으로 나가면 안 된다."""
    from scripts.hwpx.web_office import cell_save_pipeline as P
    real = P.verify7

    def _fail(**kw):
        res = real(**kw)
        res["verdict"] = "FAIL"
        return res
    monkeypatch.setattr(P, "verify7", _fail)
    load = _upload(client)
    rid = "e0-failed-" + uuid.uuid4().hex[:6]
    body = _save(client, load, [_cell_cmd(load, "WILL_FAIL")], request_id=rid)
    assert body["status"] == "FAILED"
    assert body["data"].get("outputFileName") in (None, "")
    assert client.get(f"/api/web-office/download/{rid}.hwpx").status_code == 404


def test_d9_download_prefix_sibling_is_not_inside_output_dir(tmp_path):
    out_dir = tmp_path / "web_office_edits"
    sibling = tmp_path / "web_office_edits_secret"
    out_dir.mkdir()
    sibling.mkdir()
    (sibling / "s.hwpx").write_bytes(b"SECRET")
    (out_dir / "ok.hwpx").write_bytes(b"OK")
    assert R._resolve_output_download(out_dir, "ok.hwpx") is not None
    # 구분자 없는 접두 비교(startswith)는 형제 폴더를 통과시킨다
    assert R._resolve_output_download(
        out_dir, "../web_office_edits_secret/s.hwpx") is None
    assert R._resolve_output_download(out_dir, "../../etc/passwd") is None
    assert R._resolve_output_download(out_dir, "missing.hwpx") is None


# ══ E0-3 · D-14 ══════════════════════════════════════════════════════

def _bomb_bytes(entry_mb: int, entries: int = 1) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i in range(entries):
            z.writestr(f"Contents/big{i}.xml", b"0" * (entry_mb * 1024 * 1024))
    return buf.getvalue()


def test_d14_zip_bomb_rejected_by_uncompressed_cap(client, monkeypatch):
    monkeypatch.setattr(R, "UPLOAD_MAX_UNCOMPRESSED_BYTES", 2 * 1024 * 1024)
    data = _bomb_bytes(8)
    assert len(data) < 100 * 1024          # 작게 압축되는 폭탄
    res = client.post("/api/web-office/hwpx-upload",
                      files={"file": ("bomb.hwpx", data, "application/zip")})
    body = res.json()
    assert body["status"] == "FAILED"
    assert body["errors"][0]["code"] == "ZIP_TOO_LARGE_UNCOMPRESSED"


def test_d14_too_many_entries_rejected(client, monkeypatch):
    monkeypatch.setattr(R, "UPLOAD_MAX_ZIP_ENTRIES", 5)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i in range(20):
            z.writestr(f"f{i}.xml", b"x")
    res = client.post("/api/web-office/hwpx-upload",
                      files={"file": ("many.hwpx", buf.getvalue(),
                                      "application/zip")})
    body = res.json()
    assert body["status"] == "FAILED"
    assert body["errors"][0]["code"] == "ZIP_TOO_MANY_ENTRIES"


def test_d14_normal_hwpx_still_accepted(client):
    _upload(client)


# ══ E0-4 · D-1(단기) ═════════════════════════════════════════════════

def _node_eval(script: str) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    p = subprocess.run([node, "--input-type=module", "-e", script],
                       capture_output=True, text=True, encoding="utf-8",
                       cwd=str(VIEWER), timeout=60, check=False)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def test_d1_multi_paragraph_cells_are_not_inline_editable():
    out = _node_eval(
        'import {canInlineEditCell} from "./cell_edit_state.mjs";'
        'const r=[canInlineEditCell({paragraphs:[{}]}),'
        'canInlineEditCell({paragraphs:[{},{}]}),'
        'canInlineEditCell({paragraphs:[]}),'
        'canInlineEditCell({}),'
        'canInlineEditCell({paragraphs:new Array(10).fill({})})];'
        'console.log(JSON.stringify(r));')
    assert out == "[true,false,true,true,false]"


def test_d1_editor_clean_blocks_multi_paragraph_cells_with_notice():
    html = (VIEWER / "editor_clean.html").read_text(encoding="utf-8")
    start = html.index("function startEdit(")
    body = html[start:html.index("function doUndo", start)]
    assert "canInlineEditCell(" in body
    # 차단은 편집 상태 진입(enterCellEdit)보다 앞서야 한다
    assert body.index("canInlineEditCell(") < body.index("enterCellEdit(")
    assert "문단" in body and "setStatus(" in body


# ══ E0-5 · D-3·D-12·D-13 ═════════════════════════════════════════════

def test_d3_editor_clean_checks_server_health_on_start():
    html = (VIEWER / "editor_clean.html").read_text(encoding="utf-8")
    assert "/api/web-office/health" in html
    assert "편집 서버에 연결" in html


def test_d12_weboffice_edit_escapes_ai_review_and_log():
    html = (VIEWER / "weboffice_edit.html").read_text(encoding="utf-8")
    assert "const esc=" in html
    start = html.index("function renderReview(")
    review = html[start:html.index("function renderAll", start)]
    for raw in ("${p.value}", "${p.label", "${p.pid}"):
        assert raw not in review, f"미이스케이프: {raw}"
    assert "esc(p.value)" in review and "esc(" in review
    s2 = html.index("function renderSide(")
    side = html[s2:html.index("function renderStatus", s2)]
    assert "${c.payload.insertText}" not in side
    assert "esc(" in side


def test_d13_apply_format_patch_file_name_is_unique(tmp_path, monkeypatch):
    """같은 원본에 서식 요청이 겹쳐도 임시 파일이 서로 덮어쓰지 않는다."""
    from scripts.hwpx.web_office import apply_format_bridge as B
    names: list[str] = []
    real = B.run_para_edit_e2e

    def _spy(**kw):
        names.append(Path(kw["source_path"]).name)
        return real(**kw)
    monkeypatch.setattr(B, "run_para_edit_e2e", _spy)
    proj, _src = _tmp_project(tmp_path, "uploads/mine.hwpx")
    for _ in range(2):
        env = _apply_fmt(proj, "uploads/mine.hwpx")
        assert env["status"] == "SUCCESS", env["errors"]
    assert len(names) == 2 and names[0] != names[1]
    assert all(n.startswith("__hdrpatch_") for n in names)
    # 정상 종료면 임시 파일이 남지 않는다
    assert not list((proj / "tmp" / "out").glob("__hdrpatch_*"))


def test_d13_patch_file_removed_even_when_e2e_raises(tmp_path, monkeypatch):
    from scripts.hwpx.web_office import apply_format_bridge as B

    def _boom(**kw):
        raise RuntimeError("e2e 실패")
    monkeypatch.setattr(B, "run_para_edit_e2e", _boom)
    proj, _src = _tmp_project(tmp_path, "uploads/mine.hwpx")
    with pytest.raises(RuntimeError):
        _apply_fmt(proj, "uploads/mine.hwpx")
    assert not list((proj / "tmp" / "out").glob("__hdrpatch_*"))


# ══ 잠금 핀(대표님 12-11 18:14 승인) ═════════════════════════════════

def test_lock_pin_matches_approved_para_verify7_and_detects_change(tmp_path):
    from scripts.hwpx.web_office.lock_pins import PINS, file_pin, lock_diff_argv
    rel = "scripts/hwpx/web_office/paragraph_save_verify7.py"
    assert file_pin(PR / rel) == PINS[rel]
    ok = subprocess.run(lock_diff_argv("HEAD", rel), capture_output=True,
                        text=True, cwd=str(PR), check=False)
    assert ok.returncode == 0 and not ok.stdout.strip()
    # 핀이 어긋나면(승인 뒤 또 바뀜) 출력이 생겨 잠금 시험이 실패한다
    fake = tmp_path / "x.py"
    fake.write_text("changed", encoding="utf-8")
    bad = subprocess.run(
        [sys.executable, "-c", lock_diff_argv("HEAD", rel)[2], str(fake),
         PINS[rel]], capture_output=True, text=True, check=False)
    assert "PIN_MISMATCH" in bad.stdout
    # 핀 없는 파일은 기존 git diff 잠금 그대로
    assert lock_diff_argv("b992ad6", "a.py")[:3] == ["git", "diff", "b992ad6"]
