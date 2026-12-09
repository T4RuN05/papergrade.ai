"use client";

import React, { useEffect, useState } from "react";
import { Loader2, Trash2 } from "lucide-react";
import { FormInput, ModalCard } from "@/components/ui";

export interface EditableBatch {
  id: string;
  name: string;
  academic_year?: string;
}

interface BatchEditModalProps {
  isOpen: boolean;
  batch: EditableBatch | null;
  onClose: () => void;
  onSave: (batchId: string, data: { name: string; academic_year: string }) => Promise<void>;
  onDelete: (batchId: string, batchName: string) => void;
}

export function BatchEditModal({ isOpen, batch, onClose, onSave, onDelete }: BatchEditModalProps) {
  const [name, setName] = useState("");
  const [year, setYear] = useState("2026");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (isOpen && batch) {
      setName(batch.name || "");
      setYear(batch.academic_year || "2026");
      setSaving(false);
    }
  }, [isOpen, batch]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!batch || !name.trim() || saving) return;
    setSaving(true);
    try {
      await onSave(batch.id, { name: name.trim(), academic_year: year.trim() || "2026" });
      onClose();
    } finally {
      setSaving(false);
    }
  };

  return (
    <ModalCard
      isOpen={isOpen}
      onClose={onClose}
      title="Edit Batch"
      disableClose={saving}
      preventBackdropClose={saving}
    >
      {batch && (
        <form onSubmit={handleSubmit} className="space-y-4">
          <FormInput
            label="Batch Name"
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g., CET - 1"
          />
          <FormInput
            label="Academic Year"
            required
            value={year}
            onChange={(e) => setYear(e.target.value)}
            placeholder="e.g., 2026"
          />

          <div className="pt-3 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 border-t border-hairline">
            <button
              type="button"
              disabled={saving}
              onClick={() => {
                onClose();
                onDelete(batch.id, batch.name);
              }}
              className="notion-btn-danger justify-center text-xs disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5 shrink-0" />
              <span>Delete Batch</span>
            </button>
            <div className="grid grid-cols-2 sm:flex sm:items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                disabled={saving}
                className="notion-btn-utility justify-center disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving || !name.trim()}
                className="notion-btn-primary justify-center disabled:opacity-50"
              >
                {saving && <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />}
                <span>Save Changes</span>
              </button>
            </div>
          </div>
        </form>
      )}
    </ModalCard>
  );
}
