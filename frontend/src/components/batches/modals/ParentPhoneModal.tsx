"use client";

import React, { useEffect, useState } from "react";
import { Loader2, Phone, ShieldCheck, Trash2 } from "lucide-react";
import { FormInput, ModalCard } from "@/components/ui";

export interface ParentPhoneStudent {
  id: string;
  roll_number?: string;
  full_name?: string;
  student_name?: string;
  account_claimed?: boolean | number;
  student_id_num?: string;
  parent_phone?: string | null;
  parent_registered?: boolean;
}

interface ParentPhoneModalProps {
  isOpen: boolean;
  onClose: () => void;
  student: ParentPhoneStudent | null;
  onSubmit: (studentId: string, parentPhone: string) => Promise<boolean>;
  onDeleteStudent?: (studentId: string, studentName: string) => void;
}

export function ParentPhoneModal({ isOpen, onClose, student, onSubmit, onDeleteStudent }: ParentPhoneModalProps) {
  const [phone, setPhone] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const savedPhone = (student?.parent_phone || "").trim();

  useEffect(() => {
    if (isOpen) {
      setPhone(student?.parent_phone || "");
      setError(null);
      setSaving(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, student?.id]);

  const digits = phone.replace(/\D/g, "").slice(0, 10);
  const isDirty = digits !== savedPhone;
  const isClearing = digits.length === 0 && Boolean(savedPhone);

  const handleSave = async () => {
    if (!student || saving) return;
    if (digits.length > 0 && digits.length !== 10) {
      setError("Enter a 10-digit mobile number, or leave it blank to remove access.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const ok = await onSubmit(student.id, digits);
      if (!ok) {
        setError("Could not save this number. Please try again.");
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <ModalCard
      isOpen={isOpen}
      title="Student & Parent Details"
      onClose={onClose}
      disableClose={saving}
      preventBackdropClose={saving}
    >
      {student && (
        <div className="space-y-4">
          <div className="rounded-lg border border-hairline bg-canvas-soft p-3.5 space-y-2">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="font-mono text-xs font-semibold text-ink">{student.roll_number}</div>
                <div className="text-sm font-semibold text-ink truncate mt-0.5">
                  {student.full_name || student.student_name}
                </div>
              </div>
              <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-medium bg-surface border border-hairline text-ink-secondary shrink-0">
                <span className={`w-1.5 h-1.5 rounded-full ${student.account_claimed ? "bg-emerald-500" : "bg-ink-faint"}`} />
                {student.account_claimed ? "Claimed" : "Unclaimed"}
              </span>
            </div>
            {!student.account_claimed && student.student_id_num && (
              <div className="text-[11px] text-ink-muted">
                Claim ID: <span className="font-mono font-semibold text-ink">{student.student_id_num}</span>
              </div>
            )}
            <div className="text-[11px] text-ink-muted">
              {student.parent_registered
                ? "Parent portal active (parent has signed in)."
                : "Parent has not signed in to the portal yet."}
            </div>
          </div>

          <FormInput
            label="Parent Mobile Number"
            type="tel"
            inputMode="numeric"
            placeholder="10-digit mobile number"
            value={phone}
            maxLength={10}
            autoFocus={typeof window !== "undefined" && window.innerWidth >= 640}
            onChange={(e) => {
              setPhone(e.target.value.replace(/\D/g, "").slice(0, 10));
              setError(null);
            }}
          />

          <p className="flex gap-1.5 text-[11px] text-ink-muted leading-relaxed">
            <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-primary mt-0.5" />
            <span>
              The parent signs in at <code className="font-mono text-ink">/parent/login</code> using this
              student&apos;s roll number and this mobile number — no password is needed. Changing or clearing
              the number immediately revokes the previous parent&apos;s access.
            </span>
          </p>

          {error && <p className="text-xs text-red-600 dark:text-[#f28b82]">{error}</p>}

          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 pt-3 border-t border-hairline">
            {onDeleteStudent ? (
              <button
                type="button"
                disabled={saving}
                onClick={() => {
                  const name = student.full_name || student.student_name || "";
                  onClose();
                  onDeleteStudent(student.id, name);
                }}
                className="notion-btn-danger justify-center text-xs disabled:opacity-50"
              >
                <Trash2 className="h-3.5 w-3.5 shrink-0" />
                <span>Remove Student</span>
              </button>
            ) : (
              <div />
            )}
            <div className="grid grid-cols-2 sm:flex sm:items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                disabled={saving}
                className="notion-btn-utility justify-center"
              >
                Cancel
              </button>
            <button
              type="button"
              onClick={handleSave}
              disabled={!isDirty || saving}
              className="notion-btn-primary justify-center disabled:opacity-50"
            >
              {saving ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
              ) : (
                <Phone className="h-3.5 w-3.5 shrink-0" />
              )}
              <span>
                {saving
                  ? "Saving..."
                  : isClearing
                  ? "Remove Number"
                  : savedPhone
                  ? "Update Number"
                  : "Save Number"}
              </span>
            </button>
            </div>
          </div>
        </div>
      )}
    </ModalCard>
  );
}
