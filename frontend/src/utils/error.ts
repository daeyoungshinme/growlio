type FastApiDetail = string | { msg: string; loc?: unknown[]; type?: string }[];

export interface AxiosLikeError {
  response?: {
    status?: number;
    data?: { detail?: FastApiDetail; code?: string };
  };
}

export function getHttpStatus(error: unknown): number | undefined {
  return (error as AxiosLikeError)?.response?.status;
}

/** 백엔드 `AppError.code` — 문구 대신 분기에 쓰는 기계용 코드(없으면 undefined) */
export function getErrorCode(error: unknown): string | undefined {
  const code = (error as AxiosLikeError)?.response?.data?.code;
  return typeof code === "string" ? code : undefined;
}

function parseDetail(detail: FastApiDetail): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((e) => (typeof e === "string" ? e : e.msg)).join(", ");
  }
  return "오류가 발생했습니다";
}

export function extractErrorMessage(error: unknown, fallback = "오류가 발생했습니다"): string {
  if (typeof error === "string") return error;
  const data = (error as { response?: { data?: { detail?: FastApiDetail } } })?.response?.data;
  if (data?.detail !== undefined) return parseDetail(data.detail);
  if (error instanceof Error) return error.message || fallback;
  return fallback;
}
