"use client";

import React, { useState, useEffect } from "react";
import { AlertCircle, Trash2, Loader2 } from "lucide-react";
import { ModalCard } from "@/components/ui";

export interface DeleteBranchModalProps {
  isOpen: boolean;
  branch: {
    id: string;
    name: string;
    code: string;
    city: string;
  } | null;
  onClose: () => void;
  onConfirmDelete: (branchId: string) => Promise<void>;
  isDeleting: boolean;
  error?: string | null;
}

export const DeleteBranchModal: React.FC<DeleteBranchModalProps> = ({
  isOpen,
  branch,
  onClose,
  onConfirmDelete,
  isDeleting,
  error,
}) => {
  const [confirmCode, setConfirmCode] = useState("");

  useEffect(() => {
    if (!isOpen) setConfirmCode("");
  }, [isOpen]);

  if (!branch) return null;

  const isConfirmed =
    confirmCode.trim().toUpperCase() === branch.code.trim().toUpperCase();

  const handleConfirm = async () => {
    if (!isConfirmed || isDeleting) return;
    await onConfirmDelete(branch.id);
    setConfirmCode("");
  };

  return (
    <ModalCard
      isOpen={isOpen}
      onClose={() => !isDeleting && onClose()}
      title={`Delete Branch: ${branch.name}`}
      maxWidth="max-w-lg"
      preventBackdropClose={isDeleting}
      disableClose={isDeleting}
    >
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-hairline">
          <span className="text-xs text-ink-muted">
            Cascade deletion for code:{" "}
            <strong className="font-mono text-ink">{branch.code}</strong>
          </span>
          <span className="notion-eyebrow text-red-600 dark:text-red-400">
            High Risk Operation
          </span>
        </div>

        <div className="rounded-lg border border-red-200 dark:border-red-900/50 bg-canvas-soft p-4 space-y-2.5">
          <div className="flex items-start gap-2.5">
            <AlertCircle className="h-4 w-4 text-red-600 dark:text-red-400 shrink-0 mt-0.5" />
            <div className="space-y-1">
              <h4 className="text-xs font-semibold text-ink">
                Permanent Irreversible Action
              </h4>
              <p className="text-xs text-ink-secondary leading-relaxed">
                Deleting <strong>{branch.name}</strong> ({branch.city}) permanently removes everything scoped to this branch:
              </p>
            </div>
          </div>

          <ul className="text-xs text-ink-secondary list-disc list-inside space-y-1 pl-6">
            <li>All academic batches and student rosters in this branch</li>
            <li>All branch manager and student user accounts</li>
            <li>All exams, question papers, rubrics, and submissions</li>
            <li>All AI evaluation scores, revaluations, and R2 PDFs</li>
          </ul>
        </div>

        {error && (
          <div className="p-3 bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-900/50 rounded-md text-xs text-red-700 dark:text-red-300 flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="space-y-2 pt-1">
          <label className="text-xs font-semibold text-ink block">
            Type the branch code{" "}
            <span className="font-mono px-1.5 py-0.5 rounded-xs bg-canvas-soft border border-hairline font-semibold text-red-600 dark:text-red-400">
              {branch.code}
            </span>{" "}
            to confirm:
          </label>
          <input
            type="text"
            value={confirmCode}
            onChange={(e) => setConfirmCode(e.target.value)}
            placeholder={`Type "${branch.code}" to confirm`}
            disabled={isDeleting}
            className="w-full text-xs font-mono px-3 py-2 rounded-xs border border-[#dddddd] dark:border-[#333333] bg-surface text-ink focus:outline-none focus:border-red-500"
            autoFocus
          />
        </div>

        <div className="grid grid-cols-2 sm:flex sm:items-center sm:justify-end gap-2 pt-3 border-t border-hairline">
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
            onClick={handleConfirm}
            disabled={isDeleting || !isConfirmed}
            className="notion-btn-danger justify-center disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {isDeleting ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
                <span>Deleting...</span>
              </>
            ) : (
              <>
                <Trash2 className="h-3.5 w-3.5 shrink-0" />
                <span>Delete Branch</span>
              </>
            )}
          </button>
        </div>
      </div>
    </ModalCard>
  );
};
