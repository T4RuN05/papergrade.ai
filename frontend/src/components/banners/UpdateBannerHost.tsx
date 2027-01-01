"use client";

import React, { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, BellRing, Megaphone, Pencil, ShieldCheck, X } from "lucide-react";
import {
  ButtonPrimary,
  ButtonUtility,
  FormInput,
  ModalCard,
} from "@/components/ui";
import { useBanners, type AppBanner, type BannerAction } from "@/lib/BannerContext";
import { useTenant } from "@/lib/TenantContext";
import { useToast } from "@/lib/ToastContext";
import { api, parseErrorDetail } from "@/lib/api";

export function UpdateBannerHost() {
  const { currentUser } = useTenant();
  const { banners, current, dismiss, recordClick, refresh } = useBanners();
  const { toast } = useToast();
  const router = useRouter();

  const [editOpen, setEditOpen] = useState(false);
  const [phoneDraft, setPhoneDraft] = useState("");
  const [saving, setSaving] = useState(false);

  // Swipe-to-dismiss, touch only. A short tap never dismisses; a horizontal
  // drag past SWIPE_DISMISS_PX on either side does. Vertical drags stay scroll.
  const SWIPE_DISMISS_PX = 88;
  const [dragX, setDragX] = useState(0);
  const [dragging, setDragging] = useState(false);
  const dragRef = useRef({ active: false, startX: 0, startY: 0, dx: 0, horizontal: false });

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.pointerType !== "touch") return;
    const target = e.target as HTMLElement | null;
    if (target?.closest("button, a, input, select, textarea")) return;
    dragRef.current = { active: true, startX: e.clientX, startY: e.clientY, dx: 0, horizontal: false };
    setDragging(true);
  };

  const onPointerMove = (e: React.PointerEvent) => {
    const drag = dragRef.current;
    if (!drag.active) return;
    const dx = e.clientX - drag.startX;
    const dy = e.clientY - drag.startY;
    if (!drag.horizontal) {
      if (Math.abs(dy) > Math.abs(dx)) {
        if (Math.abs(dy) > 8) {
          drag.active = false;
          drag.dx = 0;
          setDragging(false);
          setDragX(0);
        }
        return;
      }
      if (Math.abs(dx) < 8) return;
      drag.horizontal = true;
      try {
        e.currentTarget.setPointerCapture(e.pointerId);
      } catch {
        /* capture is best-effort */
      }
    }
    drag.dx = dx;
    setDragX(dx);
  };

  const endDrag = () => {
    const drag = dragRef.current;
    if (!drag.active) return;
    drag.active = false;
    setDragging(false);
    setDragX(0);
    if (current && drag.horizontal && Math.abs(drag.dx) >= SWIPE_DISMISS_PX) {
      dismiss(current);
    }
    drag.horizontal = false;
    drag.dx = 0;
  };

  useEffect(() => {
    dragRef.current = { active: false, startX: 0, startY: 0, dx: 0, horizontal: false };
    setDragging(false);
    setDragX(0);
    if (
      current?.action_type === "EDIT_PARENT_PHONE" ||
      current?.kind === "PARENT_PHONE_PENDING" ||
      current?.kind === "PARENT_PHONE_MISSING"
    ) {
      setPhoneDraft(current.phone || "");
    }
  }, [current?.id, current?.action_type, current?.kind, current?.phone]);

  if (currentUser?.role !== "STUDENT" || !current) return null;

  const sourceIcon =
    current.action_type === "EDIT_PARENT_PHONE" ? (
      <ShieldCheck className="h-4 w-4" />
    ) : current.source === "CAMPAIGN" ? (
      <Megaphone className="h-4 w-4" />
    ) : (
      <BellRing className="h-4 w-4" />
    );

  const handleAction = (action: BannerAction) => {
    if (action.kind === "dismiss") {
      dismiss(current);
      return;
    }
    recordClick(current);
    if (action.kind === "edit_parent_phone") {
      setEditOpen(true);
      return;
    }
    if (action.kind === "link" && action.url) {
      router.push(action.url);
    }
  };

  const savePhone = async () => {
    const clean = phoneDraft.replace(/\D/g, "").slice(-10);
    if (clean.length !== 10) {
      toast.error("Enter a valid 10-digit mobile number.", { title: "Invalid number" });
      return;
    }
    setSaving(true);
    try {
      const res = await api.updateMyParentPhone(clean);
      setEditOpen(false);
      toast.success(
        res?.changed
          ? "Parent number updated. Ask your parent to sign in with your roll number."
          : "This number is already on file.",
        { title: "Parent number saved" }
      );
      window.dispatchEvent(new Event("pg:parent-phone-updated"));
      await refresh(true);
    } catch (err: any) {
      toast.error(parseErrorDetail(err, "Could not update the parent number."), {
        title: "Update failed",
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <div className="pointer-events-none fixed inset-x-0 top-[72px] z-40 flex justify-center px-3">
        <div className="relative w-full max-w-[760px]">
          {/* Decorative stack: one layer per queued banner behind the front card. */}
          <div
            aria-hidden
            className="absolute inset-x-0 top-0 h-full rounded-xl border border-hairline bg-ink/10 transition-all duration-300 ease-out"
            style={{
              transform:
                banners.length > 2 ? "translateY(16px) scale(0.94)" : "translateY(0px) scale(1)",
              opacity: banners.length > 2 ? 0.9 : 0,
            }}
          />
          <div
            aria-hidden
            className="absolute inset-x-0 top-0 h-full rounded-xl border border-hairline bg-ink/10 transition-all duration-300 ease-out"
            style={{
              transform:
                banners.length > 1 ? "translateY(8px) scale(0.97)" : "translateY(0px) scale(1)",
              opacity: banners.length > 1 ? 1 : 0,
            }}
          />
          <div key={current.id} className="banner-pop relative z-10">
        <div
          className="pointer-events-auto w-full overflow-hidden rounded-xl border border-hairline bg-canvas shadow-lg shadow-black/5"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
          style={{
            transform: dragX ? `translateX(${dragX}px)` : "translateX(0px)",
            opacity: dragX ? Math.max(0.4, 1 - Math.abs(dragX) / 320) : 1,
            transition: dragging ? "none" : "transform 180ms ease, opacity 180ms ease",
            touchAction: "pan-y",
          }}
        >
          <div className="flex items-start gap-3 p-3.5 sm:p-4">
            <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-hairline bg-canvas-soft text-primary">
              {sourceIcon}
            </div>

            <div className="min-w-0 flex-1">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <h3 className="truncate text-sm font-semibold tracking-[-0.005em] text-ink">
                    {current.title}
                  </h3>
                  <p className="mt-0.5 text-xs leading-relaxed text-ink-muted">
                    {current.message}
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  {banners.length > 1 && (
                    <span className="rounded-full border border-hairline px-2 py-0.5 text-[10px] font-medium text-ink-muted">
                      1 of {banners.length}
                    </span>
                  )}
                  {current.dismissible && (
                    <button
                      type="button"
                      aria-label="Dismiss banner"
                      className="rounded-md p-1 text-ink-muted transition-colors hover:bg-canvas-soft hover:text-ink"
                      onClick={() => dismiss(current)}
                    >
                      <X className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>

              <div className="mt-2.5 flex flex-wrap items-center gap-2">
                {current.actions
                  .filter((a) => a.kind !== "dismiss")
                  .map((action) => {
                    if (action.kind === "edit_parent_phone") {
                      return (
                        <ButtonUtility key={action.id} onClick={() => handleAction(action)}>
                          <Pencil className="h-3.5 w-3.5" />
                          {action.label}
                        </ButtonUtility>
                      );
                    }
                    return (
                      <ButtonPrimary
                        key={action.id}
                        onClick={() => handleAction(action)}
                        className="!h-8 !px-3 text-xs"
                      >
                        {action.label}
                        <ArrowRight className="h-3.5 w-3.5" />
                      </ButtonPrimary>
                    );
                  })}
                  {current.actions.some((a) => a.kind === "dismiss") && (
                    <>
                      <button
                        type="button"
                        className="hidden sm:inline-flex px-1 text-[11px] font-medium text-ink-muted hover:text-ink"
                        onClick={() => dismiss(current)}
                      >
                        {current.dismiss_policy === "PER_SESSION" ? "Not now" : "Dismiss"}
                      </button>
                      <span className="inline sm:hidden text-[11px] text-ink-muted">
                        Swipe to dismiss
                      </span>
                    </>
                  )}
              </div>
            </div>
          </div>
        </div>
          </div>
        </div>
      </div>

      <ModalCard
        isOpen={editOpen}
        onClose={() => setEditOpen(false)}
        title="Edit parent mobile number"
        maxWidth="max-w-md"
      >
        <div className="space-y-4 text-xs">
          <p className="leading-relaxed text-ink-muted">
            This is the number your parent uses with your roll number on the Parent
            Portal. If it is wrong, correct it here — the old parent link is removed
            immediately.
          </p>
          <FormInput
            label="Parent mobile number"
            value={phoneDraft}
            inputMode="numeric"
            placeholder="10-digit mobile number"
            maxLength={14}
            onChange={(e) => setPhoneDraft(e.target.value)}
          />
          <div className="flex items-center justify-between gap-2">
            <button
              type="button"
              className="text-[11px] font-medium text-primary hover:underline"
              onClick={() => {
                setEditOpen(false);
                router.push("/help/parent/parent-sign-in-and-linking");
              }}
            >
              Parent onboarding guide
            </button>
            <div className="flex items-center gap-2">
              <ButtonUtility onClick={() => setEditOpen(false)}>Cancel</ButtonUtility>
              <ButtonPrimary onClick={savePhone} disabled={saving}>
                {saving ? "Saving…" : "Save number"}
              </ButtonPrimary>
            </div>
          </div>
        </div>
      </ModalCard>
    </>
  );
}
