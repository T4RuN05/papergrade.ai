"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { GraduationCap, Loader2, LogOut, ShieldCheck, Smartphone } from "lucide-react";
import { api, getAuthToken, getStoredUser } from "@/lib/api";
import { useTenant } from "@/lib/TenantContext";
import { PersonAvatar } from "@/components/PersonAvatar";

export default function ParentSettingsPage() {
  const { logout } = useTenant();
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => {
    if (!getAuthToken()) {
      window.location.replace("/parent/login");
      return;
    }
    const stored = getStoredUser();
    if (stored?.role && stored.role !== "PARENT") {
      window.location.replace(stored.role === "STUDENT" ? "/student/portal" : "/overview");
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const res = await api.getParentPortalState();
        if (!cancelled) setData(res);
      } catch (err: any) {
        if (!cancelled) setError(err?.message || "Could not load your account details.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const handleSignOut = () => {
    if (signingOut) return;
    setSigningOut(true);
    logout();
  };

  const parent = data?.parent || {};
  const stored = getStoredUser();
  const parentName = parent.full_name || stored?.full_name || "Parent";
  const children: any[] = data?.linked_students || [];

  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 py-6 sm:py-9 space-y-5">
      <div className="min-w-0">
        <div className="flex items-center gap-2 text-[11px] font-mono uppercase tracking-wider text-ink-muted font-semibold">
          <GraduationCap className="h-3.5 w-3.5" />
          <span>Parent Portal</span>
        </div>
        <h1 className="notion-heading-2 text-xl sm:text-2xl text-ink mt-1">Account &amp; Settings</h1>
        <p className="text-xs text-ink-muted mt-0.5">
          Your read-only parent account and the children linked to it.
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700 dark:border-[#4a2222] dark:bg-[#2a1313] dark:text-[#f28b82]">
          {error}
        </div>
      )}

      <section className="notion-card rounded-lg p-4 space-y-3">
        <h2 className="text-xs font-semibold text-ink">Parent Profile</h2>
        <div className="flex items-center gap-3">
          <PersonAvatar name={parentName} src={stored?.google_picture} size={44} />
          <div className="min-w-0 space-y-0.5">
            <p className="text-sm font-semibold text-ink truncate">{parentName}</p>
            <p className="text-[11px] text-ink-muted flex items-center gap-1.5">
              <Smartphone className="h-3.5 w-3.5" />
              <span className="font-mono tabular-nums">
                {loading ? "Loading..." : parent.phone_number || "Registered mobile number"}
              </span>
            </p>
          </div>
        </div>
        <p className="text-[11px] text-ink-muted leading-relaxed border-t border-hairline pt-2.5">
          You sign in with your child&apos;s roll number and this mobile number. To change the number, ask your
          coaching branch — parents cannot edit roster details.
        </p>
      </section>

      <section className="notion-card rounded-lg p-4 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold text-ink">Linked Children</h2>
          {loading && <Loader2 className="h-3.5 w-3.5 animate-spin text-ink-muted" />}
        </div>
        {children.length === 0 && !loading ? (
          <p className="text-[11px] text-ink-muted">No children are linked to this account yet.</p>
        ) : (
          <div className="divide-y divide-hairline">
            {children.map((child) => (
              <div key={child.id} className="flex items-center justify-between gap-3 py-2.5">
                <div className="flex items-center gap-2.5 min-w-0">
                  <PersonAvatar name={child.full_name} src={child.avatar_url} size={32} />
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-ink truncate">{child.full_name}</p>
                    <p className="text-[11px] text-ink-muted truncate">
                      <span className="font-mono">{child.roll_number}</span>
                      {child.batch_name ? ` · ${child.batch_name}` : ""}
                      {child.branch_name ? ` · ${child.branch_name}` : ""}
                    </p>
                  </div>
                </div>
                <Link href="/parent/portal" className="text-[11px] font-semibold text-primary hover:underline shrink-0">
                  View results
                </Link>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-lg border border-hairline bg-canvas-soft p-3.5 text-[11px] text-ink-muted space-y-1.5">
        <div className="flex items-center gap-1.5 font-semibold text-ink text-xs">
          <ShieldCheck className="h-3.5 w-3.5 text-primary" />
          Read-only access
        </div>
        <p className="leading-relaxed">
          Parent sessions last 90 days. Uploads, revaluation requests and paper edits stay with the student
          account and the coaching branch.
        </p>
      </section>

      <button
        type="button"
        onClick={handleSignOut}
        disabled={signingOut}
        className="notion-btn-danger w-full sm:w-auto justify-center disabled:opacity-60"
      >
        {signingOut ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <LogOut className="h-3.5 w-3.5" />}
        <span>{signingOut ? "Signing out..." : "Sign out of Parent Portal"}</span>
      </button>
    </div>
  );
}
