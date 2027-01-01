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
  source: "CAMPAIGN" | string;
  kind: string;
  dismiss_policy?: "PERMANENT" | "PER_SESSION" | string;
  action_type?: "LINK" | "EDIT_PARENT_PHONE" | string;
  banner_ends_at?: string | null;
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
  recordClick: (banner: AppBanner) => void;
  refresh: (force?: boolean) => Promise<void>;
}

const BannerContext = createContext<BannerContextValue | undefined>(undefined);

const SESSION_SNOOZED_KEY = "pg_banner_session_snoozed_v2";
const SESSION_SEEN_KEY = "pg_banner_session_seen_v2";

function readSessionSet(prefix: string, userId: string): Set<string> {
  if (typeof window === "undefined") return new Set();
  try {
    const raw = sessionStorage.getItem(`${prefix}:${userId}`);
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return new Set();
    return new Set(parsed.map((x) => String(x)));
  } catch {
    return new Set();
  }
}

function addToSessionSet(prefix: string, userId: string, bannerId: string): void {
  if (typeof window === "undefined") return;
  try {
    const set = readSessionSet(prefix, userId);
    set.add(bannerId);
    sessionStorage.setItem(`${prefix}:${userId}`, JSON.stringify(Array.from(set)));
  } catch {
    /* ignore storage quota errors */
  }
}

function clearSessionSet(prefix: string, userId: string): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.removeItem(`${prefix}:${userId}`);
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
  const requestEpochRef = useRef(0);
  const loadedUserRef = useRef<string | null>(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const refresh = useCallback(
    async (force = false) => {
      if (!userId || role !== "STUDENT") {
        loadedUserRef.current = null;
        setBanners([]);
        return;
      }
      if (!force && loadedUserRef.current === userId) {
        return;
      }
      loadedUserRef.current = userId;
      const myEpoch = ++requestEpochRef.current;
      setLoading(true);
      try {
        const data = await api.getBanners();
        if (!mountedRef.current || requestEpochRef.current !== myEpoch) {
          // A newer refresh() or dismiss() happened while this fetch was in flight.
          return;
        }
        const snoozed = readSessionSet(SESSION_SNOOZED_KEY, userId);
        const filtered = (Array.isArray(data) ? data : []).filter(
          (b: AppBanner) =>
            !((b.dismiss_policy || "PERMANENT").toUpperCase() === "PER_SESSION" && snoozed.has(b.id))
        );
        setBanners(filtered);
      } catch {
        if (mountedRef.current && requestEpochRef.current === myEpoch) {
          setBanners([]);
        }
      } finally {
        if (mountedRef.current && requestEpochRef.current === myEpoch) {
          setLoading(false);
        }
      }
    },
    [userId, role]
  );

  useEffect(() => {
    if (!userId) {
      loadedUserRef.current = null;
      requestEpochRef.current += 1;
      setBanners([]);
      return;
    }
    if (loadedUserRef.current !== userId) {
      refresh(true);
    }
  }, [userId, refresh]);

  // Saving a parent number immediately clears any active EDIT_PARENT_PHONE banner.
  useEffect(() => {
    const handler = () => {
      if (userId) {
        clearSessionSet(SESSION_SNOOZED_KEY, userId);
        clearSessionSet(SESSION_SEEN_KEY, userId);
      }
      refresh(true);
    };
    window.addEventListener("pg:parent-phone-updated", handler);
    return () => window.removeEventListener("pg:parent-phone-updated", handler);
  }, [refresh, userId]);

  const current = banners.length > 0 ? banners[0] : null;
  const currentBannerId = current?.id ?? null;

  // Record at most one impression ping per banner per browser/app session.
  useEffect(() => {
    if (!userId || !currentBannerId) return;
    const seen = readSessionSet(SESSION_SEEN_KEY, userId);
    if (seen.has(currentBannerId)) return;
    addToSessionSet(SESSION_SEEN_KEY, userId, currentBannerId);
    api.markBannerSeen(currentBannerId);
  }, [userId, currentBannerId]);

  const recordClick = useCallback((banner: AppBanner) => {
    if (!banner?.id) return;
    api.markBannerClick(banner.id);
  }, []);

  const dismiss = useCallback(
    async (banner: AppBanner) => {
      // Bump epoch so any in-flight GET /api/banners cannot resurrect this banner.
      requestEpochRef.current += 1;
      setBanners((prev) => prev.filter((b) => b.id !== banner.id));
      const isPerSession =
        (banner.dismiss_policy || "PERMANENT").toUpperCase() === "PER_SESSION";
      if (userId && isPerSession) {
        addToSessionSet(SESSION_SNOOZED_KEY, userId, banner.id);
      }
      try {
        await api.dismissBanner(banner.id);
      } catch {
        // Fallback: keep hidden for this session if network dismiss fails transiently.
        if (userId) addToSessionSet(SESSION_SNOOZED_KEY, userId, banner.id);
      }
    },
    [userId]
  );

  return (
    <BannerContext.Provider
      value={{ banners, current, loading, dismiss, recordClick, refresh }}
    >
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
