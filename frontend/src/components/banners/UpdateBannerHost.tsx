"use client";

import React, { useEffect, useState } from "react";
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
  const { banners, current, dismiss, refresh } = useBanners();
  const { toast } = useToast();
  const router = useRouter();

  const [editOpen, setEditOpen] = useState(false);
  const [phoneDraft, setPhoneDraft] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (current?.kind === "PARENT_PHONE_PENDING" || current?.kind === "PARENT_PHONE_MISSING") {
      setPhoneDraft(current.phone || "");
    }
  }, [current?.id, current?.kind, current?.phone]);

  if (currentUser?.role !== "STUDENT" || !current) return null;

  const sourceIcon =
    current.source === "STATE" ? (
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
        <div className="pointer-events-auto w-full max-w-[760px] overflow-hidden rounded-xl border border-hairline bg-canvas shadow-lg shadow-black/5">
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
                  <button
                    type="button"
                    className="px-1 text-[11px] font-medium text-ink-muted hover:text-ink"
                    onClick={() => dismiss(current)}
                  >
                    Not now
                  </button>
                )}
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
