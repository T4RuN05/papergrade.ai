"use client";

import React, { Suspense, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowRight, CheckCircle2, GraduationCap, Loader2, Lock, Phone, ShieldCheck } from "lucide-react";
import { api, getAuthToken, getStoredUser } from "@/lib/api";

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
    <div className="min-h-[80vh] flex items-center justify-center px-4 py-10 bg-canvas-soft">
      <div className="w-full max-w-md space-y-4">
        <div className="text-center space-y-2">
          <div className="mx-auto h-11 w-11 rounded-full bg-primary/10 border border-primary/20 flex items-center justify-center text-primary">
            <GraduationCap className="h-5 w-5" />
          </div>
          <h1 className="notion-heading-2 text-xl text-ink">Parent Portal</h1>
          <p className="text-xs text-ink-muted leading-relaxed max-w-sm mx-auto">
            Enter your child&apos;s roll number and the mobile number registered with the branch to view marks
            and checked answer sheets.
          </p>
        </div>

        {!match ? (
          <form onSubmit={handleLookup} className="notion-card rounded-lg p-5 space-y-3.5">
            <div className="space-y-1.5">
              <label className="block text-[11px] font-mono uppercase tracking-wider text-ink-muted font-semibold">
                Child&apos;s Roll Number
              </label>
              {rollLocked ? (
                <div className="flex items-center justify-between gap-2 rounded-md border border-hairline bg-canvas-soft px-3 py-2">
                  <span className="font-mono text-xs font-semibold text-ink">{rollNumber}</span>
                  <button
                    type="button"
                    onClick={() => setRollLocked(false)}
                    className="text-[11px] font-medium text-primary hover:underline"
                  >
                    Change
                  </button>
                </div>
              ) : (
                <input
                  value={rollNumber}
                  onChange={(e) => setRollNumber(e.target.value.toUpperCase())}
                  placeholder="e.g. C25-BVI-042"
                  autoCapitalize="characters"
                  className="w-full rounded-md border border-hairline bg-surface px-3 py-2 text-sm text-ink font-mono placeholder:text-ink-faint focus:outline-none focus:ring-2 focus:ring-primary/30"
                  required
                />
              )}
            </div>

            <div className="space-y-1.5">
              <label className="block text-[11px] font-mono uppercase tracking-wider text-ink-muted font-semibold">
                Registered Mobile Number
              </label>
              <div className="relative">
                <Phone className="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-ink-faint" />
                <input
                  value={phone}
                  onChange={(e) => setPhone(e.target.value.replace(/\D/g, "").slice(0, 10))}
                  type="tel"
                  inputMode="numeric"
                  maxLength={10}
                  placeholder="10-digit mobile number"
                  autoFocus
                  className="w-full rounded-md border border-hairline bg-surface pl-9 pr-3 py-2 text-sm text-ink font-mono tracking-wide placeholder:text-ink-faint focus:outline-none focus:ring-2 focus:ring-primary/30"
                  required
                />
              </div>
            </div>

            {error && (
              <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[11px] text-red-700 dark:border-[#4a2222] dark:bg-[#2a1313] dark:text-[#f28b82]">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading || phone.length !== 10 || !rollNumber.trim()}
              className="notion-btn-primary w-full justify-center !min-h-[40px] text-sm disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowRight className="h-4 w-4" />}
              <span>{loading ? "Checking details..." : "View My Child's Results"}</span>
            </button>

            <p className="flex items-center justify-center gap-1.5 text-[11px] text-ink-muted pt-1">
              <Lock className="h-3 w-3" />
              Read-only access. No password needed.
            </p>
          </form>
        ) : (
          <div className="notion-card rounded-lg p-5 space-y-4">
            <div className="space-y-1 text-center">
              <p className="text-[11px] font-mono uppercase tracking-wider text-ink-muted font-semibold">
                Is this your child?
              </p>
              <p className="text-xs text-ink-muted">
                Please confirm the student details before continuing.
              </p>
            </div>

            <div className="rounded-md border border-hairline bg-canvas-soft p-3.5 space-y-1">
              <div className="text-sm font-semibold text-ink">{primary?.full_name}</div>
              <div className="text-xs text-ink-muted font-mono">{primary?.roll_number}</div>
              <div className="text-[11px] text-ink-muted">
                {[primary?.batch_name, primary?.branch_name].filter(Boolean).join(" · ")}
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
              <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[11px] text-red-700 dark:border-[#4a2222] dark:bg-[#2a1313] dark:text-[#f28b82]">
                {error}
              </div>
            )}

            <div className="flex flex-col gap-2">
              <button
                type="button"
                onClick={handleConfirm}
                disabled={confirming}
                className="notion-btn-primary w-full justify-center !min-h-[40px] text-sm disabled:opacity-60"
              >
                {confirming ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />}
                <span>{confirming ? "Signing in..." : "Yes, this is my child — Continue"}</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  setMatch(null);
                  setError(null);
                }}
                className="notion-btn-utility w-full justify-center !min-h-[36px] text-xs"
              >
                That&apos;s not right — go back
              </button>
            </div>

            <p className="flex items-center justify-center gap-1.5 text-[11px] text-ink-muted">
              <ShieldCheck className="h-3 w-3" />
              Linked by your branch&apos;s registered contact number.
            </p>
          </div>
        )}

        <p className="text-center text-[11px] text-ink-muted">
          Student?{" "}
          <Link href="/auth/login?role=student" className="text-primary hover:underline">
            Sign in to the student portal
          </Link>
        </p>
      </div>
    </div>
  );
}

export default function ParentLoginPage() {
  return (
    <Suspense fallback={<div className="min-h-[60vh] flex items-center justify-center"><Loader2 className="h-5 w-5 animate-spin text-ink-muted" /></div>}>
      <ParentLoginContent />
    </Suspense>
  );
}
