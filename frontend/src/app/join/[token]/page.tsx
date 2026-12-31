"use client";

import React, { useEffect, useState, useMemo } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Clock,
  AlertCircle,
  Copy,
  Check,
  Eye,
  EyeOff,
  GraduationCap,
  ArrowRight,
  Loader2,
  ShieldAlert,
  Users,
} from "lucide-react";
import {
  api,
  getAuthToken,
  getStoredUser,
  setAuthToken,
  setStoredUser,
} from "@/lib/api";
import { useTenant } from "@/lib/TenantContext";
import { useToast } from "@/lib/ToastContext";
import { FormInput, Skeleton } from "@/components/ui";
import type { PublicInvitePreview } from "@/lib/types";

function getOrCreateIdempotencyKey(storageKey: string, forceNew = false): string {
  const gen = () => {
    if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
      return crypto.randomUUID();
    }
    return `idemp_${Date.now()}_${Math.random().toString(36).slice(2, 12)}`;
  };
  if (typeof window === "undefined") return gen();
  try {
    if (!forceNew) {
      const existing = window.sessionStorage.getItem(storageKey);
      if (existing && existing.length >= 8) return existing;
    }
    const created = gen();
    window.sessionStorage.setItem(storageKey, created);
    return created;
  } catch {
    return gen();
  }
}

function formatExpiry(expiresAtIso: string | undefined, nowMs: number): { text: string; expired: boolean } {
  if (!expiresAtIso) return { text: "", expired: false };
  const targetMs = Date.parse(expiresAtIso);
  if (Number.isNaN(targetMs)) return { text: "Expired", expired: true };
  const diffSec = Math.floor((targetMs - nowMs) / 1000);
  if (diffSec <= 0) return { text: "Expired", expired: true };
  const hours = Math.floor(diffSec / 3600);
  const mins = Math.floor((diffSec % 3600) / 60);
  const secs = diffSec % 60;
  if (hours > 0) return { text: `${hours}h ${mins}m left`, expired: false };
  return { text: `${mins}m ${String(secs).padStart(2, "0")}s left`, expired: false };
}

export default function JoinBatchPage() {
  const params = useParams();
  const token = String(params?.token || "");
  const queryClient = useQueryClient();
  const { refreshTenancy } = useTenant();
  const { toast } = useToast();

  const [loading, setLoading] = useState(true);
  const [preview, setPreview] = useState<PublicInvitePreview | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());

  // Existing session awareness
  const [existingStudent, setExistingStudent] = useState<any | null>(null);
  const [existingStaff, setExistingStaff] = useState<any | null>(null);
  const [registerAnother, setRegisterAnother] = useState(false);

  // Registration form
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  // Completed registration payload
  const [registeredUser, setRegisteredUser] = useState<any | null>(null);
  const [copiedRoll, setCopiedRoll] = useState(false);

  const idempStorageKey = `pg_join_idemp_${token}`;

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      setLoadError(null);
      try {
        const data = await api.getInvitePreview(token);
        if (!active) return;
        setPreview(data);

        const liveToken = getAuthToken();
        const storedUser = getStoredUser();
        if (liveToken && storedUser) {
          if (
            storedUser.role === "STUDENT" &&
            data.batch_id &&
            storedUser.batch_id === data.batch_id
          ) {
            setExistingStudent(storedUser);
          } else if (
            storedUser.role &&
            storedUser.role !== "STUDENT" &&
            storedUser.role !== "PARENT"
          ) {
            setExistingStaff(storedUser);
          }
        }
      } catch (err: any) {
        if (!active) return;
        setLoadError(err?.message || "Could not verify this invitation link.");
      } finally {
        if (active) setLoading(false);
      }
    }
    if (token) load();
    return () => {
      active = false;
    };
  }, [token]);

  useEffect(() => {
    if (!preview?.valid || !preview.expires_at) return;
    const t = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(t);
  }, [preview?.valid, preview?.expires_at]);

  const expiry = useMemo(
    () => formatExpiry(preview?.expires_at, nowMs),
    [preview?.expires_at, nowMs]
  );

  const passwordMismatch =
    confirmPassword.length > 0 && password !== confirmPassword;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitError(null);

    const trimmedName = fullName.trim().replace(/\s+/g, " ");
    if (trimmedName.length < 2) {
      setSubmitError("Please enter your full name (at least 2 characters).");
      return;
    }
    if (password.length < 8) {
      setSubmitError("Password must be at least 8 characters long.");
      return;
    }
    if (password !== confirmPassword) {
      setSubmitError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      const idempotencyKey = getOrCreateIdempotencyKey(idempStorageKey, false);
      const res = await api.registerViaInvite(token, {
        full_name: trimmedName,
        password,
        confirm_password: confirmPassword,
        idempotency_key: idempotencyKey,
      });

      // Immediately persist the 14-day session so a refresh keeps the student signed in.
      setAuthToken(res.access_token);
      setStoredUser(res.user);
      queryClient.clear();
      refreshTenancy().catch(() => {});

      setRegisteredUser(res.user);
      toast.success(`Welcome ${res.user.full_name}! Roll Number: ${res.user.roll_number}`, {
        title: "Account Created",
      });
    } catch (err: any) {
      const msg = err?.message || "Could not complete registration. Please try again.";
      setSubmitError(msg);
      if (msg.toLowerCase().includes("expired") || msg.toLowerCase().includes("closed") || msg.toLowerCase().includes("maximum")) {
        setPreview((prev) =>
          prev
            ? {
                ...prev,
                valid: false,
                reason: msg.toLowerCase().includes("maximum")
                  ? "CAPACITY_REACHED"
                  : msg.toLowerCase().includes("closed")
                  ? "REVOKED"
                  : "EXPIRED",
              }
            : prev
        );
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleCopyRoll = async () => {
    const roll = registeredUser?.roll_number;
    if (!roll) return;
    try {
      await navigator.clipboard.writeText(roll);
      setCopiedRoll(true);
      setTimeout(() => setCopiedRoll(false), 2000);
      toast.success("Roll number copied!");
    } catch {
      toast.error("Could not copy automatically. Please screenshot or write it down.");
    }
  };

  // 1. Success Card (Account created + already logged in)
  if (registeredUser) {
    return (
      <div className="min-h-[75vh] flex items-center justify-center px-4 py-10">
        <div className="notion-card rounded-xl p-6 sm:p-8 max-w-md w-full space-y-6 text-center">
          <div className="mx-auto h-12 w-12 rounded-full bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 flex items-center justify-center text-emerald-600 dark:text-emerald-400">
            <CheckCircle2 className="h-6 w-6" />
          </div>

          <div className="space-y-1.5">
            <h1 className="notion-heading-2 text-xl sm:text-2xl text-ink">
              You&apos;re All Set, {registeredUser.full_name}
            </h1>
            <p className="text-xs text-ink-muted">
              {[registeredUser.institute_name, registeredUser.branch_name, registeredUser.batch_name]
                .filter(Boolean)
                .join(" · ")}
            </p>
          </div>

          <div className="rounded-lg border-2 border-primary/25 bg-primary/5 p-5 space-y-2.5">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
              Your Assigned Roll Number
            </p>
            <div className="text-2xl sm:text-3xl font-mono font-bold tracking-wide text-ink select-all">
              {registeredUser.roll_number}
            </div>
            <button
              type="button"
              onClick={handleCopyRoll}
              className="notion-btn-utility mx-auto text-xs py-1.5 px-3"
            >
              {copiedRoll ? (
                <Check className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
              ) : (
                <Copy className="h-3.5 w-3.5 shrink-0" />
              )}
              <span>{copiedRoll ? "Copied!" : "Copy Roll Number"}</span>
            </button>
            <p className="text-[11px] text-ink-muted leading-relaxed pt-1">
              Save or screenshot this Roll Number — you&apos;ll use it with your password to log in anytime.
            </p>
          </div>

          <button
            type="button"
            onClick={() => window.location.assign("/student/portal")}
            className="notion-btn-primary w-full justify-center py-2.5 text-sm"
          >
            <span>Continue to Exam Portal</span>
            <ArrowRight className="h-4 w-4 shrink-0" />
          </button>
        </div>
      </div>
    );
  }

  // 2. Loading skeleton
  if (loading) {
    return (
      <div className="min-h-[75vh] flex items-center justify-center px-4 py-10">
        <div className="notion-card rounded-xl p-6 sm:p-8 max-w-md w-full space-y-4">
          <Skeleton className="h-6 w-36 rounded-full" />
          <Skeleton className="h-7 w-56 rounded-md" />
          <Skeleton className="h-4 w-full rounded" />
          <div className="space-y-3 pt-2">
            <Skeleton className="h-10 w-full rounded-md" />
            <Skeleton className="h-10 w-full rounded-md" />
            <Skeleton className="h-10 w-full rounded-md" />
            <Skeleton className="h-11 w-full rounded-md" />
          </div>
        </div>
      </div>
    );
  }

  // 3. Invalid / Expired / Revoked / Full / Error State
  if (loadError || !preview || !preview.valid || expiry.expired) {
    const reason = expiry.expired ? "EXPIRED" : preview?.reason || "NOT_FOUND";
    const headline =
      reason === "REVOKED"
        ? "Invitation Closed"
        : reason === "CAPACITY_REACHED"
        ? "Batch Limit Reached"
        : reason === "EXPIRED"
        ? "Invitation Link Expired"
        : "Invalid Invitation Link";
    const description =
      loadError ||
      (reason === "REVOKED"
        ? "Your instructor has closed this onboarding link. Ask them to display a new QR code if you still need to join."
        : reason === "CAPACITY_REACHED"
        ? "This onboarding link has reached its maximum number of students. Please speak with your instructor."
        : reason === "EXPIRED"
        ? "This invitation QR code has expired. Please ask your instructor for a fresh QR code."
        : "We couldn't find this batch invitation. Double-check the link or scan the QR code again.");

    return (
      <div className="min-h-[75vh] flex items-center justify-center px-4 py-10">
        <div className="notion-card rounded-xl p-6 sm:p-8 max-w-md w-full space-y-5 text-center">
          <div className="mx-auto h-12 w-12 rounded-full bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900 flex items-center justify-center text-red-600 dark:text-red-400">
            <AlertCircle className="h-6 w-6" />
          </div>
          <div className="space-y-1.5">
            <h1 className="notion-heading-2 text-xl text-ink">{headline}</h1>
            {(preview?.institute_name || preview?.batch_name) && (
              <p className="text-xs font-medium text-ink-secondary">
                {[preview.institute_name, preview.branch_name, preview.batch_name]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            )}
            <p className="text-xs text-ink-muted leading-relaxed pt-1">{description}</p>
          </div>
          <div className="pt-2 flex flex-col gap-2">
            <Link href="/auth/login?role=student" className="notion-btn-primary justify-center">
              <span>Already Registered? Sign In</span>
              <ArrowRight className="h-3.5 w-3.5 shrink-0" />
            </Link>
          </div>
        </div>
      </div>
    );
  }

  // 4. Already signed in as a student in this exact batch
  if (existingStudent && !registerAnother) {
    return (
      <div className="min-h-[75vh] flex items-center justify-center px-4 py-10">
        <div className="notion-card rounded-xl p-6 sm:p-8 max-w-md w-full space-y-5 text-center">
          <div className="mx-auto h-12 w-12 rounded-full bg-primary/10 border border-primary/20 flex items-center justify-center text-primary">
            <GraduationCap className="h-6 w-6" />
          </div>
          <div className="space-y-1.5">
            <h1 className="notion-heading-2 text-xl text-ink">Already Joined</h1>
            <p className="text-xs text-ink-muted leading-relaxed">
              You&apos;re already signed into{" "}
              <strong className="text-ink">{preview.batch_name}</strong> as{" "}
              <strong className="text-ink">{existingStudent.full_name}</strong>
              {existingStudent.roll_number ? (
                <>
                  {" "}
                  (<code className="font-mono">{existingStudent.roll_number}</code>)
                </>
              ) : null}
              .
            </p>
          </div>
          <div className="flex flex-col gap-2 pt-1">
            <Link href="/student/portal" className="notion-btn-primary justify-center">
              <span>Open Student Portal</span>
              <ArrowRight className="h-3.5 w-3.5 shrink-0" />
            </Link>
            <button
              type="button"
              onClick={() => {
                getOrCreateIdempotencyKey(idempStorageKey, true);
                setRegisterAnother(true);
              }}
              className="text-xs text-ink-muted hover:text-ink underline underline-offset-4 py-1.5 cursor-pointer"
            >
              Register a different student on this device
            </button>
          </div>
        </div>
      </div>
    );
  }

  // 5. Primary 3-field self-onboarding form
  return (
    <div className="min-h-[75vh] flex items-center justify-center px-4 py-8 sm:py-12">
      <div className="notion-card rounded-xl p-5 sm:p-7 max-w-md w-full space-y-5">
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center gap-2 text-[11px] font-medium">
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-canvas-soft border border-hairline text-ink-secondary">
              <GraduationCap className="h-3.5 w-3.5 text-primary shrink-0" />
              <span className="truncate max-w-[200px]">
                {[preview.institute_name, preview.branch_name].filter(Boolean).join(" · ")}
              </span>
            </span>
            {expiry.text && (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900 text-emerald-700 dark:text-emerald-300 tabular-nums">
                <Clock className="h-3 w-3 shrink-0" />
                <span>{expiry.text}</span>
              </span>
            )}
            {preview.remaining_slots !== null && preview.remaining_slots !== undefined && (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-canvas-soft border border-hairline text-ink-secondary tabular-nums">
                <Users className="h-3 w-3 shrink-0" />
                <span>{preview.remaining_slots} left</span>
              </span>
            )}
          </div>

          <div>
            <h1 className="notion-heading-2 text-xl sm:text-2xl text-ink">
              Join {preview.batch_name}
            </h1>
            <p className="text-xs text-ink-muted mt-1 leading-relaxed">
              Enter your name and set a password. We&apos;ll assign your Roll Number and sign you in immediately.
            </p>
          </div>
        </div>

        {existingStaff && (
          <div className="flex items-start gap-2 rounded-md border border-amber-300/80 dark:border-amber-800/70 bg-amber-50/80 dark:bg-amber-950/30 p-3 text-[11px] text-amber-900 dark:text-amber-200">
            <ShieldAlert className="h-4 w-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
            <span>
              You&apos;re currently signed in as <strong>{existingStaff.full_name}</strong> ({existingStaff.role}). Submitting this form will switch this browser to the new student account.
            </span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <FormInput
            label="Full Name"
            placeholder="e.g. Aarav Sharma"
            autoComplete="name"
            required
            maxLength={100}
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            disabled={submitting}
          />

          <div className="space-y-1">
            <label className="block text-xs font-medium text-ink-secondary">
              Create Password
            </label>
            <div className="relative">
              <input
                type={showPassword ? "text" : "password"}
                placeholder="At least 8 characters"
                autoComplete="new-password"
                required
                minLength={8}
                maxLength={128}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={submitting}
                className="w-full rounded-xs border border-[#dddddd] dark:border-[#333333] bg-surface pl-3 pr-10 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-primary focus:outline-none transition-colors"
              />
              <button
                type="button"
                onClick={() => setShowPassword((prev) => !prev)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-ink-muted hover:text-ink cursor-pointer"
                aria-label={showPassword ? "Hide password" : "Show password"}
              >
                {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </div>

          <div className="space-y-1">
            <label className="block text-xs font-medium text-ink-secondary">
              Confirm Password
            </label>
            <div className="relative">
              <input
                type={showConfirmPassword ? "text" : "password"}
                placeholder="Re-enter your password"
                autoComplete="new-password"
                required
                minLength={8}
                maxLength={128}
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                disabled={submitting}
                className={`w-full rounded-xs border bg-surface pl-3 pr-10 py-2 text-sm text-ink placeholder:text-ink-faint focus:outline-none transition-colors ${
                  passwordMismatch
                    ? "border-red-400 focus:border-red-500"
                    : "border-[#dddddd] dark:border-[#333333] focus:border-primary"
                }`}
              />
              <button
                type="button"
                onClick={() => setShowConfirmPassword((prev) => !prev)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-ink-muted hover:text-ink cursor-pointer"
                aria-label={showConfirmPassword ? "Hide password" : "Show password"}
              >
                {showConfirmPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
            {passwordMismatch && (
              <p className="text-[11px] text-red-600 dark:text-red-400">
                Passwords do not match.
              </p>
            )}
          </div>

          {submitError && (
            <div className="flex items-start gap-2 rounded-md border border-red-200 dark:border-red-900/70 bg-red-50 dark:bg-red-950/30 p-3 text-xs text-red-700 dark:text-red-300">
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
              <span>{submitError}</span>
            </div>
          )}

          <button
            type="submit"
            disabled={submitting || passwordMismatch}
            className="notion-btn-primary w-full justify-center py-2.5 text-sm disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {submitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin shrink-0" />
                <span>Creating Account...</span>
              </>
            ) : (
              <>
                <span>Create Account &amp; Get Roll Number</span>
                <ArrowRight className="h-4 w-4 shrink-0" />
              </>
            )}
          </button>
        </form>

        <div className="pt-2 border-t border-hairline text-center text-xs text-ink-muted">
          Already have a Roll Number?{" "}
          <Link href="/auth/login?role=student" className="text-primary font-medium hover:underline">
            Sign in
          </Link>
        </div>
      </div>
    </div>
  );
}
