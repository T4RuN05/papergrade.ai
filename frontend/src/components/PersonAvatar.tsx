"use client";

import React from "react";

interface PersonAvatarProps {
  name?: string | null;
  src?: string | null;
  size?: number;
  className?: string;
}

/**
 * Shared identity avatar: the linked Google profile photo when available,
 * otherwise the initial-letter placeholder used across the app.
 */
export function PersonAvatar({ name, src, size = 32, className = "" }: PersonAvatarProps) {
  const initial = (name || "").trim().charAt(0).toUpperCase() || "U";
  return (
    <span
      style={{ width: size, height: size }}
      className={`inline-flex items-center justify-center rounded-full overflow-hidden border border-hairline bg-canvas-soft text-ink font-semibold select-none shrink-0 ${className}`}
      aria-hidden={src ? undefined : true}
    >
      {src ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt={name || "Avatar"} className="h-full w-full object-cover" />
      ) : (
        <span style={{ fontSize: Math.max(10, Math.round(size * 0.4)) }}>{initial}</span>
      )}
    </span>
  );
}
