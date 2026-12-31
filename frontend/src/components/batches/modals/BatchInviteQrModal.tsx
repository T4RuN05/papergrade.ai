"use client";

import React, { useState, useEffect, useRef, useCallback } from "react";
import { QRCodeSVG } from "qrcode.react";
import {
  QrCode,
  Copy,
  Check,
  Maximize2,
  Minimize2,
  Download,
  Clock,
  Users,
  RefreshCw,
  Ban,
  Loader2,
  Plus,
  Share2,
} from "lucide-react";
import { api } from "@/lib/api";
import { useToast } from "@/lib/ToastContext";
import { ModalCard } from "@/components/ui";
import type { BatchInvite, BatchInviteRecentStudent } from "@/lib/types";

interface BatchInviteQrModalProps {
  isOpen: boolean;
  onClose: () => void;
  batchId: string;
  batchName?: string;
  branchName?: string;
  instituteName?: string;
  onStudentsJoined?: () => void;
}

const EXPIRY_PRESETS = [
  { label: "15m", minutes: 15 },
  { label: "30m", minutes: 30 },
  { label: "1h", minutes: 60 },
  { label: "2h", minutes: 120 },
  { label: "24h", minutes: 1440 },
];

function formatCountdown(expiresAtIso: string, nowMs: number): { text: string; expired: boolean } {
  const targetMs = Date.parse(expiresAtIso);
  if (Number.isNaN(targetMs)) return { text: "Expired", expired: true };
  const diffSec = Math.floor((targetMs - nowMs) / 1000);
  if (diffSec <= 0) return { text: "Expired", expired: true };
  const hours = Math.floor(diffSec / 3600);
  const mins = Math.floor((diffSec % 3600) / 60);
  const secs = diffSec % 60;
  if (hours > 0) return { text: `${hours}h ${mins}m ${secs}s`, expired: false };
  return { text: `${mins}m ${String(secs).padStart(2, "0")}s`, expired: false };
}

export function BatchInviteQrModal({
  isOpen,
  onClose,
  batchId,
  batchName,
  branchName,
  instituteName,
  onStudentsJoined,
}: BatchInviteQrModalProps) {
  const { toast } = useToast();
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [extending, setExtending] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [confirmRevoke, setConfirmRevoke] = useState(false);

  const [invite, setInvite] = useState<BatchInvite | null>(null);
  const [recentStudents, setRecentStudents] = useState<BatchInviteRecentStudent[]>([]);
  const [showSetup, setShowSetup] = useState(false);

  // Setup fields
  const [expiryMinutes, setExpiryMinutes] = useState<number>(30);
  const [maxUsesInput, setMaxUsesInput] = useState<string>("");
  const [labelInput, setLabelInput] = useState<string>("");

  // UI helpers
  const [projectorMode, setProjectorMode] = useState(false);
  const [copiedLink, setCopiedLink] = useState(false);
  const [copiedWhatsapp, setCopiedWhatsapp] = useState(false);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  const prevUseCountRef = useRef<number>(0);
  const qrContainerRef = useRef<HTMLDivElement>(null);

  const fetchActiveInvite = useCallback(
    async (silent = false) => {
      if (!batchId) return;
      if (!silent) setLoading(true);
      try {
        const res = await api.getActiveBatchInvite(batchId);
        if (res.invite) {
          if (res.invite.use_count > prevUseCountRef.current && prevUseCountRef.current >= 0) {
            onStudentsJoined?.();
          }
          prevUseCountRef.current = res.invite.use_count;
          setInvite(res.invite);
          setRecentStudents(res.recent_students || []);
          setShowSetup(false);
        } else {
          setInvite(null);
          setRecentStudents([]);
          setShowSetup(true);
          prevUseCountRef.current = 0;
        }
      } catch (err: any) {
        if (!silent) {
          toast.error(err?.message || "Could not load onboarding QR link.", {
            title: "QR Load Failed",
          });
        }
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [batchId, onStudentsJoined, toast]
  );

  useEffect(() => {
    if (!isOpen) {
      setProjectorMode(false);
      setConfirmRevoke(false);
      return;
    }
    prevUseCountRef.current = 0;
    setNowMs(Date.now());
    fetchActiveInvite(false);
  }, [isOpen, batchId, fetchActiveInvite]);

  // 1-second local countdown tick while modal is open with an invite
  useEffect(() => {
    if (!isOpen || !invite) return;
    const tick = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(tick);
  }, [isOpen, invite]);

  // Poll every 4s ONLY while the modal is open and the invite is active (zero idle egress)
  const countdown = invite ? formatCountdown(invite.expires_at, nowMs) : { text: "", expired: false };
  const isPollActive = Boolean(
    isOpen && invite && !invite.is_revoked && !countdown.expired && !showSetup
  );

  useEffect(() => {
    if (!isPollActive) return;
    const interval = setInterval(() => {
      fetchActiveInvite(true);
    }, 4000);
    return () => clearInterval(interval);
  }, [isPollActive, fetchActiveInvite]);

  // Close projector overlay on Escape
  useEffect(() => {
    if (!projectorMode) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setProjectorMode(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [projectorMode]);

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    const clampedMinutes = Math.max(5, Math.min(1440, Math.round(expiryMinutes || 30)));
    let parsedMax: number | null = null;
    if (maxUsesInput.trim() !== "") {
      const n = Number(maxUsesInput.trim());
      if (!Number.isInteger(n) || n < 1 || n > 500) {
        toast.error("Max students must be a whole number between 1 and 500.", {
          title: "Invalid Capacity",
        });
        return;
      }
      parsedMax = n;
    }

    setCreating(true);
    try {
      const created = await api.createBatchInvite(batchId, {
        expires_in_minutes: clampedMinutes,
        max_uses: parsedMax,
        label: labelInput.trim() || null,
        replace_existing: true,
      });
      setInvite(created);
      setRecentStudents([]);
      prevUseCountRef.current = created.use_count;
      setShowSetup(false);
      setConfirmRevoke(false);
      setNowMs(Date.now());
      toast.success("Onboarding QR code is live. Project it for students to scan.", {
        title: "QR Code Generated",
      });
    } catch (err: any) {
      toast.error(err?.message || "Failed to generate QR code.", {
        title: "Generation Failed",
      });
    } finally {
      setCreating(false);
    }
  };

  const handleExtend = async (minutes: number) => {
    if (!invite) return;
    setExtending(true);
    try {
      const updated = await api.extendBatchInvite(batchId, invite.id, {
        extend_minutes: minutes,
      });
      setInvite(updated);
      setNowMs(Date.now());
      toast.success(`Extended link expiry by +${minutes} minutes (max 24h from now).`, {
        title: "Expiry Extended",
      });
    } catch (err: any) {
      toast.error(err?.message || "Could not extend expiry.", { title: "Extend Failed" });
    } finally {
      setExtending(false);
    }
  };

  const handleRevoke = async () => {
    if (!invite) return;
    setRevoking(true);
    try {
      await api.revokeBatchInvite(batchId, invite.id);
      setInvite(null);
      setRecentStudents([]);
      setShowSetup(true);
      setConfirmRevoke(false);
      setProjectorMode(false);
      toast.success("Onboarding link revoked immediately. No new students can register.", {
        title: "Link Revoked",
      });
    } catch (err: any) {
      toast.error(err?.message || "Could not revoke link.", { title: "Revoke Failed" });
    } finally {
      setRevoking(false);
    }
  };

  const handleCopy = async (text: string, type: "link" | "whatsapp") => {
    try {
      await navigator.clipboard.writeText(text);
      if (type === "link") {
        setCopiedLink(true);
        setTimeout(() => setCopiedLink(false), 2000);
      } else {
        setCopiedWhatsapp(true);
        setTimeout(() => setCopiedWhatsapp(false), 2000);
      }
      toast.success(type === "link" ? "Join link copied to clipboard." : "WhatsApp invite copied.");
    } catch {
      toast.error("Unable to copy to clipboard. Please copy manually.");
    }
  };

  const handleDownloadPng = () => {
    const svgEl = qrContainerRef.current?.querySelector("svg");
    if (!svgEl || !invite) return;
    const svgData = new XMLSerializer().serializeToString(svgEl);
    const canvas = document.createElement("canvas");
    const size = 1024;
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const img = new Image();
    const svgBlob = new Blob([svgData], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(svgBlob);
    img.onload = () => {
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, size, size);
      ctx.drawImage(img, 0, 0, size, size);
      URL.revokeObjectURL(url);
      const a = document.createElement("a");
      const safeName = (batchName || batchId).replace(/[^a-zA-Z0-9_-]+/g, "_");
      a.download = `${safeName}_Onboarding_QR.png`;
      a.href = canvas.toDataURL("image/png");
      a.click();
    };
    img.src = url;
  };

  const whatsappText = invite
    ? `Join *${invite.batch_name || batchName || "our batch"}*${
        invite.institute_name || instituteName ? ` (${invite.institute_name || instituteName})` : ""
      } on PaperGrade AI!\n\nTap the link, enter your full name & set your password to get your Roll Number immediately:\n${
        invite.join_url
      }\n\n⏳ Expires in ${countdown.expired ? "soon" : countdown.text}.`
    : "";

  // Fullscreen projector overlay for live classroom scanning
  if (projectorMode && invite && isOpen) {
    return (
      <div className="fixed inset-0 z-[120] bg-white text-neutral-900 flex flex-col items-center justify-between p-6 sm:p-10">
        <div className="w-full max-w-4xl flex items-center justify-between gap-4">
          <div className="min-w-0">
            <p className="text-xs sm:text-sm font-medium uppercase tracking-wider text-neutral-500 truncate">
              {[invite.institute_name || instituteName, invite.branch_name || branchName]
                .filter(Boolean)
                .join(" · ")}
            </p>
            <h2 className="text-xl sm:text-3xl font-bold tracking-tight text-neutral-900 truncate">
              {invite.batch_name || batchName}
            </h2>
          </div>
          <button
            type="button"
            onClick={() => setProjectorMode(false)}
            className="inline-flex items-center gap-2 rounded-lg border border-neutral-300 bg-neutral-100 px-4 py-2 text-sm font-medium text-neutral-800 hover:bg-neutral-200 transition-colors cursor-pointer shrink-0"
          >
            <Minimize2 className="h-4 w-4" />
            <span>Exit Projector</span>
          </button>
        </div>

        <div className="flex flex-col items-center justify-center gap-5 my-4">
          <div className="rounded-2xl border-4 border-neutral-900 bg-white p-5 shadow-xl">
            <QRCodeSVG
              value={invite.join_url}
              size={Math.min(
                420,
                typeof window !== "undefined" ? Math.min(window.innerWidth - 110, window.innerHeight - 280) : 340
              )}
              level="M"
              includeMargin
            />
          </div>
          <p className="text-sm sm:text-base font-medium text-neutral-700 text-center max-w-xl">
            Scan with your phone camera, enter your <strong>Full Name</strong> and create a password to get your Roll Number.
          </p>
          <code className="text-xs sm:text-sm font-mono bg-neutral-100 border border-neutral-200 rounded-md px-3 py-1.5 text-neutral-700 break-all max-w-xl text-center">
            {invite.join_url}
          </code>
        </div>

        <div className="flex flex-wrap items-center justify-center gap-4 text-sm sm:text-base font-semibold tabular-nums">
          <span className="inline-flex items-center gap-2 rounded-full bg-neutral-100 border border-neutral-200 px-4 py-2">
            <Users className="h-4 w-4 text-blue-600" />
            <span>
              {invite.use_count}
              {invite.max_uses ? ` / ${invite.max_uses}` : ""} Joined
            </span>
          </span>
          <span
            className={`inline-flex items-center gap-2 rounded-full border px-4 py-2 ${
              countdown.expired
                ? "bg-red-50 border-red-200 text-red-700"
                : "bg-emerald-50 border-emerald-200 text-emerald-700"
            }`}
          >
            <Clock className="h-4 w-4" />
            <span>{countdown.expired ? "Expired" : `Expires in ${countdown.text}`}</span>
          </span>
        </div>
      </div>
    );
  }

  return (
    <ModalCard
      isOpen={isOpen}
      onClose={onClose}
      title="Student Onboarding QR"
      maxWidth="max-w-xl"
    >
      {loading ? (
        <div className="py-12 flex flex-col items-center justify-center gap-3 text-xs text-ink-muted">
          <Loader2 className="h-6 w-6 animate-spin text-primary" />
          <span>Checking active invitation link...</span>
        </div>
      ) : showSetup || !invite ? (
        <form onSubmit={handleGenerate} className="space-y-4">
          <div className="rounded-lg border border-hairline bg-canvas-soft p-3.5 text-xs text-ink-secondary space-y-1">
            <div className="font-semibold text-ink flex items-center gap-2">
              <QrCode className="h-4 w-4 text-primary shrink-0" />
              <span>Instant Classroom Onboarding for {batchName || "Batch"}</span>
            </div>
            <p className="text-[11px] leading-relaxed text-ink-muted">
              Students scan the QR, enter their name and password, and automatically receive a unique sequential Roll Number and claimed account. Links expire automatically and can be revoked anytime.
            </p>
          </div>

          <div className="space-y-2">
            <label className="block text-xs font-semibold text-ink">Link Expiration</label>
            <div className="flex flex-wrap gap-1.5">
              {EXPIRY_PRESETS.map((preset) => (
                <button
                  key={preset.minutes}
                  type="button"
                  onClick={() => setExpiryMinutes(preset.minutes)}
                  className={`px-3 py-1.5 rounded-md text-xs font-medium border transition-colors cursor-pointer ${
                    expiryMinutes === preset.minutes
                      ? "border-primary bg-primary text-white"
                      : "border-hairline bg-surface text-ink-secondary hover:bg-canvas-soft"
                  }`}
                >
                  {preset.label}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-2 pt-1">
              <input
                type="number"
                min={5}
                max={1440}
                value={expiryMinutes}
                onChange={(e) => setExpiryMinutes(Number(e.target.value))}
                className="w-28 rounded-xs border border-hairline bg-surface px-2.5 py-1.5 text-xs text-ink tabular-nums focus:border-primary focus:outline-none"
              />
              <span className="text-[11px] text-ink-muted">minutes (hard max: 24 hours / 1440 min)</span>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="space-y-1">
              <label className="block text-xs font-semibold text-ink">
                Max Students <span className="font-normal text-ink-muted">(optional)</span>
              </label>
              <input
                type="number"
                min={1}
                max={500}
                placeholder="Unlimited until expiry"
                value={maxUsesInput}
                onChange={(e) => setMaxUsesInput(e.target.value)}
                className="w-full rounded-xs border border-hairline bg-surface px-3 py-2 text-xs text-ink placeholder:text-ink-faint tabular-nums focus:border-primary focus:outline-none"
              />
            </div>

            <div className="space-y-1">
              <label className="block text-xs font-semibold text-ink">
                Session Label <span className="font-normal text-ink-muted">(optional)</span>
              </label>
              <input
                type="text"
                maxLength={100}
                placeholder="e.g. Live Demo Batch"
                value={labelInput}
                onChange={(e) => setLabelInput(e.target.value)}
                className="w-full rounded-xs border border-hairline bg-surface px-3 py-2 text-xs text-ink placeholder:text-ink-faint focus:border-primary focus:outline-none"
              />
            </div>
          </div>

          <div className="flex items-center justify-end gap-2 pt-3 border-t border-hairline">
            {invite && (
              <button
                type="button"
                onClick={() => setShowSetup(false)}
                className="notion-btn-utility"
                disabled={creating}
              >
                Back to Active QR
              </button>
            )}
            <button
              type="submit"
              disabled={creating}
              className="notion-btn-primary disabled:opacity-50"
            >
              {creating ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
              ) : (
                <QrCode className="h-3.5 w-3.5 shrink-0" />
              )}
              <span>{creating ? "Generating..." : "Generate Onboarding QR"}</span>
            </button>
          </div>
        </form>
      ) : (
        <div className="space-y-4">
          {/* Status Badges */}
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full font-medium border tabular-nums ${
                  countdown.expired
                    ? "bg-red-50 dark:bg-red-950/30 border-red-200 dark:border-red-900 text-red-700 dark:text-red-300"
                    : invite.is_full
                    ? "bg-amber-50 dark:bg-amber-950/30 border-amber-200 dark:border-amber-900 text-amber-700 dark:text-amber-300"
                    : "bg-emerald-50 dark:bg-emerald-950/30 border-emerald-200 dark:border-emerald-900 text-emerald-700 dark:text-emerald-300"
                }`}
              >
                <Clock className="h-3.5 w-3.5 shrink-0" />
                <span>
                  {countdown.expired
                    ? "Expired"
                    : invite.is_full
                    ? "Limit Reached"
                    : `Expires in ${countdown.text}`}
                </span>
              </span>
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-canvas-soft border border-hairline text-ink font-medium tabular-nums">
                <Users className="h-3.5 w-3.5 text-primary shrink-0" />
                <span>
                  {invite.use_count}
                  {invite.max_uses ? ` / ${invite.max_uses}` : ""} joined
                </span>
              </span>
            </div>
            <button
              type="button"
              onClick={() => fetchActiveInvite(true)}
              className="p-1.5 rounded-md border border-hairline bg-surface text-ink-muted hover:text-ink transition-colors cursor-pointer"
              title="Refresh count"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
          </div>

          {/* QR Display */}
          <div className="flex flex-col sm:flex-row items-center gap-4 rounded-lg border border-hairline bg-canvas-soft/60 p-4">
            <div
              ref={qrContainerRef}
              className="bg-white p-3 rounded-lg border border-hairline shadow-sm shrink-0"
            >
              <QRCodeSVG value={invite.join_url} size={168} level="M" includeMargin />
            </div>
            <div className="min-w-0 flex-1 space-y-2.5 w-full">
              <div>
                <p className="text-xs font-semibold text-ink truncate">
                  {invite.batch_name || batchName}
                </p>
                <p className="text-[11px] text-ink-muted truncate">
                  {[invite.institute_name || instituteName, invite.branch_name || branchName]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              </div>
              <div className="rounded-md bg-surface border border-hairline px-2.5 py-1.5 text-[11px] font-mono text-ink-secondary break-all">
                {invite.join_url}
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => setProjectorMode(true)}
                  className="notion-btn-primary text-xs py-1.5 px-3"
                >
                  <Maximize2 className="h-3.5 w-3.5 shrink-0" />
                  <span>Projector Mode</span>
                </button>
                <button
                  type="button"
                  onClick={handleDownloadPng}
                  className="notion-btn-utility text-xs py-1.5 px-2.5"
                  title="Download QR as PNG"
                >
                  <Download className="h-3.5 w-3.5 shrink-0" />
                  <span>PNG</span>
                </button>
              </div>
            </div>
          </div>

          {/* Share & Extend Controls */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => handleCopy(invite.join_url, "link")}
              className="notion-btn-utility text-xs flex-1 justify-center"
            >
              {copiedLink ? (
                <Check className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
              ) : (
                <Copy className="h-3.5 w-3.5 shrink-0" />
              )}
              <span>{copiedLink ? "Copied Link" : "Copy Link"}</span>
            </button>
            <button
              type="button"
              onClick={() => handleCopy(whatsappText, "whatsapp")}
              className="notion-btn-utility text-xs flex-1 justify-center"
            >
              {copiedWhatsapp ? (
                <Check className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
              ) : (
                <Share2 className="h-3.5 w-3.5 shrink-0" />
              )}
              <span>{copiedWhatsapp ? "Copied Msg" : "WhatsApp Msg"}</span>
            </button>
            <button
              type="button"
              onClick={() => handleExtend(15)}
              disabled={extending}
              className="notion-btn-utility text-xs justify-center disabled:opacity-50"
            >
              {extending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
              ) : (
                <Plus className="h-3.5 w-3.5 shrink-0" />
              )}
              <span>+15 min</span>
            </button>
          </div>

          {/* Live Recent Joins Feed */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[11px] font-medium text-ink-muted">
              <span>Live Joins Feed</span>
              {isPollActive && (
                <span className="inline-flex items-center gap-1.5 text-emerald-600 dark:text-emerald-400">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
                  Listening
                </span>
              )}
            </div>
            <div className="rounded-lg border border-hairline bg-surface max-h-36 overflow-y-auto divide-y divide-hairline">
              {recentStudents.length === 0 ? (
                <div className="px-3 py-4 text-center text-[11px] text-ink-muted">
                  Waiting for students to scan and register...
                </div>
              ) : (
                recentStudents.map((stu) => (
                  <div
                    key={stu.id}
                    className="flex items-center justify-between gap-2 px-3 py-2 text-xs"
                  >
                    <span className="font-medium text-ink truncate">{stu.full_name}</span>
                    <span className="font-mono text-[11px] text-ink-secondary bg-canvas-soft border border-hairline px-2 py-0.5 rounded-xs shrink-0">
                      {stu.roll_number}
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Footer Kill Switch */}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-hairline">
            <button
              type="button"
              onClick={() => setShowSetup(true)}
              className="notion-btn-utility text-xs"
            >
              Replace with New QR
            </button>
            {confirmRevoke ? (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setConfirmRevoke(false)}
                  className="notion-btn-utility text-xs"
                  disabled={revoking}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleRevoke}
                  disabled={revoking}
                  className="inline-flex items-center gap-1.5 rounded-md bg-red-600 hover:bg-red-700 text-white px-3 py-2 text-xs font-medium transition-colors cursor-pointer disabled:opacity-50"
                >
                  {revoking ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
                  ) : (
                    <Ban className="h-3.5 w-3.5 shrink-0" />
                  )}
                  <span>Confirm Revoke</span>
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setConfirmRevoke(true)}
                className="notion-btn-danger text-xs"
              >
                <Ban className="h-3.5 w-3.5 shrink-0" />
                <span>Revoke Link Now</span>
              </button>
            )}
          </div>
        </div>
      )}
    </ModalCard>
  );
}
