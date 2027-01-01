import {
  Exam,
  ExamRubric,
  Submission,
  Batch,
  UsageMetrics,
  BenchmarkSummary,
  GradedAnswer
} from "./types";

export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

// Auth token storage in browser localStorage
export function isTokenExpired(token: string): boolean {
  try {
    const parts = token.split(".");
    if (parts.length < 2) return true;
    const base64Url = parts[1];
    const base64 = base64Url.replace(/-/g, "+").replace(/_/g, "/");
    const jsonPayload = decodeURIComponent(
      atob(base64)
        .split("")
        .map((c) => "%" + ("00" + c.charCodeAt(0).toString(16)).slice(-2))
        .join("")
    );
    const parsed = JSON.parse(jsonPayload);
    if (parsed.exp && typeof parsed.exp === "number") {
      // Expired if current time exceeds exp (with 5-second clock skew buffer)
      return parsed.exp * 1000 <= Date.now() + 5000;
    }
    return false;
  } catch {
    return true;
  }
}

export function getAuthToken(): string | null {
  if (typeof window === "undefined") return null;
  const token = localStorage.getItem("papergrade_jwt");
  if (!token) return null;
  if (isTokenExpired(token)) {
    removeAuthToken();
    return null;
  }
  return token;
}

export function setAuthToken(token: string, user?: any): void {
  if (typeof window === "undefined") return;
  localStorage.setItem("papergrade_jwt", token);
  if (user) {
    setStoredUser(user);
  }
}

export function setStoredUser(user: any): void {
  if (typeof window === "undefined" || !user) return;
  try {
    localStorage.setItem("papergrade_user", JSON.stringify(user));
  } catch {}
}

export function getStoredUser(): any | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = localStorage.getItem("papergrade_user");
    if (raw) {
      return JSON.parse(raw);
    }
  } catch {}
  return getStoredUserPayload();
}

export function removeAuthToken(): void {
  if (typeof window === "undefined") return;
  localStorage.removeItem("papergrade_jwt");
  localStorage.removeItem("papergrade_user");
  clearApiCache();
  clearPortalStateCache();
}

const inFlightRequests = new Map<string, Promise<any>>();
let _cachedVapidPublicKey: string | null = null;
let _cachedPortalEtag: string | null = null;
let _cachedPortalState: any = null;

export function clearPortalStateCache(): void {
  _cachedPortalEtag = null;
  _cachedPortalState = null;
}

export function clearApiCache(keyPrefix?: string): void {
  if (!keyPrefix) {
    inFlightRequests.clear();
    clearPortalStateCache();
  } else {
    for (const k of Array.from(inFlightRequests.keys())) {
      if (k.startsWith(keyPrefix)) {
        inFlightRequests.delete(k);
      }
    }
    if (keyPrefix.startsWith("submissions") || keyPrefix.startsWith("portal") || keyPrefix.startsWith("exams")) {
      clearPortalStateCache();
    }
  }
}

export async function fetchWithCache<T>(
  key: string,
  fetcher: () => Promise<T>,
  _ttlMs: number = 30000,
  timeoutMs: number = 25000
): Promise<T> {
  if (inFlightRequests.has(key)) {
    return inFlightRequests.get(key) as Promise<T>;
  }

  // Hard safety timeout so an in-flight request can NEVER freeze the client indefinitely
  let timerId: any = null;
  const timeoutPromise = new Promise<never>((_, reject) => {
    timerId = setTimeout(() => {
      inFlightRequests.delete(key);
      reject(new Error(`Request timed out after ${timeoutMs}ms: ${key}`));
    }, timeoutMs);
  });

  const promise = Promise.race([fetcher(), timeoutPromise])
    .then((data) => {
      if (timerId) clearTimeout(timerId);
      if (inFlightRequests.get(key) === promise) {
        inFlightRequests.delete(key);
      }
      return data;
    })
    .catch((err) => {
      if (timerId) clearTimeout(timerId);
      if (inFlightRequests.get(key) === promise) {
        inFlightRequests.delete(key);
      }
      throw err;
    });

  inFlightRequests.set(key, promise);
  return promise;
}

export function getStoredUserPayload(): any | null {
  const token = getAuthToken();
  if (!token) return null;
  try {
    const parts = token.split(".");
    if (parts.length < 2) return null;
    const base64Url = parts[1];
    const base64 = base64Url.replace(/-/g, "+").replace(/_/g, "/");
    const jsonPayload = decodeURIComponent(
      atob(base64)
        .split("")
        .map((c) => "%" + ("00" + c.charCodeAt(0).toString(16)).slice(-2))
        .join("")
    );
    const parsed = JSON.parse(jsonPayload);
    return {
      id: parsed.sub,
      role: parsed.role,
      email: parsed.email,
      full_name: parsed.full_name,
      institute_id: parsed.institute_id,
      branch_id: parsed.branch_id,
    };
  } catch {
    return null;
  }
}

export function getAuthHeaders(): HeadersInit {
  const token = getAuthToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export function parseErrorDetail(err: any, fallback: string = "Request failed"): string {
  if (!err) return fallback;
  if (typeof err === "string") return err;
  if (typeof err.detail === "string") return err.detail;
  if (Array.isArray(err.detail)) {
    return err.detail
      .map((e: any) => {
        if (typeof e === "string") return e;
        if (e && typeof e === "object") {
          const loc = e.loc ? e.loc.filter((l: any) => l !== "body").join(".") : "";
          const msg = e.msg || e.detail || JSON.stringify(e);
          return loc ? `${loc}: ${msg}` : msg;
        }
        return String(e);
      })
      .join("; ");
  }
  if (err.detail && typeof err.detail === "object") {
    return err.detail.message || err.detail.msg || JSON.stringify(err.detail);
  }
  if (err.message && typeof err.message === "string") return err.message;
  return fallback;
}

async function fetchWithTimeout(url: string, init: RequestInit, timeoutMs: number): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Primary read goes directly to API_BASE with an 8s timeout; only if the direct
 * socket fails or times out (never on HTTP 4xx/5xx), retries via same-origin
 * /api/... (proxied server-to-server by Next.js/Vercel rewrites).
 */
async function fetchApiReadWithFallback(
  path: string,
  init: RequestInit = {},
  timeoutMs = 8000
): Promise<Response> {
  try {
    return await fetchWithTimeout(`${API_BASE}${path}`, init, timeoutMs);
  } catch (err) {
    if (typeof window !== "undefined" && API_BASE && !API_BASE.startsWith("/")) {
      return await fetchWithTimeout(path, init, 12000);
    }
    throw err;
  }
}

function buildHttpError(res: Response, message: string, clearAuthOn401 = true): Error {
  if (res.status === 401 && clearAuthOn401) {
    removeAuthToken();
  }
  const error: any = new Error(message);
  error.status = res.status;
  if (res.status >= 400 && res.status < 500 && res.status !== 408 && res.status !== 429) {
    error.nonRetryable = true;
  }
  return error;
}

export async function safeJson<T = any>(
  res: Response,
  fallbackDetail = "Request failed",
  options?: { clearAuthOn401?: boolean }
): Promise<T> {
  // P0-9: Clear stale/revoked auth token on 401 by default (opt-out on login/claim/reset)
  const clearAuthOn401 = options?.clearAuthOn401 ?? true;
  let text = "";
  try {
    text = await res.text();
  } catch (err: any) {
    if (!res.ok) {
      throw buildHttpError(
        res,
        `Server returned HTTP ${res.status}: ${res.statusText || fallbackDetail}`,
        clearAuthOn401
      );
    }
    throw new Error(`Failed to read response: ${err.message}`);
  }

  if (!text || !text.trim()) {
    if (!res.ok) {
      throw buildHttpError(
        res,
        `Server returned HTTP ${res.status}: ${res.statusText || fallbackDetail}`,
        clearAuthOn401
      );
    }
    return {} as T;
  }

  let data: any;
  try {
    data = JSON.parse(text);
  } catch (parseErr: any) {
    if (!res.ok) {
      const cleanSnippet = text.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim().slice(0, 150);
      throw buildHttpError(
        res,
        `Server returned HTTP ${res.status}: ${cleanSnippet || res.statusText || fallbackDetail}`,
        clearAuthOn401
      );
    }
    throw new Error(`Invalid JSON received from server: ${parseErr.message}`);
  }

  if (!res.ok) {
    throw buildHttpError(
      res,
      parseErrorDetail(data, `Server returned HTTP ${res.status}: ${res.statusText || fallbackDetail}`),
      clearAuthOn401
    );
  }
  return data as T;
}

export interface WindowStatus {
  exam_id: string;
  is_active: boolean;
  is_in_grace: boolean;
  seconds_remaining: number;
  grace_seconds_remaining: number;
  opened_at: string | null;
  deadline_at: string | null;
  grace_deadline_at: string | null;
  reopen_count?: number;
  closed_at?: string | null;
  seconds_since_closed?: number | null;
  seconds_until_card_expires?: number;
  should_display?: boolean;
  [key: string]: any;
}

export const api = {
  API_BASE,

  // -------------------------------------------------------------
  // Authentication & Identity
  // -------------------------------------------------------------
  async login(credentials: { email?: string; username?: string; password: string } | FormData): Promise<{
    access_token: string;
    token_type: string;
    role: string;
    user_id: string;
    full_name: string;
    user?: any;
  }> {
    let body: any;
    let headers: HeadersInit = {};

    if (credentials instanceof FormData) {
      const email = (credentials.get("email") || credentials.get("username") || "") as string;
      const password = (credentials.get("password") || "") as string;
      body = JSON.stringify({ email, password });
      headers = { "Content-Type": "application/json" };
    } else {
      body = JSON.stringify({
        email: credentials.email || credentials.username,
        password: credentials.password,
      });
      headers = { "Content-Type": "application/json" };
    }

    const res = await fetch(`${API_BASE}/api/auth/login`, {
      method: "POST",
      headers,
      body,
    });
    const data = await safeJson(res, "Invalid email or password", { clearAuthOn401: false });
    const userPayload = data.user || {
      id: data.user_id,
      role: data.role,
      full_name: data.full_name,
      institute_id: data.institute_id,
      branch_id: data.branch_id,
    };
    setAuthToken(data.access_token, userPayload);
    clearApiCache();
    return {
      access_token: data.access_token,
      token_type: data.token_type || "bearer",
      role: data.user?.role || data.role,
      user_id: data.user?.id || data.user_id,
      id: data.user?.id || data.user_id,
      full_name: data.user?.full_name || data.full_name,
      institute_id: data.user?.institute_id || data.institute_id,
      branch_id: data.user?.branch_id || data.branch_id,
      user: data.user,
      ...(data.user || {}),
    };
  },

  async claimAccount(data: { roll_number: string; password: string; student_id_num?: string }): Promise<{ access_token: string; role: string; user_id: string; full_name: string }> {
    const res = await fetch(`${API_BASE}/api/auth/claim-account`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    const resData = await safeJson(res, "Failed to claim account", { clearAuthOn401: false });
    setAuthToken(resData.access_token, {
      id: resData.user_id,
      role: resData.role,
      full_name: resData.full_name,
    });
    return resData;
  },

  // -------------------------------------------------------------
  // Parent Portal (read-only)
  // -------------------------------------------------------------
  async parentLookup(data: { roll_number: string; phone_number: string }): Promise<{
    confirm_token: string;
    primary_student: any;
    linked_students: any[];
  }> {
    const res = await fetch(`${API_BASE}/api/auth/parent-lookup`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    return safeJson(res, "No student found matching this roll number and mobile number.", { clearAuthOn401: false });
  },

  async parentConfirm(confirmToken: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/auth/parent-confirm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm_token: confirmToken }),
    });
    const data = await safeJson(res, "Could not complete parent sign-in.", { clearAuthOn401: false });
    setAuthToken(data.access_token, data.user);
    clearApiCache();
    return data;
  },

  async getParentPortalState(studentId?: string): Promise<any> {
    const qs = studentId ? `?student_id=${encodeURIComponent(studentId)}` : "";
    const res = await fetch(`${API_BASE}/api/parent/portal-state${qs}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to load parent portal.");
  },

  async getParentPastSubmissions(params: {
    studentId?: string;
    page?: number;
    limit?: number;
    search?: string;
    subject?: string;
    status?: string;
  }): Promise<any> {
    const search = new URLSearchParams();
    if (params.studentId) search.set("student_id", params.studentId);
    search.set("page", String(params.page || 1));
    search.set("limit", String(params.limit || 10));
    if (params.search && params.search.trim()) search.set("search", params.search.trim());
    if (params.subject && params.subject !== "ALL") search.set("subject", params.subject);
    if (params.status && params.status !== "ALL") search.set("status", params.status);
    const res = await fetch(`${API_BASE}/api/parent/past-submissions?${search.toString()}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to load past exams.");
  },

  async getParentRevaluations(studentId?: string): Promise<any[]> {
    const qs = studentId ? `?student_id=${encodeURIComponent(studentId)}` : "";
    const res = await fetch(`${API_BASE}/api/parent/revaluations${qs}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to load revaluation history.");
  },

  getParentInvitesPdfUrl(batchId: string) {
    const token = getAuthToken();
    const qs = token ? `?token=${encodeURIComponent(token)}` : "";
    return `${API_BASE}/api/exports/parent-invites-pdf/${batchId}${qs}`;
  },

  /**
   * Silently extends valid non-parent JWT tokens back to a full 14-day window
   * whenever remaining lifetime drops below 10 days (including existing 7-day tokens).
   */
  async refreshSessionToken(): Promise<void> {
    if (typeof window === "undefined") return;
    const w = window as unknown as {
      __pgRefreshInFlight?: Promise<void> | null;
      __pgRefreshBackoffUntil?: number;
    };
    if (w.__pgRefreshInFlight) return w.__pgRefreshInFlight;
    if (w.__pgRefreshBackoffUntil && Date.now() < w.__pgRefreshBackoffUntil) return;

    const token = getAuthToken();
    if (!token) return;
    try {
      const parts = token.split(".");
      if (parts.length !== 3) return;
      const b64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
      const pad = b64.length % 4 ? "=".repeat(4 - (b64.length % 4)) : "";
      const payload = JSON.parse(atob(b64 + pad));
      if (!payload?.exp || payload?.role === "PARENT") return;
      const remainingMs = payload.exp * 1000 - Date.now();
      const TEN_DAYS_MS = 10 * 24 * 60 * 60 * 1000;
      if (remainingMs <= 0 || remainingMs >= TEN_DAYS_MS) return;

      w.__pgRefreshInFlight = (async () => {
        try {
          const res = await fetch(`${API_BASE}/api/auth/refresh`, {
            method: "POST",
            headers: { ...getAuthHeaders() },
          });
          if (!res.ok) {
            w.__pgRefreshBackoffUntil = Date.now() + 5 * 60 * 1000;
            return;
          }
          const data = await res.json();
          if (data?.access_token) {
            setAuthToken(data.access_token);
          }
        } catch {
          w.__pgRefreshBackoffUntil = Date.now() + 5 * 60 * 1000;
        } finally {
          w.__pgRefreshInFlight = null;
        }
      })();
      return await w.__pgRefreshInFlight;
    } catch {
      // Non-fatal: keep existing valid token
    }
  },

  async getMe(forceRefresh: boolean = false): Promise<{
    id: string;
    email: string;
    role: string;
    full_name: string;
    roll_number?: string;
    student_id?: string;
    student_id_num?: string;
    google_email?: string;
    google_picture?: string;
    google_linked_at?: string;
    branch_id?: string;
    institute_id?: string;
    has_changed_password?: number;
    student?: {
      student_id?: string;
      student_id_num?: string;
      roll_number?: string;
      batch_id?: string;
    };
  }> {
    if (forceRefresh) clearApiCache("auth:me");
    return fetchWithCache("auth:me", async () => {
      try {
        const res = await fetchApiReadWithFallback("/api/auth/me", {
          headers: { ...getAuthHeaders() },
          cache: "no-store",
        });
        if (res.status === 401) {
          removeAuthToken();
          throw new Error("Unauthorized");
        }
        if (!res.ok) {
          // Do not wipe token on 502/503/504 or temporary backend restarts!
          const existing = getStoredUser();
          if (existing) return existing;
          throw new Error(`Server temporarily unavailable (${res.status})`);
        }
        const meData = await safeJson(res, "Failed to fetch user profile");
        setStoredUser(meData);
        return meData;
      } catch (err: any) {
        if (err.message === "Unauthorized") throw err;
        const existing = getStoredUser();
        if (existing) return existing;
        throw err;
      }
    }, 45000); // 45s cache
  },

  logout(): void {
    removeAuthToken();
    clearApiCache();
  },

  async logoutServer(): Promise<void> {
    const token = getAuthToken();
    if (!token) return;
    try {
      await fetch(`${API_BASE}/api/auth/logout`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        keepalive: true,
      });
    } catch {
      // Best-effort server revocation; client localStorage cleanup still executes
    }
  },

  async listActiveSessions(): Promise<{
    current_session_id?: string | null;
    sessions: Array<{
      id: string;
      is_current: boolean;
      device_label: string;
      auth_method: string;
      ip_address?: string | null;
      last_active_at: string;
      created_at: string;
      expires_at: string;
    }>;
  }> {
    const res = await fetch(`${API_BASE}/api/auth/sessions`, {
      headers: getAuthHeaders(),
      cache: "no-store",
    });
    return safeJson(res, "Failed to fetch active sessions");
  },

  async revokeSession(sessionId: string): Promise<{
    status: string;
    revoked_session_id: string;
    revoked_current: boolean;
  }> {
    const res = await fetch(`${API_BASE}/api/auth/sessions/${encodeURIComponent(sessionId)}`, {
      method: "DELETE",
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to revoke session");
  },

  async revokeOtherSessions(): Promise<{
    status: string;
    revoked_count: number;
    kept_session_id?: string | null;
  }> {
    const res = await fetch(`${API_BASE}/api/auth/sessions?keep_current=true`, {
      method: "DELETE",
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to sign out other devices");
  },

  // -------------------------------------------------------------
  // Password Reset & Email OTP Flow
  // -------------------------------------------------------------
  async requestPasswordReset(identifier: string, sessionSecret?: string | null): Promise<{
    status: string;
    request_id: string;
    session_secret?: string;
    request_status: string;
    verification_method?: "EMAIL_OTP" | "ADMIN_APPROVAL";
    email_hint?: string;
    message: string;
    student_name?: string;
    roll_number?: string;
    is_staff?: boolean;
    user_role?: string;
    can_escalate?: boolean;
  }> {
    const res = await fetch(`${API_BASE}/api/auth/forgot-password/request`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(
        sessionSecret ? { identifier, session_secret: sessionSecret } : { identifier }
      ),
    });
    return safeJson(res, "Failed to submit reset request");
  },

  async verifyPasswordResetOtp(data: {
    request_id: string;
    session_secret: string;
    otp_code: string;
  }): Promise<{ status: string; reset_token: string; message: string }> {
    const res = await fetch(`${API_BASE}/api/auth/forgot-password/verify-otp`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    return safeJson(res, "Failed to verify code", { clearAuthOn401: false });
  },

  async escalatePasswordResetToAdmin(data: {
    request_id: string;
    session_secret: string;
  }): Promise<{ status: string; request_status: string; message: string }> {
    const res = await fetch(`${API_BASE}/api/auth/forgot-password/escalate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    return safeJson(res, "Failed to escalate request to administrator");
  },

  async getPasswordResetStatus(requestId: string, sessionSecret?: string | null): Promise<{
    request_id: string;
    status: "PENDING" | "PENDING_OTP" | "APPROVED" | "REJECTED" | "COMPLETED" | "EXPIRED";
    verification_method?: string;
    email_hint?: string;
    can_escalate?: boolean;
    student_name?: string;
    roll_number?: string;
    is_staff?: boolean;
    user_role?: string;
    requested_at?: string;
    approved_at?: string;
    reset_token?: string;
  }> {
    const query = sessionSecret ? `?session_secret=${encodeURIComponent(sessionSecret)}` : "";
    const res = await fetch(`${API_BASE}/api/auth/forgot-password/status/${requestId}${query}`, {
      cache: "no-store",
    });
    return safeJson(res, "Failed to check reset status");
  },

  async completePasswordReset(data: {
    request_id: string;
    reset_token: string;
    new_password: string;
  }): Promise<{ status: string; message: string }> {
    const res = await fetch(`${API_BASE}/api/auth/forgot-password/reset`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    return safeJson(res, "Failed to complete password reset", { clearAuthOn401: false });
  },

  async changePassword(data: { current_password: string; new_password: string }): Promise<{ status: string; message: string }> {
    const res = await fetch(`${API_BASE}/api/auth/change-password`, {
      method: "POST",
      headers: { ...getAuthHeaders(), "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    return safeJson(res, "Failed to change password", { clearAuthOn401: false });
  },

  async getGoogleClientConfig(): Promise<{
    enabled: boolean;
    client_id?: string | null;
  }> {
    const res = await fetch(`${API_BASE}/api/oauth/google/config`, {
      cache: "no-store",
    });
    return safeJson(res, "Failed to load Google Sign-In configuration");
  },

  async verifyGoogleIdToken(credential: string): Promise<{
    status: string;
    access_token: string;
    role: string;
    full_name: string;
    branch_id: string;
    institute_id: string;
    google_email: string;
    google_picture?: string;
  }> {
    const res = await fetch(`${API_BASE}/api/oauth/google/verify-id-token`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ credential }),
    });
    return safeJson(res, "Failed to verify Google Sign-In", { clearAuthOn401: false });
  },

  async getGoogleAuthUrl(
    mode: "login" | "link" | "byos" = "login",
    role?: string,
    returnTo?: string
  ): Promise<{ status: string; authorization_url: string }> {
    const token = getAuthToken();
    const query = new URLSearchParams({ mode });
    if (role) {
      query.set("role", role);
    }
    if (typeof window !== "undefined" && window.location?.origin) {
      query.set("origin", window.location.origin);
    }
    if (returnTo) {
      query.set("return_to", returnTo);
    }
    const headers: Record<string, string> = {};
    if ((mode === "byos" || mode === "link") && token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
    const res = await fetch(`${API_BASE}/api/oauth/google/authorize?${query.toString()}`, {
      headers,
      cache: "no-store",
    });
    return safeJson(res, "Failed to initialize Google authentication");
  },

  async getGoogleConnectionStatus(): Promise<{
    is_connected: boolean;
    google_email?: string;
    google_picture?: string;
    last_sync_at?: string;
    error_state?: string;
  }> {
    const res = await fetch(`${API_BASE}/api/oauth/google/status`, {
      headers: getAuthHeaders(),
      cache: "no-store",
    });
    return safeJson(res, "Failed to check Google connection status");
  },

  async disconnectGoogleConnection(unlinkIdentity: boolean = false): Promise<{ status: string; message: string }> {
    const query = unlinkIdentity ? "?unlink_identity=true" : "";
    const res = await fetch(`${API_BASE}/api/oauth/google/disconnect${query}`, {
      method: "POST",
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to disconnect Google account");
  },

  async getGoogleDriveQuota(): Promise<{
    is_connected: boolean;
    google_email?: string;
    limit_bytes?: number;
    usage_bytes?: number;
    usage_in_drive_bytes?: number;
    papergrade_bytes?: number;
    other_bytes?: number;
    papergrade_files_count?: number;
    limit_gb?: number | null;
    usage_gb?: number;
    usage_in_drive_gb?: number;
    other_gb?: number;
    papergrade_mb?: number;
    usage_percent?: number;
    other_percent?: number;
    papergrade_percent?: number;
    is_near_full?: boolean;
    is_critical?: boolean;
    error?: string;
  }> {
    const res = await fetch(`${API_BASE}/api/oauth/google/storage-quota`, {
      headers: getAuthHeaders(),
      cache: "no-store",
    });
    return safeJson(res, "Failed to check Google Drive storage quota");
  },

  async syncSubmissionToDrive(submissionId: string): Promise<{
    status: "synced" | "already_synced";
    message: string;
    web_view_link?: string;
    archive_status: string;
    exported_at?: string;
  }> {
    const res = await fetch(`${API_BASE}/api/oauth/google/sync-submission/${submissionId}`, {
      method: "POST",
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to sync submission to Google Drive");
  },

  async listPasswordResets(statusFilter?: string, targetType?: "staff" | "student"): Promise<any[]> {
    const params = new URLSearchParams();
    if (statusFilter) params.append("status_filter", statusFilter);
    if (targetType) params.append("target_type", targetType);
    const query = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${API_BASE}/api/auth/password-resets${query}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson<any[]>(res, "Failed to list password resets");
  },

  async approvePasswordReset(requestId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/auth/password-resets/${requestId}/approve`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    return safeJson(res, "Failed to approve password reset");
  },

  async rejectPasswordReset(requestId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/auth/password-resets/${requestId}/reject`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    return safeJson(res, "Failed to reject password reset");
  },

  // -------------------------------------------------------------
  // Tenancy & Onboarding (Institutes, Branches, Staff, Batches)
  // -------------------------------------------------------------
  async listInstitutes(forceRefresh: boolean = false): Promise<any[]> {
    if (forceRefresh) clearApiCache("tenancy:institutes");
    return fetchWithCache("tenancy:institutes", async () => {
      const res = await fetch(`${API_BASE}/api/tenancy/institutes`, {
        headers: { ...getAuthHeaders() },
        cache: "no-store",
      });
      return safeJson(res, "Failed to list institutes");
    }, 60000); // 60s cache
  },

  async createInstitute(data: { name: string; code: string; subjects?: string[] }): Promise<any> {
    const res = await fetch(`${API_BASE}/api/tenancy/institutes`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    const resData = await safeJson(res, "Failed to create institute");
    clearApiCache("tenancy:institutes");
    clearApiCache("tenancy:subjects");

    return resData;
  },

  async listSubjects(branchId?: string, instituteId?: string, forceRefresh: boolean = false): Promise<string[]> {
    const params = new URLSearchParams();
    if (branchId) params.append("branch_id", branchId);
    if (instituteId) params.append("institute_id", instituteId);
    const query = params.toString() ? `?${params.toString()}` : "";
    const key = `tenancy:subjects:${branchId || ""}:${instituteId || ""}`;
    if (forceRefresh) clearApiCache(key);
    return fetchWithCache(key, async () => {
      const res = await fetch(`${API_BASE}/api/tenancy/subjects${query}`, {
        headers: { ...getAuthHeaders() },
        cache: "no-store",
      });
      if (!res.ok) return ["Physics", "Chemistry", "Maths", "Biology"];
      const data = await safeJson<string[]>(res, "Failed to list subjects").catch(() => ["Physics", "Chemistry", "Maths", "Biology"]);
      return Array.isArray(data) ? data : ["Physics", "Chemistry", "Maths", "Biology"];
    }, 30000);
  },

  async addInstituteSubjects(instituteId: string, subjects: string[]): Promise<any> {
    const res = await fetch(`${API_BASE}/api/tenancy/institutes/${instituteId}/subjects`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify({ subjects }),
    });
    const resData = await safeJson(res, "Failed to add subjects");
    clearApiCache("tenancy:institutes");
    clearApiCache("tenancy:subjects");

    return resData;
  },

  async deleteInstitute(instituteId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/tenancy/institutes/${instituteId}`, {
      method: "DELETE",
      headers: { ...getAuthHeaders() },
    });
    const resData = await safeJson(res, "Failed to delete institute");
    clearApiCache("tenancy:institutes");
    clearApiCache("tenancy:branches");
    clearApiCache("tenancy:batches");
    clearApiCache("tenancy:subjects");
    clearApiCache("exams:list");

    return resData;
  },

  async listBranches(instituteId?: string, forceRefresh: boolean = false): Promise<any[]> {
    const key = `tenancy:branches:${instituteId || "all"}`;
    if (forceRefresh) clearApiCache(key);
    return fetchWithCache(key, async () => {
      const url = instituteId
        ? `${API_BASE}/api/tenancy/branches?institute_id=${instituteId}`
        : `${API_BASE}/api/tenancy/branches`;
      const res = await fetch(url, { headers: { ...getAuthHeaders() }, cache: "no-store" });
      return safeJson(res, "Failed to list branches");
    }, 60000); // 60s cache
  },

  async createBranch(data: { institute_id: string; name: string; code: string; city: string }): Promise<any> {
    const res = await fetch(`${API_BASE}/api/tenancy/branches`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    const resData = await safeJson(res, "Failed to create branch");
    clearApiCache("tenancy:branches");

    return resData;
  },

  async updateBranch(branchId: string, data: { name?: string; code?: string; city?: string }): Promise<any> {
    const res = await fetch(`${API_BASE}/api/tenancy/branches/${branchId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    const resData = await safeJson(res, "Failed to update branch");
    clearApiCache("tenancy:branches");

    return resData;
  },

  async deleteBranch(branchId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/tenancy/branches/${branchId}`, {
      method: "DELETE",
      headers: { ...getAuthHeaders() },
    });
    const resData = await safeJson(res, "Failed to delete branch");
    clearApiCache("tenancy:branches");
    clearApiCache("tenancy:batches");
    clearApiCache("tenancy:subjects");
    clearApiCache("exams:list");

    return resData;
  },

  async listUsers(role?: string, branchId?: string): Promise<any[]> {
    let url = `${API_BASE}/api/auth/users`;
    const params = new URLSearchParams();
    if (role) params.append("role", role);
    if (branchId) params.append("branch_id", branchId);
    if (params.toString()) url += `?${params.toString()}`;

    const res = await fetch(url, { headers: { ...getAuthHeaders() }, cache: "no-store" });
    return safeJson<any[]>(res, "Failed to list users");
  },

  async createUser(data: {
    email: string;
    password: string;
    full_name: string;
    role: "ROOT_ADMIN" | "INSTITUTE_DIRECTOR" | "BRANCH_MANAGER";
    institute_id?: string;
    branch_id?: string;
  }): Promise<any> {
    const res = await fetch(`${API_BASE}/api/auth/create-user`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    return safeJson(res, "Failed to create user");
  },

  async updateUser(userId: string, data: {
    email?: string;
    password?: string;
    full_name?: string;
    branch_id?: string;
    institute_id?: string;
    is_active?: number;
  }): Promise<any> {
    const res = await fetch(`${API_BASE}/api/auth/users/${userId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    return safeJson(res, "Failed to update user");
  },

  async deleteUser(userId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/auth/users/${userId}`, {
      method: "DELETE",
      headers: { ...getAuthHeaders() },
    });
    return safeJson(res, "Failed to delete user");
  },

  async listBatches(branchId?: string, forceRefresh = false): Promise<any[]> {
    const key = `tenancy:batches:${branchId || "all"}`;
    if (forceRefresh) clearApiCache("tenancy:batches");
    return fetchWithCache(key, async () => {
      const url = branchId
        ? `${API_BASE}/api/tenancy/batches?branch_id=${branchId}`
        : `${API_BASE}/api/tenancy/batches`;
      const res = await fetch(url, { headers: { ...getAuthHeaders() }, cache: "no-store" });
      return safeJson(res, "Failed to list batches");
    }, 30000); // 30s cache with auto-invalidation on create/delete/update
  },

  async createBatch(data: { branch_id: string; name: string; academic_year: string }): Promise<any> {
    const res = await fetch(`${API_BASE}/api/tenancy/batches`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    const resData = await safeJson(res, "Failed to create batch");
    clearApiCache("tenancy:batches");

    return resData;
  },

  async addStudent(batchId: string, data: { roll_number?: string; full_name: string; email?: string; phone?: string; parent_phone?: string }): Promise<any> {
    const res = await fetch(`${API_BASE}/api/tenancy/batches/${batchId}/students`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    const resData = await safeJson(res, "Failed to add student");
    clearApiCache("tenancy:batches");

    return resData;
  },

  async importRoster(batchId: string, file: File): Promise<any> {
    const formData = new FormData();
    formData.append("file", file);
    const res = await fetch(`${API_BASE}/api/tenancy/batches/${batchId}/import-students`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
      body: formData,
    });
    const resData = await safeJson(res, "Failed to import roster");
    clearApiCache("tenancy:batches");

    return resData;
  },

  async importParentPhones(batchId: string, file: File): Promise<any> {
    const formData = new FormData();
    formData.append("file", file);
    const res = await fetch(`${API_BASE}/api/tenancy/batches/${batchId}/import-parent-phones`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
      body: formData,
    });
    const resData = await safeJson(res, "Failed to update parent mobile numbers");
    clearApiCache("tenancy:batches");
    return resData;
  },

  async updateBatch(batchId: string, data: { name?: string; academic_year?: string }): Promise<any> {
    const res = await fetch(`${API_BASE}/api/tenancy/batches/${batchId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    const out = await safeJson(res, "Failed to update batch");
    clearApiCache("batches:");
    return out;
  },

  async deleteBatch(batchId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/tenancy/batches/${batchId}`, {
      method: "DELETE",
      headers: { ...getAuthHeaders() },
    });
    const resData = await safeJson(res, "Failed to delete batch");
    clearApiCache("tenancy:batches");

    return resData;
  },

  async updateStudent(studentId: string, data: { full_name?: string; email?: string; phone?: string; parent_phone?: string }): Promise<any> {
    const res = await fetch(`${API_BASE}/api/tenancy/students/${studentId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    const resData = await safeJson(res, "Failed to update student");
    clearApiCache("tenancy:batches");
    return resData;
  },

  async deleteStudent(batchId: string, studentId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/tenancy/batches/${batchId}/students/${studentId}`, {
      method: "DELETE",
      headers: { ...getAuthHeaders() },
    });
    const resData = await safeJson(res, "Failed to delete student");
    clearApiCache("tenancy:batches");

    return resData;
  },

  async listStudentsInBatch(batchId: string): Promise<any[]> {
    const res = await fetch(`${API_BASE}/api/tenancy/batches/${batchId}/students`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson<any[]>(res, "Failed to list batch students");
  },

  async getStudentPerformance(studentId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/tenancy/students/${studentId}/performance`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to load student performance report");
  },

  // -------------------------------------------------------------
  // Submission Windows (30-min window, 2-min grace)
  // -------------------------------------------------------------
  async openWindow(examId: string, durationMinutes = 30, graceMinutes = 2): Promise<any> {
    const res = await fetch(`${API_BASE}/api/windows/${examId}/open`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify({ duration_minutes: Number(durationMinutes), grace_minutes: Number(graceMinutes) }),
    });
    return safeJson(res, "Failed to open window");
  },

  async getWindowStatus(examId: string): Promise<WindowStatus> {
    const res = await fetch(`${API_BASE}/api/windows/${examId}/status`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to fetch window status");
  },

  async reopenWindow(examId: string, data: { duration_minutes?: number; reason?: string; reopen_reason?: string; reopen_scope?: string }): Promise<any> {
    const reasonText = (data.reopen_reason || data.reason || "").trim() || "Reopened by administrator";
    const payload = {
      duration_minutes: data.duration_minutes ? Number(data.duration_minutes) : 30,
      reopen_reason: reasonText,
      reason: reasonText,
      reopen_scope: data.reopen_scope || "UNSUBMITTED_ONLY",
    };
    const res = await fetch(`${API_BASE}/api/windows/${examId}/reopen`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(payload),
    });
    return safeJson(res, "Failed to reopen window");
  },

  async extendWindow(examId: string, additionalMinutes: number = 15, reason?: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/windows/${examId}/extend`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify({ additional_minutes: Number(additionalMinutes), reason: reason || "Extended by teacher" }),
    });
    return safeJson(res, "Failed to extend window");
  },

  async closeWindow(examId: string, reason?: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/windows/${examId}/close`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify({ reason: reason || "Manually closed by administrator" }),
    });
    return safeJson(res, "Failed to close window");
  },

  // -------------------------------------------------------------
  // Student Portal State (Consolidated High-Performance Endpoint)
  // -------------------------------------------------------------
  async getStudentPortalState(): Promise<{
    user: any;
    active_exam: any;
    window_status: any;
    active_windows?: Array<{ exam: any; window_status: any }>;
    exams: any[];
    submissions: any[];
  }> {
    const headers = new Headers(getAuthHeaders());
    if (_cachedPortalEtag) {
      headers.set("If-None-Match", _cachedPortalEtag);
    }

    const res = await fetchApiReadWithFallback("/api/student/portal-state", {
      headers,
      cache: "no-store",
    });

    if (res.status === 304) {
      if (_cachedPortalState) {
        return _cachedPortalState;
      }
      _cachedPortalEtag = null;
      return this.getStudentPortalState();
    }

    const data = await safeJson<any>(res, "Failed to fetch student portal state");
    const etag = res.headers.get("ETag");
    if (etag) {
      _cachedPortalEtag = etag;
    }
    _cachedPortalState = data;
    return data;
  },

  async getStudentPastSubmissions(params?: {
    page?: number;
    limit?: number;
    search?: string;
    subject?: string;
    status?: string;
  }): Promise<{
    items: any[];
    total: number;
    page: number;
    limit: number;
    has_more: boolean;
  }> {
    const sp = new URLSearchParams();
    if (params?.page) sp.set("page", String(params.page));
    if (params?.limit) sp.set("limit", String(params.limit));
    if (params?.search && params.search.trim()) sp.set("search", params.search.trim());
    if (params?.subject && params.subject !== "ALL") sp.set("subject", params.subject);
    if (params?.status && params.status !== "ALL") sp.set("status", params.status);

    const qs = sp.toString() ? `?${sp.toString()}` : "";
    const res = await fetch(`${API_BASE}/api/student/past-submissions${qs}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to fetch past exam submissions");
  },

  // -------------------------------------------------------------
  // Submissions & Uploads (Direct Cloud Storage & Multi-tenant)
  // -------------------------------------------------------------
  async requestPresignedUpload(
    examId: string,
    body: {
      roll_number: string;
      student_name?: string;
      student_id?: string;
      batch_id?: string;
    }
  ): Promise<{
    status: string;
    upload_session_id: string;
    destination_key: string;
    upload_url: string;
    method: string;
    fields?: Record<string, string>;
    headers?: Record<string, string>;
    is_direct_cloud: boolean;
  }> {
    const res = await fetchWithTimeout(
      `${API_BASE}/api/submissions/${examId}/request-upload`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...getAuthHeaders(),
        },
        body: JSON.stringify(body),
      },
      25000
    );
    return safeJson(res, "Failed to request upload authorization");
  },

  async confirmPresignedUpload(
    examId: string,
    body: {
      roll_number: string;
      student_name?: string;
      student_id?: string;
      batch_id?: string;
      storage_key: string;
      upload_session_id?: string;
      page_count?: number;
      file_size_bytes?: number;
      sha256_hash?: string;
      capture_source?: string;
      page_hashes?: string[];
    }
  ): Promise<{
    status: string;
    submission_id: string;
    student_name: string;
    roll_number: string;
    page_count: number;
    file_size_bytes: number;
    is_replacement: boolean;
    submitted_at: string;
    student_status: string;
  }> {
    const res = await fetchWithTimeout(
      `${API_BASE}/api/submissions/${examId}/confirm-upload`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...getAuthHeaders(),
        },
        body: JSON.stringify(body),
      },
      25000
    );
    return safeJson(res, "Failed to confirm upload");
  },

  async uploadSingleMultipart(examId: string, formData: FormData): Promise<any> {
    const res = await fetch(`${API_BASE}/api/submissions/${examId}/upload-single`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
      body: formData,
    });
    return safeJson(res, "Failed to upload answer sheet");
  },

  async getSubmissionsForExam(examId: string): Promise<any[]> {
    const res = await fetch(`${API_BASE}/api/submissions/exam/${examId}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to fetch exam submissions");
  },

  async getSubmission(id: string, forceRefresh: boolean = false): Promise<any> {
    const cacheKey = `submissions:detail:${id}`;
    if (forceRefresh) clearApiCache(cacheKey);
    return fetchWithCache(cacheKey, async () => {
      const res = await fetch(`${API_BASE}/api/submissions/${id}`, {
        headers: { ...getAuthHeaders() },
        cache: "no-store",
      });
      return safeJson(res, "Failed to fetch submission");
    }, 60000); // 60s client cache for instant repeat opens
  },

  getSubmissionPdfUrl(submissionId: string, download: boolean = false): string {
    const params = new URLSearchParams();
    if (download) params.set("download", "1");
    const token = getAuthToken();
    if (token) params.set("token", token);
    const qs = params.toString();
    return `${API_BASE}/api/submissions/${submissionId}/pdf${qs ? `?${qs}` : ""}`;
  },

  async listSubmissions(examId?: string, forceRefresh: boolean = false): Promise<any[]> {
    const cacheKey = `submissions:list:${examId || "all"}`;
    if (forceRefresh) clearApiCache(cacheKey);
    return fetchWithCache(cacheKey, async () => {
      const url = examId
        ? `${API_BASE}/api/submissions?exam_id=${examId}`
        : `${API_BASE}/api/submissions`;
      const res = await fetch(url, { headers: { ...getAuthHeaders() }, cache: "no-store" });
      return safeJson(res, "Failed to fetch submissions");
    }, 30000); // 30s cache for fast back-and-forth navigation
  },

  // -------------------------------------------------------------
  // Exams & Rubrics
  // -------------------------------------------------------------
  async listExams(branchId?: string): Promise<Exam[]> {
    const query = branchId ? `?branch_id=${encodeURIComponent(branchId)}` : "";
    const res = await fetch(`${API_BASE}/api/exams${query}`, { headers: { ...getAuthHeaders() }, cache: "no-store" });
    return safeJson<Exam[]>(res, "Failed to list exams");
  },

  async getExam(id: string, forceRefresh: boolean = false): Promise<Exam> {
    const cacheKey = `exams:detail:${id}`;
    if (forceRefresh) clearApiCache(cacheKey);
    return fetchWithCache(cacheKey, async () => {
      const res = await fetch(`${API_BASE}/api/exams/${id}`, { headers: { ...getAuthHeaders() }, cache: "no-store" });
      return safeJson<Exam>(res, "Failed to fetch exam");
    });
  },

  async getExamEvaluationStatus(id: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/exams/${id}/evaluation-status`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to fetch exam evaluation status");
  },

  async getExamRankings(id: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/exams/${id}/rankings`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to fetch exam standings");
  },

  async createExam(formData: FormData): Promise<Exam> {
    const res = await fetch(`${API_BASE}/api/exams`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
      body: formData,
    });
    return safeJson(res, "Failed to create exam");
  },

  async uploadQuestionPaper(examId: string, formData: FormData): Promise<any> {
    const res = await fetch(`${API_BASE}/api/exams/${examId}/question-paper`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
      body: formData,
    });
    const resData = await safeJson(res, "Failed to upload question paper");
    clearApiCache("exams:");

    return resData;
  },

  async uploadAnswerKey(examId: string, formData: FormData): Promise<any> {
    const res = await fetch(`${API_BASE}/api/exams/${examId}/answer-key`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
      body: formData,
    });
    const resData = await safeJson(res, "Failed to upload answer key");
    clearApiCache("exams:");
    clearApiCache("submissions:");

    return resData;
  },

  async getExamArtifactMeta(
    examId: string,
    artifactType: "question-paper" | "answer-key"
  ): Promise<{
    exam_id: string;
    artifact_type: string;
    has_document: boolean;
    is_purged?: boolean;
    page_count: number;
    title: string;
    subject?: string;
    notice?: string;
  }> {
    const token = getAuthToken();
    const res = await fetch(
      `${API_BASE}/api/exams/${examId}/${artifactType}/meta${token ? `?token=${encodeURIComponent(token)}` : ""}`,
      {
        headers: getAuthHeaders(),
      }
    );
    return safeJson(res, "Failed to fetch document metadata");
  },

  getExamArtifactPdfUrl(
    examId: string,
    artifactType: "question-paper" | "answer-key",
    download = false
  ): string {
    const params = new URLSearchParams();
    if (download) params.set("download", "1");
    const token = getAuthToken();
    if (token) params.set("token", token);
    const qs = params.toString();
    return `${API_BASE}/api/exams/${examId}/${artifactType}${qs ? `?${qs}` : ""}`;
  },

  getQuestionPaperPdfUrl(examId: string): string {
    return this.getExamArtifactPdfUrl(examId, "question-paper");
  },

  getAnswerKeyPdfUrl(examId: string): string {
    return this.getExamArtifactPdfUrl(examId, "answer-key");
  },

  async generateRubric(examId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/exams/${examId}/generate-rubric?async_mode=true`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    const resData = await safeJson(res, "Failed to generate rubric");

    if (resData?.status === "generating" || resData?.status === "running") {
      const maxWaitMs = 5 * 60 * 1000;
      const pollIntervalMs = 2500;
      const startedAt = Date.now();
      let consecutiveTransientErrors = 0;

      while (Date.now() - startedAt < maxWaitMs) {
        await new Promise((resolve) => setTimeout(resolve, pollIntervalMs));
        try {
          const statusRes = await fetch(`${API_BASE}/api/exams/${examId}/generate-rubric/status`, {
            headers: { ...getAuthHeaders() },
            cache: "no-store",
          });
          const statusData = await safeJson(statusRes, "Failed to check rubric generation status");
          consecutiveTransientErrors = 0;

          if (statusData?.status === "completed" || statusData?.status === "draft_rubric_generated") {
            clearApiCache("exams:");
            return statusData;
          }
          if (statusData?.status === "failed") {
            throw new Error(statusData?.detail || "Failed to generate rubric");
          }
          if (statusData?.status === "idle") {
            throw new Error("Rubric generation stopped unexpectedly. Please retry.");
          }
        } catch (err: any) {
          // Retry transient poll network hiccups up to 3 times before surfacing an error
          const msg = String(err?.message || "");
          const isExplicitFailure =
            msg && !msg.toLowerCase().includes("failed to fetch") && !msg.toLowerCase().includes("network");
          if (isExplicitFailure) {
            throw err;
          }
          consecutiveTransientErrors += 1;
          if (consecutiveTransientErrors >= 3) {
            throw err;
          }
        }
      }
      throw new Error("Rubric generation timed out after 5 minutes. Please refresh to check status.");
    }

    clearApiCache("exams:");
    return resData;
  },

  async approveRubric(examId: string, rubricData: ExamRubric): Promise<any> {
    const res = await fetch(`${API_BASE}/api/exams/${examId}/rubric/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify({ rubric_data: rubricData }),
    });
    const resData = await safeJson(res, "Failed to approve rubric");
    clearApiCache("exams:");

    return resData;
  },

  async unlockRubric(examId: string): Promise<Exam> {
    const res = await fetch(`${API_BASE}/api/exams/${examId}/rubric/unlock`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    const resData = await safeJson(res, "Failed to unlock rubric");
    clearApiCache("exams:");
    return resData;
  },

  async loadSampleExam(): Promise<{ exam_id: string; batch_id: string; message: string }> {
    const res = await fetch(`${API_BASE}/api/exams/load-sample`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    return safeJson(res, "Failed to load sample exam");
  },

  async startEvaluation(examId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/exams/${examId}/start-evaluation`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    const data = await safeJson(res, "Failed to start evaluation");
    clearApiCache(`exams:detail:${examId}`);
    clearApiCache(`submissions:list:${examId}`);
    clearApiCache(`submissions:list:all`);
    clearApiCache(`exams:list:`);
    return data;
  },

  async reevaluateSubmissions(
    examId: string,
    payload: {
      scope: "selected" | "all" | "stale_rubric";
      submission_ids?: string[];
      evaluation_mode: "REALTIME" | "VERTEX_BATCH";
      realtime_engine?: "GEMINI_POOL" | "AI_GATEWAY_QWEN";
      vertex_batch_model?: "gemini-3.8-flash" | "gemini-3-flash-preview";
      preserve_manual_overrides?: boolean;
    }
  ): Promise<any> {
    const res = await fetch(`${API_BASE}/api/exams/${examId}/reevaluate`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(payload),
    });
    const data = await safeJson(res, "Failed to start re-evaluation");
    clearApiCache(`exams:detail:${examId}`);
    clearApiCache(`submissions:list:${examId}`);
    clearApiCache(`submissions:list:all`);
    clearApiCache(`exams:list:`);
    return data;
  },

  async getAdminSeedCandidates(examId: string): Promise<{
    exam_id: string;
    candidates: Array<{
      student_id: string;
      roll_number: string;
      full_name: string;
      batch_id: string;
      batch_name: string;
      has_submission: boolean;
      existing_submission_id?: string | null;
      existing_status?: string | null;
    }>;
  }> {
    const res = await fetch(`${API_BASE}/api/submissions/${examId}/admin-seed/candidates`, {
      headers: { ...getAuthHeaders() },
    });
    return safeJson(res, "Failed to load student candidates");
  },

  async requestAdminSeedUpload(
    examId: string,
    payload: {
      student_id: string;
      roll_number: string;
      batch_id?: string;
      replace_existing?: boolean;
    }
  ): Promise<any> {
    const res = await fetch(`${API_BASE}/api/submissions/${examId}/admin-seed/request-upload`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(payload),
    });
    return safeJson(res, "Failed to authorize R2 upload");
  },

  async confirmAdminSeedUpload(
    examId: string,
    payload: {
      student_id: string;
      roll_number: string;
      student_name: string;
      batch_id?: string;
      storage_key: string;
      upload_session_id?: string;
      file_size_bytes?: number;
      page_count?: number;
      sha256_hash?: string;
      page_hashes?: string[];
      replace_existing?: boolean;
    }
  ): Promise<any> {
    const res = await fetch(`${API_BASE}/api/submissions/${examId}/admin-seed/confirm-upload`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(payload),
    });
    const data = await safeJson(res, "Failed to confirm seeded submission");
    clearApiCache(`exams:detail:${examId}`);
    clearApiCache(`submissions:list:${examId}`);
    clearApiCache(`submissions:list:all`);
    clearApiCache(`exams:list:`);
    return data;
  },

  async updateEvaluationMode(
    examId: string,
    evaluationMode: "REALTIME" | "VERTEX_BATCH"
  ): Promise<{ exam_id: string; evaluation_mode: "REALTIME" | "VERTEX_BATCH" }> {
    const res = await fetch(`${API_BASE}/api/exams/${examId}/evaluation-mode`, {
      method: "PATCH",
      headers: { ...getAuthHeaders(), "Content-Type": "application/json" },
      body: JSON.stringify({ evaluation_mode: evaluationMode }),
    });
    const data = await safeJson(res, "Failed to update evaluation mode");
    clearApiCache(`exams:detail:${examId}`);
    clearApiCache(`exams:list:`);
    return data;
  },

  async updateRealtimeEngine(
    examId: string,
    realtimeEngine: "GEMINI_POOL" | "AI_GATEWAY_QWEN"
  ): Promise<{ exam_id: string; realtime_engine: "GEMINI_POOL" | "AI_GATEWAY_QWEN" }> {
    const res = await fetch(`${API_BASE}/api/exams/${examId}/realtime-engine`, {
      method: "PATCH",
      headers: { ...getAuthHeaders(), "Content-Type": "application/json" },
      body: JSON.stringify({ realtime_engine: realtimeEngine }),
    });
    const data = await safeJson(res, "Failed to update realtime engine");
    clearApiCache(`exams:detail:${examId}`);
    clearApiCache(`exams:list:`);
    return data;
  },

  async updateVertexBatchModel(
    examId: string,
    vertexBatchModel: "gemini-3.8-flash" | "gemini-3-flash-preview"
  ): Promise<{ exam_id: string; vertex_batch_model: "gemini-3.8-flash" | "gemini-3-flash-preview" }> {
    const res = await fetch(`${API_BASE}/api/exams/${examId}/vertex-batch-model`, {
      method: "PATCH",
      headers: { ...getAuthHeaders(), "Content-Type": "application/json" },
      body: JSON.stringify({ vertex_batch_model: vertexBatchModel }),
    });
    const data = await safeJson(res, "Failed to update Vertex Batch model");
    clearApiCache(`exams:detail:${examId}`);
    clearApiCache(`exams:list:`);
    return data;
  },

  async cancelVertexBatch(examId: string): Promise<{ exam_id: string; cancelling_runs: number }> {
    const res = await fetch(`${API_BASE}/api/exams/${examId}/vertex-batch/cancel`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    const data = await safeJson(res, "Failed to cancel Vertex Batch runs");
    clearApiCache(`exams:detail:${examId}`);
    clearApiCache(`submissions:list:${examId}`);
    return data;
  },

  async publishResults(examId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/exams/${examId}/publish-results`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    const data = await safeJson(res, "Failed to publish results");
    clearApiCache(`exams:detail:${examId}`);
    clearApiCache(`submissions:list:${examId}`);
    clearApiCache(`submissions:list:all`);
    clearApiCache(`exams:list:`);
    clearApiCache("submissions:student-portal-state");
    clearApiCache("submissions:student-past");
    return data;
  },

  // -------------------------------------------------------------
  // Manual Revaluation Desk (100% Human, ZERO AI)
  // -------------------------------------------------------------
  async requestRevaluation(submissionId: string, data: { question_ids: string[]; student_reason: string }): Promise<any> {
    const res = await fetch(`${API_BASE}/api/revaluation/${submissionId}/request`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    const result = await safeJson(res, "Failed to submit revaluation request");
    // Drop cached submission/portal payloads so the next open reflects the new appeal.
    clearApiCache("submissions");
    return result;
  },

  async getMyRevaluations(): Promise<any[]> {
    const res = await fetch(`${API_BASE}/api/revaluation/my-requests`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson<any[]>(res, "Failed to list my revaluation requests");
  },

  async listRevaluations(examId?: string, branchId?: string): Promise<any[]> {
    const params = new URLSearchParams();
    if (examId) params.append("exam_id", examId);
    if (branchId) params.append("branch_id", branchId);
    const query = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${API_BASE}/api/revaluation/requests${query}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to fetch revaluations");
  },

  async resolveRevaluation(requestId: string, data: {
    decision: "MARKS_REVISED" | "MARKS_UPHELD";
    reviewer_notes: string;
    question_id?: string;
    revised_answers?: Array<{
      question_id: string;
      subquestion_id?: string;
      revised_marks: number;
      comment: string;
      criterion_scores?: Array<{ criterion_id: string; awarded_marks: number; evidence?: string }>;
    }>;
  }): Promise<any> {
    const res = await fetch(`${API_BASE}/api/revaluation/${requestId}/resolve`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    const result = await safeJson(res, "Failed to resolve revaluation");
    clearApiCache("submissions:");
    clearApiCache("revaluation:");
    return result;
  },

  async upholdRemainingRevaluation(
    requestId: string,
    reviewerNotes?: string
  ): Promise<any> {
    const res = await fetch(`${API_BASE}/api/revaluation/${requestId}/uphold-remaining`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify({ reviewer_notes: reviewerNotes || undefined }),
    });
    const result = await safeJson(res, "Failed to uphold remaining questions");
    clearApiCache("submissions:");
    clearApiCache("revaluation:");
    return result;
  },

  // -------------------------------------------------------------
  // In-App Notifications
  // -------------------------------------------------------------
  async listNotifications(): Promise<any[]> {
    const res = await fetchApiReadWithFallback("/api/notifications", {
      headers: { ...getAuthHeaders() },
    });
    if (!res.ok) return [];
    return safeJson<any[]>(res, "Failed to list notifications").catch(() => []);
  },

  async markNotificationRead(notifId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/notifications/${notifId}/read`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    return safeJson(res, "Failed to mark notification read");
  },

  async markAllNotificationsRead(): Promise<any> {
    const res = await fetch(`${API_BASE}/api/notifications/read-all`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    return safeJson(res, "Failed to mark all notifications read");
  },

  // -------------------------------------------------------------
  // App-open banners
  // -------------------------------------------------------------
  async getBanners(): Promise<any[]> {
    const res = await fetchApiReadWithFallback("/api/banners", {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    if (!res.ok) return [];
    const data = await safeJson<{ banners?: any[] }>(res, "Failed to load banners").catch(
      () => null
    );
    return data?.banners || [];
  },

  async markBannerSeen(bannerId: string): Promise<void> {
    await fetch(
      `${API_BASE}/api/banners/${encodeURIComponent(bannerId)}/seen`,
      {
        method: "POST",
        headers: { ...getAuthHeaders() },
      }
    ).catch(() => {});
  },

  async markBannerClick(bannerId: string): Promise<void> {
    await fetch(
      `${API_BASE}/api/banners/${encodeURIComponent(bannerId)}/click`,
      {
        method: "POST",
        headers: { ...getAuthHeaders() },
      }
    ).catch(() => {});
  },

  async dismissBanner(bannerId: string): Promise<any> {
    const res = await fetch(
      `${API_BASE}/api/banners/${encodeURIComponent(bannerId)}/dismiss`,
      {
        method: "POST",
        headers: { ...getAuthHeaders() },
      }
    );
    return safeJson(res, "Failed to dismiss banner");
  },

  async updateMyParentPhone(parentPhone: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/student/me/parent-phone`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        ...getAuthHeaders(),
      },
      body: JSON.stringify({ parent_phone: parentPhone }),
    });
    return safeJson(res, "Failed to update parent number");
  },

  async getVapidPublicKey(): Promise<string | null> {
    if (process.env.NEXT_PUBLIC_VAPID_PUBLIC_KEY) {
      return process.env.NEXT_PUBLIC_VAPID_PUBLIC_KEY;
    }
    if (_cachedVapidPublicKey) {
      return _cachedVapidPublicKey;
    }
    try {
      const res = await fetch(`${API_BASE}/api/notifications/vapid-public-key`);
      if (!res.ok) return null;
      const data = await safeJson<{ public_key?: string }>(res, "Failed to fetch VAPID public key").catch(() => null);
      _cachedVapidPublicKey = data?.public_key || null;
      return _cachedVapidPublicKey;
    } catch {
      return null;
    }
  },

  async savePushSubscription(sub: any): Promise<any> {
    const res = await fetch(`${API_BASE}/api/notifications/push-subscription`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(sub),
    });
    return safeJson(res, "Failed to save push subscription");
  },

  async removePushSubscription(endpoint: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/notifications/push-unsubscribe`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify({ endpoint }),
    });
    return safeJson(res, "Failed to remove push subscription");
  },

  async testClosedAppPush(): Promise<any> {
    const res = await fetch(`${API_BASE}/api/notifications/test-closed-app-push`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    });
    return safeJson(res, "Failed to dispatch cloud push test");
  },

  // -------------------------------------------------------------
  // System Health & Legacy POC APIs
  // -------------------------------------------------------------
  async getStatus(): Promise<{
    gemini_configured: boolean;
    model: string;
    mode: string;
    total_exams: number;
    total_submissions: number;
    queued_jobs: number;
    total_api_calls_recorded: number;
  }> {
    const res = await fetch(`${API_BASE}/api/status`, { cache: "no-store" });
    return safeJson(res, "Failed to fetch system status");
  },

  async getBatch(id: string): Promise<Batch> {
    const res = await fetch(`${API_BASE}/api/batches/${id}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to fetch batch");
  },

  async manualEditAnswer(
    submissionId: string,
    answerId: string,
    data: {
      awarded_marks?: number;
      extracted_text?: string;
      grading_rationale?: string;
      question_id?: string;
      subquestion_id?: string;
      needs_review?: boolean;
      reason: string;
      criterion_scores?: Array<{
        criterion_id: string;
        awarded_marks: number;
        evidence?: string;
      }>;
    }
  ): Promise<any> {
    const res = await fetch(`${API_BASE}/api/grading/${submissionId}/answers/${answerId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    const resData = await safeJson(res, "Failed to save manual edit");
    clearApiCache(`submissions:detail:${submissionId}`);
    clearApiCache(`submissions:list:`);
    return resData;
  },

  async editAnswer(submissionId: string, answerId: string, data: any): Promise<any> {
    return this.manualEditAnswer(submissionId, answerId, data);
  },

  async reevaluateAnswer(
    submissionId: string,
    answerId: string,
    payload: { teacher_prompt?: string; region_id?: string }
  ): Promise<any> {
    const res = await fetch(`${API_BASE}/api/grading/${submissionId}/answers/${answerId}/reevaluate`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...getAuthHeaders(),
      },
      body: JSON.stringify(payload),
    });
    return await safeJson(res, "Failed to re-evaluate answer");
  },

  async clearSubmissionReview(submissionId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/grading/${submissionId}/clear-review`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    const resData = await safeJson(res, "Failed to clear review flag");
    clearApiCache(`submissions:detail:${submissionId}`);
    clearApiCache(`submissions:list:`);
    return resData;
  },

  async clearExamReviews(examId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/grading/exams/${examId}/clear-all-reviews`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    const resData = await safeJson(res, "Failed to bulk clear exam review flags");
    clearApiCache(`submissions:list:${examId}`);
    clearApiCache(`submissions:list:all`);
    return resData;
  },

  async editRegion(
    submissionId: string,
    regionId: string,
    data: {
      page_number: number;
      x: number;
      y: number;
      width: number;
      height: number;
      reason?: string;
    }
  ): Promise<any> {
    const res = await fetch(`${API_BASE}/api/grading/regions/${submissionId}/${regionId}/edit`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify({
        page_number: data.page_number,
        x: data.x,
        y: data.y,
        width: data.width,
        height: data.height,
        reason: data.reason || "Teacher adjusted bounding box",
        answer_id:
          (data as any).answer_id ||
          (() => {
            if (regionId.startsWith("draft-add-")) {
              const m = regionId.match(/^draft-add-(.+)-(\d+)$/);
              return m ? m[1] : regionId.replace("draft-add-", "");
            }
            if (regionId.startsWith("draft-new-")) return regionId.replace("draft-new-", "");
            if (regionId.startsWith("new-")) return regionId.replace("new-", "");
            return undefined;
          })(),
      }),
    });
    const resData = await safeJson(res, "Failed to update bounding box region");
    clearApiCache(`submissions:detail:${submissionId}`);
    clearApiCache(`submissions:list:`);
    return resData;
  },

  async deleteRegion(submissionId: string, regionId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/grading/regions/${submissionId}/${regionId}`, {
      method: "DELETE",
      headers: { ...getAuthHeaders() },
    });
    const resData = await safeJson(res, "Failed to delete bounding box region");
    clearApiCache(`submissions:detail:${submissionId}`);
    clearApiCache(`submissions:list:`);
    return resData;
  },

  async getUsageMetrics(examId?: string): Promise<UsageMetrics> {
    const url = examId
      ? `${API_BASE}/api/analytics/usage?exam_id=${examId}`
      : `${API_BASE}/api/analytics/usage`;
    const res = await fetch(url, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to fetch usage metrics");
  },

  async updateQuotaSettings(data: {
    rpm_limit?: number;
    tpm_limit?: number;
    rpd_limit?: number;
  }): Promise<any> {
    const res = await fetch(`${API_BASE}/api/analytics/quota`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    return safeJson(res, "Failed to update quota settings");
  },

  async testGcpPaidConnection(): Promise<{
    success: boolean;
    error_code?: string;
    http_status?: number;
    message: string;
    duration_ms: number;
    input_tokens?: number;
    output_tokens?: number;
    event_id: string;
  }> {
    const res = await fetch(`${API_BASE}/api/analytics/test-gcp-paid`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    return safeJson(res, "GCP connection test failed");
  },

  async recordBenchmark(data: {
    submission_id: string;
    exam_id: string;
    ground_truth_marks: number;
    transcription_accepted: boolean;
    mapping_correct: boolean;
    box_accepted: boolean;
    marks_matched: boolean;
    explanation_sufficient: boolean;
    manual_intervention_required: boolean;
    notes?: string;
  }): Promise<any> {
    const res = await fetch(`${API_BASE}/api/analytics/benchmark`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    return safeJson(res, "Failed to record benchmark");
  },

  async getBenchmarks(examId: string): Promise<BenchmarkSummary> {
    const res = await fetch(`${API_BASE}/api/analytics/benchmarks/${examId}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to fetch benchmarks");
  },

  // Export URLs
  getAnnotatedPdfUrl(submissionId: string, filename?: string) {
    const clean = submissionId.replace(/\.pdf$/i, "");
    const token = getAuthToken();
    const qs = token ? `?token=${encodeURIComponent(token)}` : "";
    if (filename) {
      const cleanName = filename.endsWith(".pdf") ? filename : `${filename}.pdf`;
      return `${API_BASE}/api/exports/pdf/${clean}/${encodeURIComponent(cleanName)}${qs}`;
    }
    return `${API_BASE}/api/exports/pdf/${clean}${qs}`;
  },

  getBatchZipUrl(batchId: string, filename?: string) {
    const clean = batchId.replace(/\.zip$/i, "");
    const token = getAuthToken();
    const qs = token ? `?token=${encodeURIComponent(token)}` : "";
    if (filename) {
      const cleanName = filename.endsWith(".zip") ? filename : `${filename}.zip`;
      return `${API_BASE}/api/exports/batch-zip/${clean}/${encodeURIComponent(cleanName)}${qs}`;
    }
    return `${API_BASE}/api/exports/batch-zip/${clean}${qs}`;
  },

  getMarksCsvUrl(examId: string, filename?: string) {
    const clean = examId.replace(/\.csv$/i, "");
    const token = getAuthToken();
    const qs = token ? `?token=${encodeURIComponent(token)}` : "";
    if (filename) {
      const cleanName = filename.endsWith(".csv") ? filename : `${filename}.csv`;
      return `${API_BASE}/api/exports/marks-csv/${clean}/${encodeURIComponent(cleanName)}${qs}`;
    }
    return `${API_BASE}/api/exports/marks-csv/${clean}${qs}`;
  },

  async purgeExpiredSubmissions(): Promise<{ scanned_count: number; purged_count: number; purged_submission_ids: string[] }> {
    const res = await fetch(`${API_BASE}/api/submissions/purge-expired`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    return safeJson(res, "Failed to purge expired submissions");
  },

  // -------------------------------------------------------------
  // Technical Issue Reports & Support
  // -------------------------------------------------------------
  async submitTechnicalReport(formData: FormData): Promise<{ success: boolean; report_id: string; message: string }> {
    const res = await fetch(`${API_BASE}/api/reports`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
      body: formData,
    });
    return safeJson(res, "Failed to submit technical report");
  },

  async getMyTechnicalReports(): Promise<{ reports: any[] }> {
    const res = await fetch(`${API_BASE}/api/reports/my`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to load reports");
  },

  async listReportChatSessions(q?: string): Promise<{ sessions: any[] }> {
    const params = new URLSearchParams();
    if (q && q.trim()) params.set("q", q.trim());
    const qs = params.toString();
    const res = await fetch(`${API_BASE}/api/reports/chat-options/sessions${qs ? `?${qs}` : ""}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to load conversations");
  },

  async listReportChatTurns(sessionRef: string): Promise<{ session: any; turns: any[] }> {
    const res = await fetch(
      `${API_BASE}/api/reports/chat-options/sessions/${encodeURIComponent(sessionRef)}/turns`,
      {
        headers: { ...getAuthHeaders() },
        cache: "no-store",
      }
    );
    return safeJson(res, "Failed to load conversation turns");
  },

  async listTechnicalReports(status?: string, role?: string, branchId?: string, origin?: string, category?: string): Promise<{
    stats: { total: number; open: number; in_progress: number; resolved: number };
    reports: any[];
  }> {
    const params = new URLSearchParams();
    if (status && status !== "ALL") params.append("status", status);
    if (role && role !== "ALL") params.append("role", role);
    if (branchId && branchId !== "ALL") params.append("branch_id", branchId);
    if (origin && origin !== "ALL") params.append("origin", origin);
    if (category && category !== "ALL") params.append("category", category);

    const query = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${API_BASE}/api/reports${query}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to list technical reports");
  },

  async updateTechnicalReport(
    reportId: string,
    data: { status: string; admin_notes?: string }
  ): Promise<{ success: boolean; report: any; message: string }> {
    const res = await fetch(`${API_BASE}/api/reports/${reportId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(data),
    });
    return safeJson(res, "Failed to update report status");
  },

  getReportImageUrl(reportId: string, filename: string): string {
    return `${API_BASE}/api/reports/${reportId}/images/${encodeURIComponent(filename)}`;
  },

  async deleteExam(examId: string, confirmTitle?: string): Promise<{ success: boolean; message: string; deleted_submissions_count?: number }> {
    clearApiCache();
    const query = confirmTitle ? `?confirm_delete_title=${encodeURIComponent(confirmTitle)}` : "";
    const res = await fetch(`${API_BASE}/api/exams/${examId}${query}`, {
      method: "DELETE",
      headers: { ...getAuthHeaders() },
    });
    return safeJson(res, "Failed to delete examination");
  },

  async archiveExam(examId: string): Promise<{ success: boolean; message: string; exam_id: string; lifecycle_status: string }> {
    clearApiCache();
    const res = await fetch(`${API_BASE}/api/exams/${examId}/archive`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    return safeJson(res, "Failed to archive examination");
  },

  async restoreExam(examId: string): Promise<{ success: boolean; message: string; exam_id: string; lifecycle_status: string }> {
    clearApiCache();
    const res = await fetch(`${API_BASE}/api/exams/${examId}/restore`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
    });
    return safeJson(res, "Failed to restore examination");
  },

  // -------------------------------------------------------------
  // Public Pilot Integration Contact
  // -------------------------------------------------------------
  async submitPilotInquiry(data: {
    institute_name: string;
    city?: string;
    contact_info: string;
    batch_size: string;
    notes?: string;
  }): Promise<{ status: string; message: string }> {
    const res = await fetch(`${API_BASE}/api/contact/pilot`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    return safeJson(res, "Failed to send pilot request");
  },

  // -------------------------------------------------------------
  // Email Audit Log
  // -------------------------------------------------------------
  async getEmailLogs(params: {
    direction?: string;
    email_type?: string;
    status?: string;
    search?: string;
    page?: number;
    page_size?: number;
  } = {}): Promise<import("./types").EmailLogResponse> {
    const qs = new URLSearchParams();
    if (params.direction && params.direction !== "ALL") qs.set("direction", params.direction);
    if (params.email_type && params.email_type !== "ALL") qs.set("email_type", params.email_type);
    if (params.status && params.status !== "ALL") qs.set("status", params.status);
    if (params.search) qs.set("search", params.search);
    if (params.page) qs.set("page", String(params.page));
    if (params.page_size) qs.set("page_size", String(params.page_size));
    const query = qs.toString();
    const url = `${API_BASE}/api/email-logs${query ? "?" + query : ""}`;
    const resp = await fetch(url, { headers: getAuthHeaders() });
    if (!resp.ok) throw new Error(`Failed to fetch email logs: ${resp.status}`);
    return resp.json();
  },

  async getStudentAnalytics(): Promise<any> {
    const res = await fetch(`${API_BASE}/api/analytics/student`, { headers: getAuthHeaders() });
    return safeJson(res, "Failed to load student analytics");
  },

  async getStudentAutopsy(bucket: string): Promise<any> {
    const res = await fetch(
      `${API_BASE}/api/analytics/student/autopsy?bucket=${encodeURIComponent(bucket)}`,
      { headers: getAuthHeaders() }
    );
    return safeJson(res, "Failed to load lost-marks details");
  },

  async getParentAnalytics(studentId: string): Promise<any> {
    const res = await fetch(
      `${API_BASE}/api/analytics/parent?student_id=${encodeURIComponent(studentId)}`,
      { headers: getAuthHeaders() }
    );
    return safeJson(res, "Failed to load parent analytics");
  },

  async getParentAutopsy(studentId: string, bucket: string): Promise<any> {
    const res = await fetch(
      `${API_BASE}/api/analytics/parent/autopsy?student_id=${encodeURIComponent(studentId)}&bucket=${encodeURIComponent(bucket)}`,
      { headers: getAuthHeaders() }
    );
    return safeJson(res, "Failed to load lost-marks details");
  },

  async getStaffStudentAnalytics(studentId: string): Promise<any> {
    const res = await fetch(
      `${API_BASE}/api/analytics/staff/student/${encodeURIComponent(studentId)}`,
      { headers: getAuthHeaders() }
    );
    return safeJson(res, "Failed to load student analytics");
  },

  async getStaffStudentAutopsy(studentId: string, bucket: string): Promise<any> {
    const res = await fetch(
      `${API_BASE}/api/analytics/staff/student/${encodeURIComponent(studentId)}/autopsy?bucket=${encodeURIComponent(bucket)}`,
      { headers: getAuthHeaders() }
    );
    return safeJson(res, "Failed to load lost-marks details");
  },

  async getAdminCommandCenter(params: {
    days: number;
    excludeTest: boolean;
    force?: boolean;
  }): Promise<any> {
    const qs = new URLSearchParams({
      days: String(params.days),
      exclude_test: String(params.excludeTest),
    });
    if (params.force) qs.set("force", "true");
    const res = await fetch(`${API_BASE}/api/analytics/admin/command-center?${qs}`, {
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to load admin command center");
  },

  async getBranchAnalytics(branchId?: string, batchId?: string): Promise<any> {
    const qs = new URLSearchParams();
    if (branchId) qs.set("branch_id", branchId);
    if (batchId) qs.set("batch_id", batchId);
    const res = await fetch(`${API_BASE}/api/analytics/branch${qs.toString() ? `?${qs}` : ""}`, {
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to load branch analytics");
  },

  async getExamItemAnalysis(examId: string): Promise<any> {
    const res = await fetch(`${API_BASE}/api/analytics/exam/${examId}/item-analysis`, {
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to load exam item analysis");
  },

  async getExecutiveAnalytics(): Promise<any> {
    const res = await fetch(`${API_BASE}/api/analytics/executive`, { headers: getAuthHeaders() });
    return safeJson(res, "Failed to load executive analytics");
  },

  async getAiOverview(params: {
    scope_type: string;
    scope_id: string;
    exam_id?: string;
    lang?: string;
  }): Promise<any> {
    const qs = new URLSearchParams({
      scope_type: params.scope_type,
      scope_id: params.scope_id,
      lang: params.lang || "en",
    });
    if (params.exam_id) qs.set("exam_id", params.exam_id);
    const res = await fetch(`${API_BASE}/api/analytics/ai-overview?${qs}`, {
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to load AI overview");
  },

  async getStudentTopics(params?: { exam_id?: string; subject?: string }): Promise<any> {
    const qs = new URLSearchParams();
    if (params?.exam_id) qs.set("exam_id", params.exam_id);
    if (params?.subject) qs.set("subject", params.subject);
    const res = await fetch(`${API_BASE}/api/analytics/student/topics${qs.toString() ? `?${qs}` : ""}`, {
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to load topics to revise");
  },

  async getParentTopics(params: { student_id: string; exam_id?: string; subject?: string }): Promise<any> {
    const qs = new URLSearchParams({ student_id: params.student_id });
    if (params.exam_id) qs.set("exam_id", params.exam_id);
    if (params.subject) qs.set("subject", params.subject);
    const res = await fetch(`${API_BASE}/api/analytics/parent/topics?${qs}`, {
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to load topics needing attention");
  },

  async getBranchTopics(params?: {
    branch_id?: string;
    batch_id?: string;
    subject?: string;
    exam_id?: string;
    mistake_type?: string;
  }): Promise<any> {
    const qs = new URLSearchParams();
    if (params?.branch_id) qs.set("branch_id", params.branch_id);
    if (params?.batch_id) qs.set("batch_id", params.batch_id);
    if (params?.subject) qs.set("subject", params.subject);
    if (params?.exam_id) qs.set("exam_id", params.exam_id);
    if (params?.mistake_type && params.mistake_type !== "all") qs.set("mistake_type", params.mistake_type);
    const res = await fetch(`${API_BASE}/api/analytics/branch/topics${qs.toString() ? `?${qs}` : ""}`, {
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to load cohort topic radar");
  },

  async getBranchTopicStudents(params: {
    chapter_name: string;
    subtopic?: string;
    subject?: string;
    branch_id?: string;
    batch_id?: string;
    exam_id?: string;
    mode?: "attention" | "mastered";
  }): Promise<any> {
    const qs = new URLSearchParams({ chapter_name: params.chapter_name });
    if (params.subtopic) qs.set("subtopic", params.subtopic);
    if (params.subject) qs.set("subject", params.subject);
    if (params.branch_id) qs.set("branch_id", params.branch_id);
    if (params.batch_id) qs.set("batch_id", params.batch_id);
    if (params.exam_id) qs.set("exam_id", params.exam_id);
    if (params.mode) qs.set("mode", params.mode);
    const res = await fetch(`${API_BASE}/api/analytics/branch/topics/students?${qs}`, {
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to load students for topic");
  },

  async getExecutiveTopics(params?: { institute_id?: string; subject?: string }): Promise<any> {
    const qs = new URLSearchParams();
    if (params?.institute_id) qs.set("institute_id", params.institute_id);
    if (params?.subject) qs.set("subject", params.subject);
    const res = await fetch(`${API_BASE}/api/analytics/executive/topics${qs.toString() ? `?${qs}` : ""}`, {
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to load executive topic matrix");
  },

  async getChatStatus(): Promise<{
    chat_enabled: boolean;
    role?: string;
    mode?: string;
    rss_mb?: number;
    grading_active?: boolean;
    locked_reason?: string;
    locked_exam_title?: string;
    unlocks_at?: string;
    lock_message?: string;
  }> {
    const res = await fetch(`${API_BASE}/api/chat/status`, { headers: getAuthHeaders() });
    return safeJson(res, "Failed to check chat status");
  },

  async getChatSuggestions(params?: {
    route?: string;
    exclude?: string[];
    seed?: number;
  }): Promise<{
    chips: Array<{
      id: string;
      label: string;
      prompt: string;
      bucket: string;
      mode: "send" | "prefill";
      priority?: number;
    }>;
    pool_size: number;
  }> {
    const qs = new URLSearchParams();
    if (params?.route) qs.set("route", params.route);
    if (params?.exclude?.length) qs.set("exclude", params.exclude.join(","));
    if (typeof params?.seed === "number") qs.set("seed", String(params.seed));
    const res = await fetch(`${API_BASE}/api/chat/suggestions?${qs.toString()}`, {
      headers: getAuthHeaders(),
    });
    return safeJson(res, "Failed to load chat suggestions");
  },

  async askChatAssistant(params: {
    query: string;
    session_id?: string;
    student_id?: string;
    branch_id?: string;
  }): Promise<{ session_id: string; reply: string; sources?: any[] }> {
    const res = await fetch(`${API_BASE}/api/chat/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(params),
    });
    return safeJson(res, "Failed to get assistant response");
  },

  async createBatchInvite(
    batchId: string,
    payload: {
      expires_in_minutes?: number;
      max_uses?: number | null;
      label?: string | null;
      replace_existing?: boolean;
    }
  ): Promise<import("@/lib/types").BatchInvite> {
    const res = await fetch(`${API_BASE}/api/tenancy/batches/${batchId}/invites`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(payload),
    });
    return safeJson(res, "Failed to generate onboarding QR link");
  },

  async getActiveBatchInvite(
    batchId: string
  ): Promise<import("@/lib/types").ActiveBatchInviteResponse> {
    const res = await fetch(`${API_BASE}/api/tenancy/batches/${batchId}/invites/active`, {
      headers: { ...getAuthHeaders() },
    });
    return safeJson(res, "Failed to load active onboarding QR link");
  },

  async extendBatchInvite(
    batchId: string,
    inviteId: string,
    payload: {
      extend_minutes?: number;
      max_uses?: number | null;
      clear_max_uses?: boolean;
    }
  ): Promise<import("@/lib/types").BatchInvite> {
    const res = await fetch(`${API_BASE}/api/tenancy/batches/${batchId}/invites/${inviteId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(payload),
    });
    return safeJson(res, "Failed to update onboarding QR link");
  },

  async revokeBatchInvite(
    batchId: string,
    inviteId: string
  ): Promise<import("@/lib/types").BatchInvite> {
    const res = await fetch(
      `${API_BASE}/api/tenancy/batches/${batchId}/invites/${inviteId}/revoke`,
      {
        method: "POST",
        headers: { ...getAuthHeaders() },
      }
    );
    return safeJson(res, "Failed to revoke onboarding QR link");
  },

  async getInvitePreview(
    token: string
  ): Promise<import("@/lib/types").PublicInvitePreview> {
    const res = await fetch(`${API_BASE}/api/auth/invite/${encodeURIComponent(token)}`);
    return safeJson(res, "Failed to verify invitation link");
  },

  async registerViaInvite(
    token: string,
    payload: import("@/lib/types").InviteRegisterPayload
  ): Promise<{ access_token: string; token_type: string; user: any }> {
    const res = await fetch(
      `${API_BASE}/api/auth/invite/${encodeURIComponent(token)}/register`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    );
    return safeJson(res, "Failed to complete student registration");
  },

  async getEffectiveInstituteSettings(
    instituteId?: string
  ): Promise<import("@/lib/types").EffectiveInstituteSettings> {
    const qs = instituteId ? `?institute_id=${encodeURIComponent(instituteId)}` : "";
    const res = await fetch(`${API_BASE}/api/institute-settings/effective${qs}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to load effective institute settings");
  },

  async getInstituteSettings(
    instituteId: string
  ): Promise<import("@/lib/types").InstituteSettingsResponse> {
    const res = await fetch(
      `${API_BASE}/api/institute-settings/${encodeURIComponent(instituteId)}`,
      {
        headers: { ...getAuthHeaders() },
        cache: "no-store",
      }
    );
    return safeJson(res, "Failed to load institute settings");
  },

  async updateInstituteSettings(
    instituteId: string,
    settingsPatch: Partial<import("@/lib/types").InstituteSettingsValues>
  ): Promise<import("@/lib/types").InstituteSettingsResponse> {
    const res = await fetch(
      `${API_BASE}/api/institute-settings/${encodeURIComponent(instituteId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json", ...getAuthHeaders() },
        body: JSON.stringify({ settings: settingsPatch }),
      }
    );
    return safeJson(res, "Failed to save institute settings");
  },

  async resetInstituteSettings(
    instituteId: string,
    keys?: string[]
  ): Promise<import("@/lib/types").InstituteSettingsResponse> {
    const res = await fetch(
      `${API_BASE}/api/institute-settings/${encodeURIComponent(instituteId)}/reset`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json", ...getAuthHeaders() },
        body: JSON.stringify({ keys: keys ?? null }),
      }
    );
    return safeJson(res, "Failed to reset institute settings");
  },

  async listKbDocuments(
    instituteId?: string,
    includeUnassignedLibrary = false
  ): Promise<import("@/lib/types").KbDocumentItem[]> {
    const params = new URLSearchParams();
    if (instituteId) params.set("institute_id", instituteId);
    if (includeUnassignedLibrary) params.set("include_unassigned_library", "true");
    const qs = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${API_BASE}/api/kb/documents${qs}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to load knowledge base documents");
  },

  async getKbStatus(
    instituteId?: string
  ): Promise<import("@/lib/types").KbStatusResponse> {
    const qs = instituteId ? `?institute_id=${encodeURIComponent(instituteId)}` : "";
    const res = await fetch(`${API_BASE}/api/kb/status${qs}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to load knowledge base status");
  },

  async uploadKbDocument(
    formData: FormData
  ): Promise<import("@/lib/types").KbDocumentItem> {
    const res = await fetch(`${API_BASE}/api/kb/documents`, {
      method: "POST",
      headers: { ...getAuthHeaders() },
      body: formData,
    });
    return safeJson(res, "Failed to upload knowledge base document");
  },

  async reembedKbDocument(
    docId: string
  ): Promise<import("@/lib/types").KbDocumentItem> {
    const res = await fetch(
      `${API_BASE}/api/kb/documents/${encodeURIComponent(docId)}/reembed`,
      {
        method: "POST",
        headers: { ...getAuthHeaders() },
      }
    );
    return safeJson(res, "Failed to re-embed knowledge base document");
  },

  async downloadKbDocumentBlob(docId: string, fallbackName: string): Promise<void> {
    const baseUrl = `${API_BASE}/api/kb/documents/${encodeURIComponent(docId)}/download`;
    const probeRes = await fetch(`${baseUrl}?format=json`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    if (!probeRes.ok) {
      let msg = "Failed to download document";
      try {
        const err = await probeRes.json();
        msg = err?.detail || msg;
      } catch {}
      throw new Error(msg);
    }
    const meta = await probeRes.json();
    if (meta?.direct && typeof meta?.url === "string" && meta.url.startsWith("http")) {
      const a = document.createElement("a");
      a.href = meta.url;
      a.rel = "noopener noreferrer";
      document.body.appendChild(a);
      a.click();
      a.remove();
      return;
    }

    const res = await fetch(baseUrl, {
      headers: { ...getAuthHeaders() },
    });
    if (!res.ok) {
      let msg = "Failed to download document";
      try {
        const err = await res.json();
        msg = err?.detail || msg;
      } catch {}
      throw new Error(msg);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = meta?.file_name || fallbackName || `${docId}.pdf`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },

  async grantKbDocument(docId: string, instituteId: string): Promise<any> {
    const res = await fetch(
      `${API_BASE}/api/kb/documents/${encodeURIComponent(docId)}/grants`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json", ...getAuthHeaders() },
        body: JSON.stringify({ institute_id: instituteId }),
      }
    );
    return safeJson(res, "Failed to assign library document");
  },

  async revokeKbDocumentGrant(docId: string, instituteId: string): Promise<any> {
    const res = await fetch(
      `${API_BASE}/api/kb/documents/${encodeURIComponent(docId)}/grants/${encodeURIComponent(instituteId)}`,
      {
        method: "DELETE",
        headers: { ...getAuthHeaders() },
      }
    );
    return safeJson(res, "Failed to unassign library document");
  },

  async deleteKbDocument(docId: string): Promise<any> {
    const res = await fetch(
      `${API_BASE}/api/kb/documents/${encodeURIComponent(docId)}`,
      {
        method: "DELETE",
        headers: { ...getAuthHeaders() },
      }
    );
    return safeJson(res, "Failed to delete knowledge base document");
  },

  async previewKbSearch(payload: {
    query: string;
    institute_id: string;
  }): Promise<{
    query: string;
    institute_id: string;
    hits: import("@/lib/types").KbSearchPreviewHit[];
  }> {
    const res = await fetch(`${API_BASE}/api/kb/search-preview`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(payload),
    });
    return safeJson(res, "Failed to preview KB retrieval");
  },

  async updateKbDocument(
    docId: string,
    patch: {
      title?: string;
      subject?: string;
      description?: string;
      is_student_visible?: boolean;
      allow_download?: boolean;
      enable_embeddings?: boolean;
      batch_id?: string;
    }
  ): Promise<import("@/lib/types").KbDocumentItem> {
    const res = await fetch(
      `${API_BASE}/api/kb/documents/${encodeURIComponent(docId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json", ...getAuthHeaders() },
        body: JSON.stringify(patch),
      }
    );
    return safeJson(res, "Failed to update knowledge base document");
  },

  async updateKbGrantVisibility(
    docId: string,
    instituteId: string,
    isStudentVisible: boolean
  ): Promise<{
    status: string;
    document_id: string;
    institute_id: string;
    is_student_visible: boolean;
  }> {
    const res = await fetch(
      `${API_BASE}/api/kb/documents/${encodeURIComponent(docId)}/grants/${encodeURIComponent(instituteId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json", ...getAuthHeaders() },
        body: JSON.stringify({ is_student_visible: isStudentVisible }),
      }
    );
    return safeJson(res, "Failed to update library resource visibility");
  },

  async listStudentResources(params?: {
    subject?: string;
    doc_type?: string;
    q?: string;
    institute_id?: string;
  }): Promise<import("@/lib/types").StudentResourceItem[]> {
    const qs = new URLSearchParams();
    if (params?.subject && params.subject !== "ALL") qs.set("subject", params.subject);
    if (params?.doc_type && params.doc_type !== "ALL") qs.set("doc_type", params.doc_type);
    if (params?.q?.trim()) qs.set("q", params.q.trim());
    if (params?.institute_id) qs.set("institute_id", params.institute_id);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    const res = await fetch(`${API_BASE}/api/resources${suffix}`, {
      headers: { ...getAuthHeaders() },
      cache: "no-store",
    });
    return safeJson(res, "Failed to load study resources");
  },

  async getResourceFileMeta(
    docId: string,
    download = false
  ): Promise<{
    url: string | null;
    direct: boolean;
    file_name: string;
    allow_download: boolean;
  }> {
    const qs = new URLSearchParams({ format: "json" });
    if (download) qs.set("download", "true");
    const res = await fetch(
      `${API_BASE}/api/resources/${encodeURIComponent(docId)}/file?${qs.toString()}`,
      {
        headers: { ...getAuthHeaders() },
        cache: "no-store",
      }
    );
    return safeJson(res, "Failed to resolve resource file URL");
  },

  async downloadResourceBlob(docId: string, fallbackName: string): Promise<void> {
    const meta = await api.getResourceFileMeta(docId, true);
    if (meta?.direct && typeof meta?.url === "string" && meta.url.startsWith("http")) {
      const a = document.createElement("a");
      a.href = meta.url;
      a.rel = "noopener noreferrer";
      document.body.appendChild(a);
      a.click();
      a.remove();
      return;
    }
    const res = await fetch(
      `${API_BASE}/api/resources/${encodeURIComponent(docId)}/file?download=true`,
      { headers: { ...getAuthHeaders() } }
    );
    if (!res.ok) {
      let msg = "Failed to download resource";
      try {
        const err = await res.json();
        msg = err?.detail || msg;
      } catch {}
      throw new Error(msg);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = meta?.file_name || fallbackName || `${docId}.pdf`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },

  async fetchResourcePagePdf(
    docId: string,
    pageNumber: number
  ): Promise<{ bytes: Uint8Array; totalPages: number | null }> {
    const res = await fetch(
      `${API_BASE}/api/resources/${encodeURIComponent(docId)}/page/${pageNumber}`,
      {
        headers: { ...getAuthHeaders() },
        cache: "force-cache",
      }
    );
    if (!res.ok) {
      let msg = `Failed to load page ${pageNumber}`;
      try {
        const err = await res.json();
        msg = err?.detail || msg;
      } catch {}
      throw new Error(msg);
    }
    const totalHeader = res.headers.get("X-Total-Pages");
    const parsedTotal = totalHeader ? Number.parseInt(totalHeader, 10) : NaN;
    const buf = await res.arrayBuffer();
    return {
      bytes: new Uint8Array(buf),
      totalPages: Number.isFinite(parsedTotal) ? parsedTotal : null,
    };
  },
};
