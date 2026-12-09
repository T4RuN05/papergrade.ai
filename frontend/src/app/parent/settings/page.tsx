"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { GraduationCap, Loader2, LogOut, ShieldCheck, Smartphone } from "lucide-react";
import { api, getAuthToken, getStoredUser } from "@/lib/api";
import { useActiveSessions } from "@/lib/queries";
import { useTenant } from "@/lib/TenantContext";
import { PersonAvatar } from "@/components/PersonAvatar";

export default function ParentSettingsPage() {
  const { logout } = useTenant();
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [signingOut, setSigningOut] = useState(false);
  const [driveStatus, setDriveStatus] = useState<any>(null);
  const [driveBusy, setDriveBusy] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const { data: sessionsData, refetch: refetchSessions } = useActiveSessions(true);
  const sessions: any[] = sessionsData?.sessions || [];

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
        api.getGoogleConnectionStatus().then((d: any) => { if (!cancelled) setDriveStatus(d); }).catch(() => null);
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

      <section className="notion-card rounded-lg p-4 space-y-2.5">
        <h2 className="text-xs font-semibold text-ink">Google Account &amp; Drive</h2>
        <p className="text-xs text-ink-muted">
          Link your Google account to save your child&apos;s graded papers to Google Drive and enable 1-click Google Sign-In.
        </p>
        {driveStatus?.is_connected ? (
          <div className="flex items-center justify-between gap-2 pt-1">
            <span className="text-xs text-ink font-medium truncate">
              Connected: {driveStatus.google_email || "Google Account"}
            </span>
            <button
              type="button"
              disabled={driveBusy}
              onClick={async () => {
                setDriveBusy(true);
                try {
                  await api.disconnectGoogleConnection();
                  setDriveStatus({ is_connected: false });
                } finally {
                  setDriveBusy(false);
                }
              }}
              className="notion-btn-utility !min-h-8 h-8 px-3 text-xs shrink-0"
            >
              Disconnect
            </button>
          </div>
        ) : (
          <button
            type="button"
            disabled={driveBusy}
            onClick={async () => {
              setDriveBusy(true);
              try {
                const res = await api.getGoogleAuthUrl("byos", "/parent/settings");
                if (res?.authorization_url) window.location.href = res.authorization_url;
              } finally {
                setDriveBusy(false);
              }
            }}
            className="notion-btn-primary !min-h-8 h-8 px-3 text-xs"
          >
            Connect Google Account
          </button>
        )}
      </section>

      <section className="notion-card p-5 sm:p-6 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3.5 border-b border-hairline">
          <div className="space-y-1">
            <div className="flex items-center gap-2 flex-wrap">
              <h2 className="notion-section-title text-[15px] sm:text-base text-ink">
                Active Sessions &amp; Devices
              </h2>
              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium bg-canvas-soft border border-hairline text-ink-secondary tabular-nums">
                <span className="w-1.5 h-1.5 rounded-full bg-accent-green shrink-0" />
                <span>{sessions.length || 1} Active</span>
              </span>
            </div>
            <p className="text-xs text-ink-muted">
              Browsers and installed PWAs currently signed in to this parent account (valid up to 90 days).
            </p>
          </div>
          {sessions.length > 1 && (
            <button
              type="button"
              onClick={async () => {
                setRevokingId("ALL");
                try {
                  await api.revokeOtherSessions();
                  await refetchSessions();
                } finally {
                  setRevokingId(null);
                }
              }}
              disabled={revokingId === "ALL"}
              className="notion-btn-danger w-full sm:w-auto justify-center text-xs shrink-0 disabled:opacity-50"
            >
              {revokingId === "ALL" ? "Signing Out..." : "Sign Out Other Devices"}
            </button>
          )}
        </div>
        {sessions.length === 0 ? (
          <p className="text-xs text-ink-muted">No active sessions found.</p>
        ) : (
          <div className="divide-y divide-hairline">
            {sessions.map((s: any) => (
              <div key={s.id} className="py-2.5 flex items-center justify-between gap-3 text-xs">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-ink truncate">
                      {s.device_label || s.user_agent || "Device"}
                    </span>
                    {s.is_current && (
                      <span className="px-1.5 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-500/10 text-emerald-600">
                        This device
                      </span>
                    )}
                  </div>
                  <p className="text-[11px] text-ink-muted truncate mt-0.5">
                    {s.ip_address || "IP hidden"}
                    {s.last_seen_at ? ` · Last active ${new Date(s.last_seen_at).toLocaleDateString()}` : ""}
                  </p>
                </div>
                {!s.is_current && (
                  <button
                    type="button"
                    disabled={revokingId === s.id}
                    onClick={async () => {
                      setRevokingId(s.id);
                      try {
                        await api.revokeSession(s.id);
                        await refetchSessions();
                      } finally {
                        setRevokingId(null);
                      }
                    }}
                    className="notion-btn-utility !min-h-7 h-7 px-2.5 text-[11px] shrink-0"
                  >
                    Revoke
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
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
