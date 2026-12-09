"use client";

import React from "react";
import { ChevronRight } from "lucide-react";
import { StaffAvatar } from "./StaffAvatar";

export interface BranchManagerRowProps {
  manager: {
    id: string;
    full_name?: string;
    email?: string;
    is_active?: number;
    branch_id?: string;
    google_picture?: string | null;
    google_email?: string | null;
  };
  onEdit: (manager: any) => void;
  onDelete: (manager: any) => void;
}

export const BranchManagerRow: React.FC<BranchManagerRowProps> = ({ manager, onEdit }) => {
  const isActive = manager.is_active !== 0;

  return (
    <button
      type="button"
      onClick={() => onEdit(manager)}
      className="w-full text-left flex items-center justify-between gap-2 bg-surface p-2.5 rounded-md border border-hairline hover:border-primary/40 hover:bg-canvas-soft/40 transition-colors text-xs min-w-0 cursor-pointer"
    >
      <div className="flex items-center gap-2.5 min-w-0">
        <StaffAvatar
          name={manager.full_name}
          pictureUrl={manager.google_picture}
          fallback="M"
          size="sm"
        />
        <div className="min-w-0">
          <div className="font-semibold text-ink truncate">{manager.full_name}</div>
          <div className="text-[11px] text-ink-muted truncate">{manager.email}</div>
        </div>
      </div>

      <div className="flex items-center gap-1.5 shrink-0">
        <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-xs bg-canvas-soft border border-hairline text-[11px] font-medium text-ink-secondary">
          <span
            className={`w-1.5 h-1.5 rounded-full shrink-0 ${
              isActive ? "bg-emerald-500" : "bg-amber-500"
            }`}
          />
          <span className="hidden sm:inline">{isActive ? "Active" : "Inactive"}</span>
        </span>
        <ChevronRight className="h-3.5 w-3.5 text-ink-faint shrink-0" />
      </div>
    </button>
  );
};
