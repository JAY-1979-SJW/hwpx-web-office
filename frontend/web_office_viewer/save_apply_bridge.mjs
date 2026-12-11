export const CELL_SAVE_APPLY_OPERATION = "CELL_SAVE_APPLY";
export const DEFAULT_CELL_SAVE_ENDPOINT = "/api/web-office/cell-save-apply";
// 저장 기본값 = 새 사본(원본 무수정). true 는 호출자가 명시해야 한다.
export const DEFAULT_EDIT_IN_PLACE = false;

export function unwrapBackendSaveApplyResponse(body) {
  if (body && body.status === "SUCCESS" && body.data) return body.data;
  return body;
}

export function buildCellSaveApplyRequest({
  state,
  sourcePath,
  requestId,
  dryRunOnly = false,
  editInPlace = DEFAULT_EDIT_IN_PLACE,
}) {
  if (!state || !Array.isArray(state.commandLog)) {
    throw new Error("state.commandLog is required");
  }
  if (state.commandLog.length === 0) {
    return { status: "NOOP", reason: "commandLog empty" };
  }
  if (!sourcePath || typeof sourcePath !== "string") {
    throw new Error("sourcePath is required");
  }
  return {
    operation: CELL_SAVE_APPLY_OPERATION,
    requestId,
    sourcePath,
    sourceDocumentHash: state.sourceDocumentHash,
    dryRunOnly,
    commandLog: state.commandLog,
    // 기본은 새 사본 저장(대표님 12-11 17:32 — 07-24 의 원본 직접 수정
    // 기본값을 되돌림). 원본 직접 수정은 호출자가 true 를 명시하고 서버가
    // 허용할 때만 동작한다(서버 스위치 HWPX_WEB_OFFICE_DISABLE_IN_PLACE).
    editInPlace,
  };
}

export async function postCellSaveApply({
  state,
  sourcePath,
  endpoint = DEFAULT_CELL_SAVE_ENDPOINT,
  requestId,
  dryRunOnly = false,
  editInPlace = DEFAULT_EDIT_IN_PLACE,
  fetchImpl = globalThis.fetch,
}) {
  const payload = buildCellSaveApplyRequest({
    state, sourcePath, requestId, dryRunOnly, editInPlace,
  });
  if (payload.status === "NOOP") return payload;
  if (typeof fetchImpl !== "function") {
    throw new Error("fetch implementation is required");
  }
  const response = await fetchImpl(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body = await response.json();
  if (!response.ok) {
    const detail = body && (body.reason || body.errors?.[0]?.message)
      ? (body.reason || body.errors[0].message)
      : response.statusText;
    throw new Error(`cell save apply failed: ${detail}`);
  }
  return unwrapBackendSaveApplyResponse(body);
}
