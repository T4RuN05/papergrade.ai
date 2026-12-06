"use client";

import React, { Suspense, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import Image from "next/image";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowRight, CheckCircle2, GraduationCap, Loader2, Lock, ShieldCheck } from "lucide-react";
import { api, getAuthToken, getStoredUser, setAuthToken } from "@/lib/api";
import { FormInput } from "@/components/ui";
import { PersonAvatar } from "@/components/PersonAvatar";
import { GoogleSignInButton } from "@/components/auth/GoogleSignInButton";

function ParentLoginContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialRoll = (searchParams.get("roll") || "").trim();

  const [rollNumber, setRollNumber] = useState(initialRoll);
  const [phone, setPhone] = useState("");
  const [rollLocked, setRollLocked] = useState(Boolean(initialRoll));
  const [loading, setLoading] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [match, setMatch] = useState<any>(null);

  useEffect(() => {
    const token = getAuthToken();
    const stored = getStoredUser();
    if (token && stored?.role === "PARENT") {
      router.replace("/parent/portal");
    }
  }, [router]);

  const primary = match?.primary_student;
  const siblings = useMemo(
    () => (match?.linked_students || []).filter((s: any) => s.student_id !== primary?.student_id),
    [match, primary]
  );

  const handleLookup = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await api.parentLookup({
        roll_number: rollNumber.trim(),
        phone_number: phone.trim(),
      });
      setMatch(res);
    } catch (err: any) {
      setError(err?.message || "We could not match these details. Please check with your branch.");
    } finally {
      setLoading(false);
    }
  };

  const handleConfirm = async () => {
    if (!match?.confirm_token) return;
    setError(null);
    setConfirming(true);
    try {
      await api.parentConfirm(match.confirm_token);
      window.location.replace("/parent/portal");
    } catch (err: any) {
      setError(err?.message || "Could not complete sign-in. Please try again.");
      setConfirming(false);
    }
  };

  return (
    <div className="flex min-h-[75vh] items-center justify-center py-6 sm:py-10 px-4">
      <div className="w-full max-w-[390px] space-y-5">
        <div className="text-center space-y-2">
          <Image
            src="/logo-icon.png"
            alt="PaperGrade AI"
            width={44}
            height={44}
            className="mx-auto h-11 w-11 object-contain"
            priority
          />
          <h1 className="notion-heading-2 text-[22px] sm:text-[26px] text-ink">
            {match ? "Confirm Your Child" : "Parent Portal Sign-In"}
          </h1>
          <p className="text-[13px] text-ink-muted leading-relaxed">
            {match
              ? "Please confirm the student details before continuing."
              : "Enter your child's Roll Number and the mobile number registered with the branch to view marks and checked answer sheets."}
          </p>
        </div>

        {!match ? (
          <div className="notion-card p-5 sm:p-6">
            <form onSubmit={handleLookup} className="space-y-4">
              {rollLocked ? (
                <div className="w-full flex flex-col space-y-1.5">
                  <label className="text-xs font-semibold text-ink-secondary">Child&apos;s Roll Number</label>
                  <div className="flex items-center justify-between gap-2 rounded-xs border border-[#dddddd] dark:border-[#333333] bg-canvas-soft px-3 py-1.5">
                    <span className="font-mono text-sm font-semibold text-ink truncate">{rollNumber}</span>
                    <button
                      type="button"
                      onClick={() => setRollLocked(false)}
                      className="text-xs font-medium text-primary hover:text-primary-active hover:underline cursor-pointer shrink-0"
                    >
                      Change
                    </button>
                  </div>
                </div>
              ) : (
                <FormInput
                  label="Child's Roll Number"
                  placeholder="e.g. C25-BVI-042"
                  value={rollNumber}
                  autoCapitalize="characters"
                  className="font-mono"
                  onChange={(e) => setRollNumber(e.target.value.toUpperCase())}
                  required
                />
              )}

              <FormInput
                label="Registered Mobile Number"
                type="tel"
                inputMode="numeric"
                maxLength={10}
                placeholder="10-digit mobile number"
                value={phone}
                autoFocus
                className="font-mono tracking-wide"
                onChange={(e) => setPhone(e.target.value.replace(/\D/g, "").slice(0, 10))}
                required
              />

              {error && (
                <div className="flex items-start gap-2.5 rounded-md bg-canvas-soft border border-red-300/70 dark:border-red-500/30 p-3 text-xs text-red-700 dark:text-red-400">
                  <span className="leading-relaxed font-medium">{error}</span>
                </div>
              )}

              <button
                type="submit"
                disabled={loading || phone.length !== 10 || !rollNumber.trim()}
                className="notion-btn-primary w-full h-10 text-xs sm:text-[13px] font-medium disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {loading ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
                ) : (
                  <ArrowRight className="h-3.5 w-3.5 shrink-0" />
                )}
                <span>{loading ? "Checking details..." : "View My Child's Results"}</span>
              </button>
            </form>

            <div className="mt-4 pt-3.5 border-t border-hairline space-y-2.5">
              <GoogleSignInButton
                disabled={loading}
                isActive={true}
                onFallbackRedirect={async () => {
                  try {
                    const res = await api.getGoogleAuthUrl("login", "/parent/portal");
                    if (res?.authorization_url) window.location.href = res.authorization_url;
                  } catch (err: any) {
                    setError(err?.message || "Google Sign-In is not available right now.");
                  }
                }}
                onVerified={(payload: any) => {
                  setAuthToken(payload.access_token, {
                    id: payload.user_id,
                    role: payload.role,
                    full_name: payload.full_name,
                    email: payload.email,
                    institute_id: payload.institute_id,
                    branch_id: payload.branch_id,
                    google_email: payload.google_email,
                    google_picture: payload.google_picture,
                  });
                  window.location.replace(payload.role === "PARENT" ? "/parent/portal" : "/overview");
                }}
                onError={(msg: string) => setError(msg)}
              />
              <div className="flex items-center justify-center gap-1.5 text-xs text-ink-muted">
                <Lock className="h-3 w-3 shrink-0" />
                <span>Read-only access. Link Google in Settings for 1-click sign-in.</span>
              </div>
            </div>
          </div>
        ) : (
          <div className="notion-card p-5 sm:p-6 space-y-4">
            <div className="rounded-md border border-hairline bg-canvas-soft p-3.5 flex items-center gap-3">
              <PersonAvatar name={primary?.full_name} src={primary?.avatar_url} size={38} />
              <div className="min-w-0 space-y-1">
                <div className="text-sm font-semibold text-ink truncate">{primary?.full_name}</div>
                <div className="text-xs text-ink-muted font-mono">{primary?.roll_number}</div>
                <div className="text-[11px] text-ink-muted">
                  {[primary?.batch_name, primary?.branch_name].filter(Boolean).join(" · ")}
                </div>
              </div>
            </div>

            {siblings.length > 0 && (
              <div className="rounded-md border border-hairline p-3 space-y-1.5">
                <p className="text-[11px] font-medium text-ink-secondary">
                  Also linked to this mobile number
                </p>
                {siblings.map((s: any) => (
                  <div key={s.student_id} className="flex items-center justify-between gap-2 text-xs">
                    <span className="text-ink truncate">{s.full_name}</span>
                    <span className="font-mono text-[11px] text-ink-muted shrink-0">{s.roll_number}</span>
                  </div>
                ))}
              </div>
            )}

            {error && (
              <div className="flex items-start gap-2.5 rounded-md bg-canvas-soft border border-red-300/70 dark:border-red-500/30 p-3 text-xs text-red-700 dark:text-red-400">
                <span className="leading-relaxed font-medium">{error}</span>
              </div>
            )}

            <button
              type="button"
              onClick={handleConfirm}
              disabled={confirming}
              className="notion-btn-primary w-full h-10 text-xs sm:text-[13px] font-medium disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {confirming ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
              ) : (
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
              )}
              <span>{confirming ? "Signing in..." : "Yes, this is my child — Continue"}</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setMatch(null);
                setError(null);
              }}
              className="notion-btn-utility w-full h-9 justify-center text-xs"
            >
              That&apos;s not right — go back
            </button>

            <div className="pt-3.5 border-t border-hairline flex items-center justify-center gap-1.5 text-xs text-ink-muted">
              <ShieldCheck className="h-3 w-3 shrink-0" />
              <span>Linked by your branch&apos;s registered contact number.</span>
            </div>
          </div>
        )}

        {!match && (
          <Link
            href="/auth/login?role=student"
            className="notion-btn-utility w-full justify-center h-10 text-xs"
          >
            <GraduationCap className="h-3.5 w-3.5 text-primary shrink-0" />
            <span>Student? Sign in to the student portal</span>
            <ArrowRight className="h-3.5 w-3.5 shrink-0" />
          </Link>
        )}
      </div>
    </div>
  );
}

export default function ParentLoginPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-[60vh] flex items-center justify-center">
          <Loader2 className="h-5 w-5 animate-spin text-ink-muted" />
        </div>
      }
    >
      <ParentLoginContent />
    </Suspense>
  );
}
