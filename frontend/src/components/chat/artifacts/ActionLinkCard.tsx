"use client";

import React from "react";
import Link from "next/link";
import { ArrowUpRight, Lock } from "lucide-react";
import { isAllowedRoute, type ActionData } from "./types";

export default function ActionLinkCard({
  data,
  onNavigate,
}: {
  data: ActionData;
  onNavigate?: (href: string) => void;
}) {
  const actions = data.actions.filter((action) => isAllowedRoute(action.href));
  if (actions.length === 0) return null;

  return (
    <ul className="space-y-1">
      {actions.map((action, index) => {
        const disabled = Boolean(action.disabled_reason);
        const content = (
          <div
            className={`flex items-start gap-2 rounded-sm border px-2 py-1.5 ${
              action.tone === "warning"
                ? "border-[#B7791F]/30 dark:border-[#F6AD55]/30"
                : "border-black/[0.07] dark:border-white/[0.08]"
            } ${disabled ? "opacity-55" : "hover:bg-black/[0.02] dark:hover:bg-white/[0.04]"}`}
          >
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1 text-[11px] font-medium">
                {disabled ? <Lock className="h-3 w-3 shrink-0" /> : null}
                <span className="truncate">{action.label}</span>
              </div>
              {action.description ? (
                <div className="mt-0.5 truncate text-[9.5px] text-[#787774] dark:text-[#9B9A97]">
                  {action.description}
                </div>
              ) : null}
              {disabled ? (
                <div className="mt-0.5 inline-flex rounded-sm bg-[#B7791F]/10 px-1 py-0.5 text-[9px] text-[#B7791F] dark:bg-[#F6AD55]/10 dark:text-[#F6AD55]">
                  {action.disabled_reason}
                </div>
              ) : null}
            </div>
            {disabled ? null : (
              <ArrowUpRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#9B9A97]" aria-hidden="true" />
            )}
          </div>
        );

        return (
          <li key={`${action.href}-${index}`}>
            {disabled ? (
              <span aria-disabled="true" className="block cursor-not-allowed">
                {content}
              </span>
            ) : (
              <Link href={action.href} onClick={() => onNavigate?.(action.href)} className="block">
                {content}
              </Link>
            )}
          </li>
        );
      })}
    </ul>
  );
}
