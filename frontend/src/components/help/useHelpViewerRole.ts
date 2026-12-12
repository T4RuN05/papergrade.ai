"use client";

import { useEffect, useState } from "react";
import { getAuthToken, getStoredUser, getStoredUserPayload } from "@/lib/api";
import { useTenant } from "@/lib/TenantContext";

/** Resolve the signed-in user's role after client mount without SSR hydration mismatch. */
export function useHelpViewerRole() {
  const { currentUser, isMounted } = useTenant();
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  const ready = mounted && isMounted;
  if (!ready) {
    return { ready: false as const, userRole: null as string | null };
  }

  const hasToken = Boolean(getAuthToken());
  if (!hasToken) {
    return { ready: true as const, userRole: null as string | null };
  }

  const stored = currentUser || getStoredUser() || getStoredUserPayload();
  const userRole = typeof stored?.role === "string" ? stored.role : null;
  return { ready: true as const, userRole };
}
