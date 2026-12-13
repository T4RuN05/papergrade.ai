"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { api } from "@/lib/api";
import { useTenant } from "@/lib/TenantContext";

export interface BannerAction {
  id: string;
  label: string;
  kind: "link" | "edit_parent_phone" | "dismiss" | string;
  url?: string;
}

export interface AppBanner {
  id: string;
  source: "STATE" | "CAMPAIGN" | "NOTIFICATION" | string;
  kind: string;
  priority: number;
  title: string;
  message: string;
  phone?: string | null;
  link_url?: string | null;
  image_url?: string | null;
  actions: BannerAction[];
  dismissible: boolean;
  created_at: string;
}

interface BannerContextValue {
  banners: AppBanner[];
  current: AppBanner | null;
  loading: boolean;
  dismiss: (banner: AppBanner) => Promise<void>;
  refresh: (force?: boolean) => Promise<void>;
}

const BannerContext = createContext<BannerContextValue | undefined>(undefined);

// Module-scoped on purpose: this survives Next.js client-side navigation but
// resets on a real document load (open, refresh, new tab). State banner
// dismissals are additionally persisted in localStorage with a 24h cooldown
// so swiping or clicking "Not now" survives page refreshes.
let launchState: { userId: string | null; loaded: boolean } = {
  userId: null,
  loaded: false,
};

const STATE_DISMISS_KEY = "pg_dismissed_state_banners_v1";
const STATE_DISMISS_TTL_MS = 24 * 60 * 60 * 1000;

function readDismissedStateBanners(userId: string): Record<string, number> {
  if (typeof window === "undefined") return {};
  try {
    const raw = localStorage.getItem(`${STATE_DISMISS_KEY}:${userId}`);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") return {};
    const now = Date.now();
    const fresh: Record<string, number> = {};
    for (const [k, exp] of Object.entries(parsed)) {
      if (typeof exp === "number" && exp > now) {
        fresh[k] = exp;
      }
    }
    return fresh;
  } catch {
    return {};
  }
}

function persistDismissedStateBanner(userId: string, bannerId: string): void {
  if (typeof window === "undefined") return;
  try {
    const existing = readDismissedStateBanners(userId);
    existing[bannerId] = Date.now() + STATE_DISMISS_TTL_MS;
    localStorage.setItem(`${STATE_DISMISS_KEY}:${userId}`, JSON.stringify(existing));
  } catch {
    /* ignore storage quota errors */
  }
}

function clearDismissedStateBanners(userId: string): void {
  if (typeof window === "undefined") return;
  try {
    localStorage.removeItem(`${STATE_DISMISS_KEY}:${userId}`);
  } catch {
    /* ignore */
  }
}

export function BannerProvider({ children }: { children: React.ReactNode }) {
  const { currentUser, isLoggingOut } = useTenant();
  const userId = !isLoggingOut ? currentUser?.id || currentUser?.sub || null : null;
  const role = currentUser?.role;

  const [banners, setBanners] = useState<AppBanner[]>([]);
  const [loading, setLoading] = useState(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const refresh = useCallback(
    async (force = false) => {
      if (!userId || role !== "STUDENT") {
        setBanners([]);
        return;
      }
      if (!force) {
        if (launchState.userId === userId && launchState.loaded) return;
        launchState = { userId, loaded: true };
      }
      setLoading(true);
      try {
        const data = await api.getBanners();
        const dismissedState = readDismissedStateBanners(userId);
        const filtered = (Array.isArray(data) ? data : []).filter(
          (b) => !(b.source === "STATE" && dismissedState[b.id])
        );
        if (mountedRef.current) setBanners(filtered);
      } catch {
        if (mountedRef.current) setBanners([]);
      } finally {
        if (mountedRef.current) setLoading(false);
      }
    },
    [userId, role]
  );

  useEffect(() => {
    if (!userId) {
      launchState = { userId: null, loaded: false };
      setBanners([]);
      return;
    }
    if (launchState.userId !== userId) {
      launchState = { userId, loaded: false };
    }
    refresh();
  }, [userId, refresh]);

  // A corrected parent number should immediately replace the state banner.
  useEffect(() => {
    const handler = () => {
      if (userId) clearDismissedStateBanners(userId);
      refresh(true);
    };
    window.addEventListener("pg:parent-phone-updated", handler);
    return () => window.removeEventListener("pg:parent-phone-updated", handler);
  }, [refresh, userId]);

  const dismiss = useCallback(
    async (banner: AppBanner) => {
      setBanners((prev) => prev.filter((b) => b.id !== banner.id));
      if (banner.source === "STATE" || banner.id.startsWith("state:")) {
        if (userId) persistDismissedStateBanner(userId, banner.id);
        return;
      }
      try {
        await api.dismissBanner(banner.id);
      } catch {
        // Fallback: hide locally for 24h if backend dismiss fails transiently.
        if (userId) persistDismissedStateBanner(userId, banner.id);
      }
    },
    [userId]
  );

  const current = banners.length > 0 ? banners[0] : null;

  return (
    <BannerContext.Provider value={{ banners, current, loading, dismiss, refresh }}>
      {children}
    </BannerContext.Provider>
  );
}

export function useBanners(): BannerContextValue {
  const ctx = useContext(BannerContext);
  if (!ctx) {
    throw new Error("useBanners must be used within a BannerProvider");
  }
  return ctx;
}
