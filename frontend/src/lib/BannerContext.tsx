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
// resets on a real document load (open, refresh, new tab). That is exactly the
// "physical app open, not redirects" behaviour we want.
let launchState: { userId: string | null; loaded: boolean } = {
  userId: null,
  loaded: false,
};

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
        if (mountedRef.current) setBanners(Array.isArray(data) ? data : []);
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
    const handler = () => refresh(true);
    window.addEventListener("pg:parent-phone-updated", handler);
    return () => window.removeEventListener("pg:parent-phone-updated", handler);
  }, [refresh]);

  const dismiss = useCallback(
    async (banner: AppBanner) => {
      setBanners((prev) => prev.filter((b) => b.id !== banner.id));
      if (banner.source !== "STATE" || !banner.id.startsWith("state:")) {
        try {
          await api.dismissBanner(banner.id);
        } catch {
          // Dismissal is best-effort; the banner stays dismissed this launch.
        }
      }
    },
    []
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
