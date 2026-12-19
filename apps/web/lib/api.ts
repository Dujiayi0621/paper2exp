const CSRF_COOKIE = "p2e_csrf";

export class ApiError extends Error {
  code: string;
  status: number;
  details: unknown;
  traceId?: string;

  constructor(status: number, code: string, message: string, details?: unknown, traceId?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
    this.traceId = traceId;
  }
}

function readCookie(name: string): string {
  if (typeof document === "undefined") return "";
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : "";
}

interface RequestOptions extends Omit<RequestInit, "body"> {
  json?: unknown;
  form?: FormData;
  skipAuthRedirect?: boolean;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = (options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  let body: BodyInit | undefined;
  if (options.form) {
    body = options.form;
  } else if (options.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.json);
  }
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const csrf = readCookie(CSRF_COOKIE);
    if (csrf) headers.set("X-CSRF-Token", csrf);
  }
  let response: Response;
  try {
    response = await fetch(path, {
      ...options,
      method,
      headers,
      body,
      credentials: "include",
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "E_NETWORK", "无法连接服务，请确认后端已启动后重试");
  }
  const contentType = response.headers.get("content-type") || "";
  const raw = await response.text();
  let payload: unknown = null;
  if (raw) {
    if (contentType.includes("application/json")) {
      try {
        payload = JSON.parse(raw);
      } catch {
        payload = null;
      }
    } else {
      payload = raw;
    }
  }
  if (!response.ok) {
    const envelope = payload as
      | { error?: { code?: string; message?: string; details?: unknown; trace_id?: string } }
      | null;
    const err = envelope?.error;
    if (response.status === 401 && !options.skipAuthRedirect && typeof window !== "undefined") {
      if (window.location.pathname !== "/login") {
        window.location.href = "/login";
      }
    }
    throw new ApiError(
      response.status,
      err?.code || `E_HTTP_${response.status}`,
      err?.message || `请求失败（HTTP ${response.status}）`,
      err?.details,
      err?.trace_id,
    );
  }
  return payload as T;
}

export const api = {
  get<T>(path: string, options?: RequestOptions) {
    return request<T>(path, { ...options, method: "GET" });
  },
  post<T>(path: string, json?: unknown, options?: RequestOptions) {
    return request<T>(path, { ...options, method: "POST", json });
  },
  patch<T>(path: string, json?: unknown, options?: RequestOptions) {
    return request<T>(path, { ...options, method: "PATCH", json });
  },
  delete<T>(path: string, options?: RequestOptions) {
    return request<T>(path, { ...options, method: "DELETE" });
  },
  upload<T>(path: string, form: FormData, options?: RequestOptions) {
    return request<T>(path, { ...options, method: "POST", form });
  },
};

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.traceId ? `${error.message}（trace: ${error.traceId.slice(0, 8)}）` : error.message;
  }
  if (error instanceof Error) return error.message;
  return "发生未知错误";
}
