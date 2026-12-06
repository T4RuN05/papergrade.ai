"use client";

import React, { useState } from "react";
import { AlertCircle, CheckCircle2, FileSpreadsheet, Loader2 } from "lucide-react";
import { ModalCard } from "@/components/ui";

interface ParentPhoneImportModalProps {
  isOpen: boolean;
  onClose: () => void;
  batchName?: string;
  onSubmit: (file: File) => Promise<any>;
}

export function ParentPhoneImportModal({ isOpen, onClose, batchName, onSubmit }: ParentPhoneImportModalProps) {
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<any>(null);
  const [isUploading, setIsUploading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file || isUploading) return;
    setIsUploading(true);
    try {
      const stats = await onSubmit(file);
      setResult(stats);
    } finally {
      setIsUploading(false);
    }
  };

  const handleClose = () => {
    setFile(null);
    setResult(null);
    setIsUploading(false);
    onClose();
  };

  const skippedRows = result
    ? [
        ...(result.not_found || []).map((r: any) => ({ roll: r.roll_number, reason: r.reason })),
        ...(result.duplicate_rolls || []).map((r: any) => ({ roll: r.roll_number, reason: r.reason })),
        ...(result.invalid || []).map((r: any) => ({ roll: r.roll_number, reason: r.reason })),
      ]
    : [];

  return (
    <ModalCard
      isOpen={isOpen}
      title={`Update Parent Phones (${batchName || "Batch"})`}
      onClose={handleClose}
      disableClose={isUploading}
      preventBackdropClose={isUploading}
    >
      {result ? (
        <div className="space-y-4">
          <div className="text-center space-y-2">
            <div className="h-11 w-11 rounded-lg bg-canvas-soft border border-hairline text-emerald-600 flex items-center justify-center mx-auto">
              <CheckCircle2 className="h-5 w-5" />
            </div>
            <h4 className="text-sm font-semibold text-ink">Parent Numbers Updated</h4>
            <p className="text-xs text-ink-muted">
              Saved{" "}
              <span className="font-semibold text-ink tabular-nums">{result.updated_count || 0}</span>{" "}
              number(s) on existing students.
              {result.unchanged_count > 0 && (
                <>
                  {" "}
                  <span className="tabular-nums">{result.unchanged_count}</span> already had that number.
                </>
              )}
            </p>
          </div>

          {skippedRows.length > 0 && (
            <div className="rounded-lg border border-hairline bg-canvas-soft p-3 space-y-1.5">
              <div className="text-xs font-semibold text-ink flex items-center gap-1.5">
                <AlertCircle className="h-3.5 w-3.5 text-amber-500 shrink-0" />
                <span>{skippedRows.length} row(s) not applied</span>
              </div>
              <ul className="text-[11px] text-ink-muted space-y-1 max-h-40 overflow-y-auto">
                {skippedRows.slice(0, 12).map((row: any, idx: number) => (
                  <li key={`${row.roll}-${idx}`} className="flex gap-1.5">
                    <span className="font-mono font-medium text-ink shrink-0">{row.roll}</span>
                    <span className="truncate">— {row.reason}</span>
                  </li>
                ))}
              </ul>
              {skippedRows.length > 12 && (
                <p className="text-[11px] text-ink-faint">and {skippedRows.length - 12} more…</p>
              )}
            </div>
          )}

          <button
            type="button"
            onClick={handleClose}
            className="notion-btn-primary w-full sm:w-auto justify-center sm:ml-auto flex"
          >
            Done
          </button>
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          <p className="text-xs text-ink-muted leading-relaxed">
            Upload an Excel spreadsheet (<code className="font-mono text-ink">.xlsx</code>) with a{" "}
            <span className="font-semibold text-ink">Roll Number</span> column and a{" "}
            <span className="font-semibold text-ink">Parent Phone</span> (or{" "}
            <span className="font-semibold text-ink">Guardian Mobile</span>) column. Only students already on
            this roster are updated; blank cells are ignored.
          </p>
          <div className="border border-dashed border-hairline rounded-lg p-6 text-center hover:border-primary transition-colors cursor-pointer bg-canvas-soft">
            <input
              type="file"
              accept=".xlsx,.xls"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
              className="hidden"
              id="parent-phone-excel-input"
            />
            <label htmlFor="parent-phone-excel-input" className="cursor-pointer space-y-2 block">
              <FileSpreadsheet className="h-7 w-7 text-primary mx-auto" />
              <div className="text-xs font-semibold text-ink">
                {file ? file.name : "Click to select Excel file"}
              </div>
              <div className="text-[11px] text-ink-muted">Supports .xlsx spreadsheets</div>
            </label>
          </div>
          <div className="grid grid-cols-2 sm:flex sm:justify-end gap-2 pt-3 border-t border-hairline">
            <button
              type="button"
              onClick={handleClose}
              disabled={isUploading}
              className="notion-btn-utility justify-center"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={!file || isUploading}
              className="notion-btn-primary justify-center disabled:opacity-50"
            >
              {isUploading ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
                  <span>Updating...</span>
                </>
              ) : (
                <span>Update Numbers</span>
              )}
            </button>
          </div>
        </form>
      )}
    </ModalCard>
  );
}
