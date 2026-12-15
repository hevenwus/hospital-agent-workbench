import type {
  ChatRequest,
  ChatResponse,
  HealthResponse,
  HITLDecision,
  HITLResponse,
  PendingHITLList,
  SessionHistory,
  SessionList,
} from "./types";

function baseUrl() {
  const raw = process.env.NEXT_PUBLIC_API_BASE?.trim();
  if (!raw) return "/backend";
  return raw.replace(/\/$/, "");
}

/** 统一 API 错误：message 为中文可读文案，status 供调用方做文案映射。 */
export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

const DEFAULT_TIMEOUT_MS = 120_000;

function describe(status: number, detail: unknown): string {
  if (typeof detail === "string" && detail.trim()) return detail.trim();
  switch (status) {
    case 400:
      return "请求内容不合法";
    case 404:
      return "资源不存在";
    case 422:
      return "输入不合法，请检查后重试";
    case 429:
      return "请求过于频繁，请稍等片刻再试";
    case 502:
      return "智能助手暂时不可用，请稍后重试或联系人工";
    case 503:
      return "服务繁忙，请稍后重试";
    default:
      return status >= 500 ? "服务异常，请稍后重试" : "请求失败，请稍后重试";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${baseUrl()}${path}`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);
  let res: Response;
  try {
    res = await fetch(url, {
      ...init,
      signal: controller.signal,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers || {}),
      },
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") {
      throw new ApiError(0, "请求超时，请稍后重试");
    }
    throw new ApiError(0, "无法连接后端，请确认服务已启动");
  } finally {
    clearTimeout(timer);
  }

  if (!res.ok) {
    let detail: unknown = null;
    try {
      const body = await res.json();
      detail = body?.detail;
      if (Array.isArray(detail)) detail = null; // Pydantic 校验详情不展示给用户
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, describe(res.status, detail));
  }
  return (await res.json()) as T;
}

export function getHealth() {
  return request<HealthResponse>("/api/v1/health");
}

export function postChat(body: ChatRequest) {
  return request<ChatResponse>("/api/v1/chat", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function postHitl(body: HITLDecision) {
  return request<HITLResponse>("/api/v1/hitl/decide", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getSession(sessionId: string) {
  return request<SessionHistory>(
    `/api/v1/sessions/${encodeURIComponent(sessionId)}`
  );
}

export function getSessions(limit = 20, offset = 0) {
  return request<SessionList>(
    `/api/v1/sessions?limit=${limit}&offset=${offset}`
  );
}

export function getPendingHitl(status = "pending", limit = 50) {
  return request<PendingHITLList>(
    `/api/v1/hitl/pending?status=${encodeURIComponent(status)}&limit=${limit}`
  );
}
