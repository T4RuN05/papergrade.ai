"use client";

import React from "react";
import { Loader2, Trash2 } from "lucide-react";
import { ModalCard } from "@/components/ui";

export interface DeleteManagerModalProps {
  isOpen: boolean;
  manager: {
    id: string;
    full_name?: string;
    email?: string;
    role?: string;
  } | null;
  onClose: () => void;
  onConfirmDelete: (managerId: string) => Promise<void>;
  isDeleting: boolean;
}

export const DeleteManagerModal: React.FC<DeleteManagerModalProps> = ({
  isOpen,
  manager,
  onClose,
  onConfirmDelete,
  isDeleting,
}) => {
  if (!manager) return null;
  const isDirector = manager.role === "INSTITUTE_DIRECTOR";
  const roleLabel = isDirector ? "Institute Director" : "Branch Manager";
  const roleNoun = isDirector ? "director" : "manager";
  const scopeLabel = isDirector ? "institute" : "branch";

  return (
    <ModalCard isOpen={isOpen} onClose={onClose} title={`Remove ${roleLabel}`}>
      <div className="space-y-4">
        <p className="text-xs text-ink-muted leading-relaxed">
          Are you sure you want to remove credentials for{" "}
          <strong className="text-ink">{manager.full_name || manager.email}</strong> (
          <span className="font-mono text-ink">{manager.email}</span>)?
        </p>
        <div className="rounded-md bg-canvas-soft border border-hairline p-3 text-xs text-ink-secondary leading-relaxed">
          This action immediately revokes login access for this {roleNoun}. Any batches and exams under the {scopeLabel} remain safe.
        </div>

        <div className="pt-3 grid grid-cols-2 sm:flex sm:items-center sm:justify-end gap-2 border-t border-hairline">
          <button
            type="button"
            onClick={onClose}
            disabled={isDeleting}
            className="notion-btn-utility justify-center disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => onConfirmDelete(manager.id)}
            disabled={isDeleting}
            className="notion-btn-danger justify-center disabled:opacity-50"
          >
            {isDeleting ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
                <span>Removing...</span>
              </>
            ) : (
              <>
                <Trash2 className="h-3.5 w-3.5 shrink-0" />
                <span>Remove {isDirector ? "Director" : "Manager"}</span>
              </>
            )}
          </button>
        </div>
      </div>
    </ModalCard>
  );
};
