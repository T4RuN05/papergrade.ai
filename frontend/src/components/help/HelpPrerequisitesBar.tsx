"use client";

import React from "react";
import { UserCheck, MapPin, ShieldAlert } from "lucide-react";

export interface HelpPrerequisitesBarProps {
  who: string;
  where: string;
  rules: string;
}

/** Notion-style metadata bar summarizing audience, navigation path, and key rules. */
export function HelpPrerequisitesBar({ who, where, rules }: HelpPrerequisitesBarProps) {
  const items = [
    { icon: UserCheck, label: "Who this is for", value: who },
    { icon: MapPin, label: "Where to find it", value: where },
    { icon: ShieldAlert, label: "Important rules", value: rules },
  ];

  return (
    <div className="rounded-lg border border-hairline bg-surface overflow-hidden shadow-notion-card">
      <div className="grid grid-cols-1 sm:grid-cols-3 divide-y sm:divide-y-0 sm:divide-x divide-hairline">
        {items.map((item) => {
          const Icon = item.icon;
          return (
            <div key={item.label} className="p-3.5 sm:p-4 space-y-1">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                <Icon className="h-3.5 w-3.5 text-primary shrink-0" />
                <span>{item.label}</span>
              </div>
              <p className="text-xs text-ink-secondary leading-relaxed">{item.value}</p>
            </div>
          );
        })}
      </div>
    </div>
  );
}
