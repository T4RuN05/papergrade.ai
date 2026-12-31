"use client";

import React, { useEffect, useState, useMemo, useCallback } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTenant } from "@/lib/TenantContext";
import { getAuthToken, getStoredUser, getStoredUserPayload } from "@/lib/api";
import { getRoleHomePath } from "@/lib/roleHome";
import { GraduationCap, ShieldCheck, Lock, RefreshCw } from "lucide-react";
import { AdminSidebar } from "@/components/AdminSidebar";
import { AdminHeader } from "@/components/AdminHeader";
import { Navbar } from "@/components/Navbar";
import { NotificationDrawer } from "@/components/NotificationDrawer";

interface RouteGuardProps {
  children: React.ReactNode;
}

export function RouteGuard({ children }: RouteGuardProps) {
  const pathname = usePathname();
  const { currentUser, isLoggingOut } = useTenant();
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
    // Rehydrate persisted collapse state on desktop only; always reset on mobile
    try {
      if (window.innerWidth < 1024) {
        localStorage.removeItem("pg_sidebar_collapsed");
        setSidebarCollapsed(false);
      } else {
        setSidebarCollapsed(localStorage.getItem("pg_sidebar_collapsed") === "1");
      }
    } catch {}
  }, []);

  const handleToggleCollapse = () => {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      try { localStorage.setItem("pg_sidebar_collapsed", next ? "1" : "0"); } catch {}
      return next;
    });
  };

  // User & token resolution gated on mounted so SSR and initial hydration match cleanly
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const syncUser = useMemo(() => {
    if (!mounted) return null;
    return currentUser || getStoredUser() || getStoredUserPayload();
  }, [mounted, currentUser, pathname]);

  // Re-evaluates on mount, route change, or login/logout so post-login navigation never flashes
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const hasToken = useMemo(() => {
    if (!mounted) return false;
    return Boolean(getAuthToken());
  }, [mounted, currentUser, pathname]);

  const role = syncUser?.role;

  // Route categorization
  const isAdminRoute = useMemo(() => {
    return (
      pathname === "/overview" ||
      pathname.startsWith("/admin") ||
      pathname.startsWith("/branch") ||
      pathname.startsWith("/batches") ||
      pathname.startsWith("/exams") ||
      pathname.startsWith("/revaluation") ||
      pathname.startsWith("/analytics") ||
      pathname.startsWith("/telemetry") ||
      pathname.startsWith("/academic-analytics") ||
      pathname.startsWith("/grading") ||
      pathname.startsWith("/marks")
    );
  }, [pathname]);

  const isStudentRoute = useMemo(() => {
    return pathname.startsWith("/student") || pathname.startsWith("/results");
  }, [pathname]);

  const isParentRoute = useMemo(() => {
    return (
      pathname.startsWith("/parent/portal") ||
      pathname.startsWith("/parent/analytics") ||
      pathname.startsWith("/parent/exams") ||
      pathname.startsWith("/parent/revaluation") ||
      pathname.startsWith("/parent/submissions") ||
      pathname.startsWith("/parent/settings")
    );
  }, [pathname]);

  const isParentAuthRoute = useMemo(() => pathname.startsWith("/parent/login"), [pathname]);

  const isSettingsRoute = useMemo(() => {
    return pathname.startsWith("/settings");
  }, [pathname]);

  const isHelpRoute = useMemo(() => pathname.startsWith("/help"), [pathname]);

  const isAdminLayout = useMemo(() => {
    return (
      isAdminRoute ||
      ((isSettingsRoute || isHelpRoute) && Boolean(role && role !== "STUDENT" && role !== "PARENT"))
    );
  }, [isAdminRoute, isSettingsRoute, isHelpRoute, role]);

  // Determine redirection target if user role and route mismatch
  const targetRedirect = useMemo(() => {
    if (!mounted || isLoggingOut) return null;
    if (typeof window === "undefined") return null;

    // Preserve both the query string and hash so deep links like
    // /settings#google-drive survive the login round-trip.
    const fullCurrentPath =
      pathname +
      (typeof window !== "undefined" ? window.location.search + window.location.hash : "");

    // 1. Unauthenticated barrier on protected routes
    if (!hasToken) {
      if (isAdminRoute) {
        return `/auth/login?role=staff&redirect=${encodeURIComponent(fullCurrentPath)}`;
      }
      if (isParentRoute) {
        return `/parent/login`;
      }
      if (isStudentRoute) {
        return `/auth/login?role=student&redirect=${encodeURIComponent(fullCurrentPath)}`;
      }
      if (isSettingsRoute) {
        return `/auth/login?redirect=${encodeURIComponent(fullCurrentPath)}`;
      }
      return null;
    }

    // 2. Student attempting to access Admin / Faculty workspace
    if (role === "STUDENT" && isAdminRoute) {
      return "/student/portal";
    }

    // 2b. Parents are read-only and belong only in the parent portal
    if (role === "PARENT" && (isAdminRoute || isStudentRoute)) {
      return "/parent/portal";
    }

    // 2c. Non-parent sessions cannot open parent-only pages
    if (role && role !== "PARENT" && isParentRoute) {
      return role === "STUDENT" ? "/student/portal" : getRoleHomePath(role);
    }

    // 2d. Parents have their own read-only account page
    if (role === "PARENT" && isSettingsRoute) {
      return "/parent/settings";
    }

    // 3. Staff / Faculty attempting to access Student workspace
    if (role && role !== "STUDENT" && role !== "PARENT" && isStudentRoute) {
      return role === "ROOT_ADMIN" ? "/overview" : "/branch/batches";
    }

    // 4. Role hierarchy barriers within Staff routes
    if (role === "BRANCH_MANAGER" || role === "INSTITUTE_DIRECTOR") {
      if (pathname === "/overview" || pathname === "/admin/tenancy" || pathname === "/admin/campaigns" || pathname.startsWith("/telemetry")) {
        return "/branch/batches";
      }
    }

    if (role === "BRANCH_MANAGER" && (pathname === "/admin/reports" || pathname.startsWith("/admin/institute-settings") || pathname.startsWith("/analytics"))) {
      return "/branch/batches";
    }

    return null;
  }, [mounted, hasToken, role, isAdminRoute, isStudentRoute, isParentRoute, isSettingsRoute, isHelpRoute, pathname, isLoggingOut]);

  // Handle browser back/forward (popstate), mobile bfcache restoration (pageshow), and cross-tab logout (storage)
  useEffect(() => {
    const handleNavigationSync = () => {
      const liveToken = getAuthToken();
      const liveUser = getStoredUser() || getStoredUserPayload();
      const liveRole = liveUser?.role;
      const fullPath =
        pathname +
        (typeof window !== "undefined" ? window.location.search + window.location.hash : "");

      if (!liveToken && (isAdminRoute || isStudentRoute || isParentRoute || isSettingsRoute)) {
        window.location.replace(
          isParentRoute
            ? "/parent/login"
            : isAdminRoute
            ? `/auth/login?role=staff&redirect=${encodeURIComponent(fullPath)}`
            : isStudentRoute
            ? `/auth/login?role=student&redirect=${encodeURIComponent(fullPath)}`
            : `/auth/login?redirect=${encodeURIComponent(fullPath)}`
        );
        return;
      }

      if (liveRole === "STUDENT" && isAdminRoute) {
        window.location.replace("/student/portal");
        return;
      }

      if (liveRole === "PARENT" && (isAdminRoute || isStudentRoute)) {
        window.location.replace("/parent/portal");
        return;
      }

      if (liveRole === "PARENT" && isSettingsRoute) {
        window.location.replace("/parent/settings");
        return;
      }

      if (liveRole && liveRole !== "PARENT" && isParentRoute) {
        window.location.replace(liveRole === "STUDENT" ? "/student/portal" : getRoleHomePath(liveRole));
        return;
      }

      if (liveRole && liveRole !== "STUDENT" && isStudentRoute) {
        window.location.replace(liveRole === "ROOT_ADMIN" ? "/overview" : "/branch/batches");
        return;
      }

      if ((liveRole === "BRANCH_MANAGER" || liveRole === "INSTITUTE_DIRECTOR") && (pathname === "/overview" || pathname === "/admin/tenancy" || pathname === "/admin/campaigns" || pathname.startsWith("/telemetry"))) {
        window.location.replace("/branch/batches");
        return;
      }

      if (liveRole === "BRANCH_MANAGER" && (pathname === "/admin/reports" || pathname.startsWith("/admin/institute-settings") || pathname.startsWith("/analytics"))) {
        window.location.replace("/branch/batches");
        return;
      }
    };

    window.addEventListener("pageshow", handleNavigationSync);
    window.addEventListener("popstate", handleNavigationSync);
    window.addEventListener("storage", handleNavigationSync);
    return () => {
      window.removeEventListener("pageshow", handleNavigationSync);
      window.removeEventListener("popstate", handleNavigationSync);
      window.removeEventListener("storage", handleNavigationSync);
    };
  }, [isAdminRoute, isStudentRoute, isParentRoute, isSettingsRoute, isHelpRoute, pathname]);

  // Execute top-level replacement when redirection target is active
  useEffect(() => {
    if (!mounted || isLoggingOut) return;
    if (targetRedirect) {
      window.location.replace(targetRedirect);
    }
  }, [mounted, targetRedirect, isLoggingOut]);

  // Zero-flicker barrier: prevent mounting unauthorized protected route components
  if (targetRedirect) {
    const isStudentBounced = role === "STUDENT" && isAdminRoute;
    const isStaffBounced = role && role !== "STUDENT" && role !== "PARENT" && isStudentRoute;

    return (
      <div className="min-h-screen flex items-center justify-center bg-canvas-soft text-ink p-4">
        <div className="max-w-md w-full p-8 rounded-lg bg-surface border border-hairline shadow-notion-card text-center space-y-4 animate-in fade-in duration-200">
          <div className="mx-auto h-12 w-12 rounded-lg bg-primary/10 border border-primary/20 flex items-center justify-center text-primary">
            {isStudentBounced ? (
              <GraduationCap className="h-6 w-6" />
            ) : isStaffBounced ? (
              <ShieldCheck className="h-6 w-6" />
            ) : (
              <Lock className="h-6 w-6" />
            )}
          </div>
          <div className="space-y-1.5">
            <h3 className="font-semibold text-base text-ink">
              {isStudentBounced
                ? "Switching to Student Workspace"
                : isStaffBounced
                ? "Switching to Staff Workspace"
                : "Authentication Required"}
            </h3>
            <p className="text-xs text-ink-muted leading-relaxed">
              {isStudentBounced
                ? "Your active session is a student account. Redirecting you to the student portal..."
                : isStaffBounced
                ? "Your active session is administrative staff. Redirecting you to your faculty desk..."
                : "Please sign in to access this protected workspace..."}
            </p>
          </div>
          <div className="pt-2 flex items-center justify-center gap-2 text-[11px] text-ink-muted">
            <RefreshCw className="h-3.5 w-3.5 animate-spin text-primary" />
            <span>Redirecting automatically...</span>
          </div>
        </div>
      </div>
    );
  }

  // Do not render the operational manual during the unauthenticated SSR or
  // hydration pass while local session state is being resolved.
  if (isHelpRoute && !mounted) {
    return <div className="min-h-screen bg-canvas-soft" aria-hidden="true" />;
  }

  // Parent routes share the exact same Navbar shell as Student routes; only block SSR flash before mount.
  if (isParentRoute && !mounted) {
    return <div className="min-h-screen bg-canvas-soft" aria-hidden="true" />;
  }

  // Render Admin Layout for authenticated admin routes & staff viewing /settings
  if (isAdminLayout) {
    return (
      <div className="flex min-h-screen bg-canvas-soft text-ink selection:bg-primary selection:text-white">
        <AdminSidebar
          mobileOpen={mobileSidebarOpen}
          onCloseMobile={() => setMobileSidebarOpen(false)}
          collapsed={sidebarCollapsed}
          onToggleCollapse={handleToggleCollapse}
        />

        <div className="flex-1 flex flex-col min-w-0">
          <AdminHeader onOpenMobileSidebar={() => setMobileSidebarOpen(true)} />
          <main
            className={
              isHelpRoute
                ? "flex-1 w-full min-w-0 overflow-x-clip sm:overflow-x-visible"
                : "flex-1 w-full max-w-7xl mx-auto px-3 sm:px-6 lg:px-8 py-4 sm:py-6 lg:py-8"
            }
          >
            {children}
          </main>
          <footer className="border-t border-hairline bg-canvas-soft px-4 py-4 text-xs text-ink-muted">
            <div className="mx-auto max-w-7xl flex flex-col sm:flex-row items-center justify-between gap-3 text-center sm:text-left">
            <p className="max-w-xl mx-auto leading-relaxed">
              PaperGrade AI • High-Integrity Academic Evaluation
            </p>
              <div className="flex items-center gap-3">
                <span className="font-mono text-[10px] uppercase tracking-wider text-ink-faint">Legal</span>
                <Link href="/privacy" className="hover:text-ink transition-colors">Privacy Policy</Link>
                <Link href="/terms" className="hover:text-ink transition-colors">Terms of Service</Link>
              </div>
            </div>
          </footer>
        </div>

        <NotificationDrawer />
      </div>
    );
  }

  // Render Public / Student Layout for all other routes
  return (
    <div className="min-h-screen bg-canvas-soft text-ink flex flex-col font-sans selection:bg-primary selection:text-white">
      <Navbar />
      <main className="flex-1 w-full max-w-full overflow-x-clip sm:overflow-x-visible">
        {children}
      </main>
      {pathname !== "/" && pathname !== "/about" && pathname !== "/privacy" && pathname !== "/terms" && (
        <footer className="border-t border-hairline bg-canvas-soft px-4 py-6 text-xs text-ink-muted">
          <div className="mx-auto max-w-5xl flex flex-col sm:flex-row items-center justify-between gap-3 text-center sm:text-left">
          <p className="max-w-xl mx-auto leading-relaxed">
            PaperGrade AI • High-Integrity Academic Evaluation
          </p>
            <div className="flex items-center gap-3">
              <span className="font-mono text-[10px] uppercase tracking-wider text-ink-faint">Legal</span>
              <Link href="/privacy" className="hover:text-ink transition-colors">Privacy Policy</Link>
              <Link href="/terms" className="hover:text-ink transition-colors">Terms of Service</Link>
            </div>
          </div>
        </footer>
      )}

      <NotificationDrawer />
    </div>
  );
}
