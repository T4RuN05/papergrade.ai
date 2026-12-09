"use client";

import React, { useState, useEffect } from "react";
import { AlertCircle, Loader2, Trash2 } from "lucide-react";
import { ModalCard, FormInput } from "@/components/ui";

export interface EditBranchModalProps {
  isOpen: boolean;
  branch: {
    id: string;
    institute_id: string;
    name: string;
    code: string;
    city: string;
  } | null;
  onClose: () => void;
  onSubmit: (
    branchId: string,
    data: { name: string; code: string; city: string }
  ) => Promise<void>;
  onDelete?: (branch: {
    id: string;
    institute_id: string;
    name: string;
    code: string;
    city: string;
  }) => void;
  isSubmitting: boolean;
  error?: string | null;
}

export const EditBranchModal: React.FC<EditBranchModalProps> = ({
  isOpen,
  branch,
  onClose,
  onSubmit,
  onDelete,
  isSubmitting,
  error,
}) => {
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [city, setCity] = useState("");

  useEffect(() => {
    if (branch) {
      setName(branch.name || "");
      setCode(branch.code || "");
      setCity(branch.city || "");
    }
  }, [branch]);

  if (!branch) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !code.trim() || !city.trim()) return;
    await onSubmit(branch.id, {
      name: name.trim(),
      code: code.trim().toUpperCase(),
      city: city.trim(),
    });
  };

  return (
    <ModalCard isOpen={isOpen} onClose={onClose} title="Edit Branch / Centre">
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && (
          <div className="flex items-start gap-2 rounded-md bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-900/50 p-2.5 text-xs text-red-700 dark:text-red-300">
            <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        <FormInput
          label="Branch / Centre Name"
          required
          placeholder="e.g. Kota Main Campus / South Ex Centre"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />

        <FormInput
          label="Branch Code"
          required
          placeholder="e.g. BVI / KOTA-MAIN"
          value={code}
          onChange={(e) => setCode(e.target.value.toUpperCase())}
        />

        <FormInput
          label="City"
          required
          placeholder="e.g. Mumbai / Kota / New Delhi"
          value={city}
          onChange={(e) => setCity(e.target.value)}
        />

        <div className="pt-3 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 border-t border-hairline">
          {onDelete ? (
            <button
              type="button"
              onClick={() => {
                onClose();
                onDelete(branch);
              }}
              disabled={isSubmitting}
              className="notion-btn-danger justify-center text-xs disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5 shrink-0" />
              <span>Delete Branch</span>
            </button>
          ) : (
            <div />
          )}
          <div className="grid grid-cols-2 sm:flex sm:items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              disabled={isSubmitting}
              className="notion-btn-utility justify-center disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="notion-btn-primary justify-center disabled:opacity-50"
            >
              {isSubmitting && <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />}
              <span>Save Changes</span>
            </button>
          </div>
        </div>
      </form>
    </ModalCard>
  );
};
