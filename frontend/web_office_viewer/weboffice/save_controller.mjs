/* save_controller — 검증(+readback) 후 새 사본(sandbox) 저장.
 *
 * save_apply_bridge(postCellSaveApply) 위. 기본은 새 사본 저장이다
 * (대표님 12-11 17:32 — 07-24 의 원본 직접 수정 기본값을 되돌림). 원본
 * 직접 수정(editInPlace)은 호출자가 명시하고 서버가 허용할 때만 동작하며,
 * 그 응답은 editedInPlace 로 알려 준다. writer 직접 호출 없음.
 */
import { postCellSaveApply } from "../save_apply_bridge.mjs";

export function createSaveController({ getState, getSourcePath }) {
  let lastOutput = null;
  return {
    async save() {
      const r = await postCellSaveApply({
        state: getState(),
        sourcePath: getSourcePath(),
        requestId: "wo-" + Date.now(),
      });
      if (r && r.status === "FAILED") {
        return {
          ok: false,
          code: (r.errors && r.errors[0] && r.errors[0].code) || "FAIL",
        };
      }
      const d = (r && r.data) || r || {};
      // editInPlace 반영 후엔 sandbox 산출물이 삭제되므로(원본에 이미
      // 덮어씀) outputFileName 이 있어도 다운로드 대상이 아니다.
      lastOutput = d.editedInPlace ? null : (d.outputFileName || null);
      return { ok: true, output: lastOutput, editedInPlace: !!d.editedInPlace };
    },
    lastOutput: () => lastOutput,
    downloadUrl: () =>
      lastOutput
        ? "/api/web-office/download/" + encodeURIComponent(lastOutput)
        : null,
  };
}
