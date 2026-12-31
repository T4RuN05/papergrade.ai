"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import Image from "next/image";
import { usePathname, useRouter } from "next/navigation";
import { lockPageScroll } from "@/lib/scrollLock";
import {
  Menu,
  X,
  Bell,
  LogOut,
  Clock,
  Layers,
  ArrowRight,
  Mail,
  BookOpen,
  Library,
  BarChart3,
  Home,
  ChevronRight,
  KeyRound,
  RotateCcw,
  HelpCircle,
  Loader2,
  LifeBuoy,
} from "lucide-react";
import { ReportIssueModal } from "@/components/ReportIssueModal";
import { getAuthToken, setStoredUser } from "@/lib/api";
import { ThemeToggle } from "@/lib/ThemeContext";
import { useNotifications } from "@/lib/NotificationContext";
import { useTenant } from "@/lib/TenantContext";
import { useEffectiveInstituteSettings } from "@/lib/queries";
import { getRoleHomeLabel, getRoleHomePath } from "@/lib/roleHome";
import { useSlideDrawer } from "@/hooks/useSlideDrawer";
import { ChangePasswordModal } from "./ChangePasswordModal";

export function Navbar() {
  const pathname = usePathname();
  const router = useRouter();
  const { unreadCount, openDrawer } = useNotifications();
  const { currentUser, isMounted, loading: tenantLoading, refreshTenancy, logout } = useTenant();

  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const { isRendered: menuRendered, isVisible: menuVisible } = useSlideDrawer(mobileMenuOpen, 360);
  const [changePasswordOpen, setChangePasswordOpen] = useState(false);
  const [reportIssueOpen, setReportIssueOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [activeStudentTab, setActiveStudentTab] = useState<"dashboard" | "exams">("dashboard");
  const hasToken = isMounted && Boolean(currentUser || getAuthToken() || tenantLoading);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const isExams =
        window.location.search.includes("tab=exams") ||
        pathname === "/student/exams" ||
        pathname === "/parent/exams";
      setActiveStudentTab(isExams ? "exams" : "dashboard");
    }
    const handlePortalTabSync = (e: Event) => {
      const ce = e as CustomEvent<"dashboard" | "exams">;
      if (ce.detail) {
        setActiveStudentTab(ce.detail);
      }
    };
    window.addEventListener("papergrade:tab-changed", handlePortalTabSync);
    return () => window.removeEventListener("papergrade:tab-changed", handlePortalTabSync);
  }, [pathname]);

  const isParent = isMounted && currentUser?.role === "PARENT";
  const portalPrefix = isParent ? "/parent" : "/student";
  const { data: effectiveSettings } = useEffectiveInstituteSettings(
    isMounted && currentUser?.role === "STUDENT"
  );
  const showStudyResources =
    isMounted &&
    currentUser?.role === "STUDENT" &&
    effectiveSettings?.settings?.kb_enabled !== false;
  const isResourcesTab = isMounted && pathname.startsWith("/student/resources");

  const isPastExamsTab =
    isMounted &&
    (pathname.startsWith("/student") || pathname.startsWith("/parent")) &&
    (pathname === "/student/exams" ||
      pathname === "/parent/exams" ||
      ((pathname === "/student/portal" || pathname === "/parent/portal") && activeStudentTab === "exams"));
  const isPortalTab =
    isMounted &&
    (pathname === "/student/portal" || pathname === "/parent/portal") &&
    activeStudentTab === "dashboard";
  const isAnalyticsTab =
    isMounted &&
    (pathname.startsWith("/student/analytics") || pathname.startsWith("/parent/analytics"));
  const isRevalTab =
    isMounted && (pathname === "/student/revaluation" || pathname === "/parent/revaluation");

  const handleStudentNavClick = (tab: "dashboard" | "exams", e: React.MouseEvent) => {
    setMobileMenuOpen(false);
    const targetBase = isParent ? "/parent/portal" : "/student/portal";
    if (pathname === "/student/portal" || pathname === "/parent/portal") {
      e.preventDefault();
      setActiveStudentTab(tab);
      const newUrl = tab === "exams" ? `${targetBase}?tab=exams` : targetBase;
      window.history.pushState(null, "", newUrl);
      window.dispatchEvent(new CustomEvent("papergrade:switch-tab", { detail: tab }));
    } else {
      setActiveStudentTab(tab);
      router.push(tab === "exams" ? `${targetBase}?tab=exams` : targetBase);
    }
  };

  useEffect(() => {
    setMobileMenuOpen(false);
  }, [pathname]);

  // Lock body scroll when mobile menu is active to prevent awkward background scrolling
  useEffect(() => {
    if (!mobileMenuOpen) return;
    return lockPageScroll();
  }, [mobileMenuOpen]);

  // Close on Escape key press
  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape" && mobileMenuOpen) {
        setMobileMenuOpen(false);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [mobileMenuOpen]);

  const handleLogout = () => {
    if (signingOut) return;
    setSigningOut(true);
    logout();
  };

  const isStudent = isMounted && currentUser?.role === "STUDENT";
  const isAdminUser = isMounted && (currentUser?.role === "ROOT_ADMIN" || currentUser?.role === "INSTITUTE_DIRECTOR" || currentUser?.role === "BRANCH_MANAGER");
  const isMarketingPage = pathname === "/" || pathname === "/about";
  const isAuthPage = pathname.startsWith("/auth/login") || pathname === "/auth/claim";
  const isHelpPage = pathname.startsWith("/help");
  const isContactPage = pathname.startsWith("/contact");
  const isFaqPage = pathname === "/faq";
  const isLegalPage = pathname === "/privacy" || pathname === "/terms";
  const hasDesktopPublicNavigation =
    isMarketingPage || isAuthPage || isContactPage || isFaqPage || isLegalPage;
  const showAuthenticatedActions = isMounted && Boolean(currentUser) && !isAuthPage;

  return (
    <header
      className="sticky top-0 z-50 w-full border-b border-hairline bg-surface transition-colors"
    >
      <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-3 sm:px-6 lg:px-8 gap-4">
        {/* Brand & Navigation Drawer Toggle */}
        <div className="flex items-center gap-1.5 sm:gap-3 shrink-0">
          <button
            type="button"
            onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
            className={`p-1.5 rounded-md text-ink-muted hover:text-ink hover:bg-canvas-soft active:bg-canvas-soft transition-colors cursor-pointer ${
              hasDesktopPublicNavigation ? "md:hidden" : ""
            }`}
            aria-label={mobileMenuOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={mobileMenuOpen}
          >
            <span className="relative block h-5 w-5">
              <span
                className={`absolute inset-0 flex items-center justify-center transition-all duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] ${
                  mobileMenuOpen ? "opacity-100 rotate-90 scale-100" : "opacity-0 -rotate-90 scale-75"
                }`}
              >
                <X className="h-5 w-5" />
              </span>
              <span
                className={`absolute inset-0 flex items-center justify-center transition-all duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] ${
                  mobileMenuOpen ? "opacity-0 rotate-90 scale-75" : "opacity-100 rotate-0 scale-100"
                }`}
              >
                <Menu className="h-5 w-5" />
              </span>
            </span>
          </button>

          <Link
            href="/"
            onClick={() => setMobileMenuOpen(false)}
            className="flex items-center gap-2"
          >
            <div className="relative flex h-7 w-7 items-center justify-center rounded-md overflow-hidden shrink-0">
              <Image
                src="/logo-icon.png"
                alt=""
                width={28}
                height={28}
                className="h-7 w-7 object-contain"
                priority
              />
            </div>
            <div className="flex items-center">
              <span className="text-sm font-bold tracking-tight text-ink whitespace-nowrap">
                PaperGrade <span className="text-primary font-semibold">AI</span>
              </span>
              <span className="hidden sm:inline-block ml-2 text-[10px] font-medium text-ink-muted px-1.5 py-0.5 rounded-xs bg-canvas-soft border border-hairline">
                Pilot
              </span>
            </div>
          </Link>
        </div>

        {/* Desktop Public Navigation Links */}
        {hasDesktopPublicNavigation && (
          <nav
            aria-label="Primary navigation"
            className="hidden md:flex items-center gap-5 lg:gap-7 text-xs font-medium text-ink-secondary"
          >
            {isHelpPage && showAuthenticatedActions && currentUser && (
              <Link
                href={getRoleHomePath(currentUser.role)}
                className="hover:text-ink transition-colors whitespace-nowrap"
              >
                {getRoleHomeLabel(currentUser.role)}
              </Link>
            )}
            <Link href="/#evaluation-cycle" className="hover:text-ink transition-colors whitespace-nowrap">
              Workflow
            </Link>
            <Link href="/#institutes" className="hover:text-ink transition-colors whitespace-nowrap">
              Institutes
            </Link>
            {showAuthenticatedActions && currentUser ? (
              <Link
                href={getRoleHomePath(currentUser.role)}
                className="hover:text-ink transition-colors whitespace-nowrap"
              >
                {getRoleHomeLabel(currentUser.role)}
              </Link>
            ) : (
              <Link href="/#pilot" className="hover:text-ink transition-colors whitespace-nowrap">
                Pilot
              </Link>
            )}
            <Link
              href="/about"
              className={`hover:text-ink transition-colors whitespace-nowrap ${pathname === "/about" ? "text-ink font-semibold" : ""}`}
            >
              About
            </Link>
            {showAuthenticatedActions && currentUser && (
              <Link
                href="/help"
                className={`hover:text-ink transition-colors whitespace-nowrap ${isHelpPage ? "text-ink font-semibold" : ""}`}
              >
                Manual
              </Link>
            )}
            <Link
              href="/contact"
              className={`hover:text-ink transition-colors whitespace-nowrap ${isContactPage ? "text-ink font-semibold" : ""}`}
            >
              Contact
            </Link>
          </nav>
        )}

        {/* Minimal Header Right Desk: Bell + Profile Avatar (or Sign In when logged out) */}
        <div className="flex items-center gap-1.5 sm:gap-2 min-h-[32px] shrink-0">
          {hasDesktopPublicNavigation && (!showAuthenticatedActions || !currentUser) && (
            <div className="hidden sm:flex items-center mr-1">
              <ThemeToggle size="sm" />
            </div>
          )}
          {showAuthenticatedActions && currentUser ? (
            <div className="flex items-center gap-1.5 sm:gap-2">
              {/* Notification Bell Button (Triggers Right Slide-Over Drawer) */}
              <button
                type="button"
                onClick={openDrawer}
                className="relative inline-flex h-8 w-8 items-center justify-center rounded-md text-ink-secondary hover:text-ink hover:bg-canvas-soft transition-colors shrink-0 cursor-pointer"
                title="Notifications"
                aria-label="Open notifications"
              >
                <Bell className="h-4 w-4" />
                {unreadCount > 0 && (
                  <span className="absolute -top-0.5 -right-0.5 flex h-4 min-w-4 px-1 items-center justify-center rounded-full bg-primary text-[9px] font-bold text-white ring-2 ring-surface animate-in zoom-in-50 leading-none">
                    {unreadCount > 9 ? "9+" : unreadCount}
                  </span>
                )}
              </button>

              {/* User Avatar Placeholder (Navigates to Profile & Account Settings Page) */}
              <Link
                href={isParent ? "/parent/settings" : "/settings"}
                className="relative inline-flex h-8 w-8 items-center justify-center rounded-full border border-hairline bg-canvas-soft hover:bg-surface text-ink hover:border-primary transition-colors shrink-0 cursor-pointer overflow-hidden"
                title="Account & Settings"
                aria-label="Open account settings"
              >
                {currentUser.google_picture ? (
                  <img
                    src={currentUser.google_picture}
                    alt={currentUser.full_name || "User Avatar"}
                    className="h-full w-full object-cover"
                  />
                ) : (
                  <span className="text-xs font-bold uppercase text-ink select-none">
                    {currentUser.full_name ? currentUser.full_name.charAt(0) : "U"}
                  </span>
                )}
              </Link>
            </div>
          ) : !isAuthPage && (!isMounted || hasToken) ? (
            /* Subtle skeleton placeholder during initial mount or while verifying token: DO NOT flash Sign In */
            <div className="flex items-center gap-2">
              <div className="h-8 w-8 rounded-md bg-canvas-soft border border-hairline animate-shimmer shrink-0" />
            </div>
          ) : (
            <div className="flex items-center gap-2">
              <Link
                href="/auth/login?role=claim"
                className="hidden sm:inline-flex items-center btn-glass-utility text-xs font-medium text-ink px-3 h-8 rounded-md transition-colors cursor-pointer"
              >
                Claim Student ID
              </Link>
              <Link
                href={
                  pathname.startsWith("/student")
                    ? "/auth/login?role=student"
                    : pathname.startsWith("/admin") ||
                      pathname.startsWith("/branch") ||
                      pathname.startsWith("/overview")
                    ? "/auth/login?role=staff"
                    : "/auth/login"
                }
                className="btn-glass-primary inline-flex items-center justify-center rounded-md px-3.5 h-8 text-xs font-medium transition-colors cursor-pointer"
              >
                Sign In
              </Link>
            </div>
          )}
        </div>
      </div>

      {/* 
        ========================================================================
        MOBILE / COMPACT OVERLAY NAVIGATION DRAWER
        Pure horizontal transform slide-in/slide-out without visibility cutoff
        or opacity fade on the panel itself.
        ========================================================================
      */}
      {menuRendered && (
        <div className="fixed inset-0 top-14 z-[55]">
          <div
            className={`fixed inset-0 top-14 bg-black/35 transition-opacity duration-[360ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
              menuVisible ? "opacity-100" : "opacity-0"
            }`}
            onClick={() => setMobileMenuOpen(false)}
            aria-hidden="true"
          />

          <aside
            className={`fixed top-14 bottom-0 left-0 w-[85vw] max-w-xs md:w-80 border-r border-hairline bg-surface shadow-notion-modal flex flex-col overflow-y-auto transition-transform duration-[360ms] ease-[cubic-bezier(0.22,1,0.36,1)] will-change-transform ${
              menuVisible ? "translate-x-0" : "-translate-x-full"
            }`}
          >

            {/* Navigation Links */}
            {hasDesktopPublicNavigation ? (
              <nav className="flex-1 p-3 space-y-1">
                {showAuthenticatedActions && currentUser && (
                  <Link
                    href={getRoleHomePath(currentUser.role)}
                    onClick={() => setMobileMenuOpen(false)}
                    className="flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium text-ink-secondary hover:text-ink hover:bg-canvas-soft transition-colors"
                  >
                    <div className="flex items-center gap-2.5">
                      <Clock className="h-4 w-4 text-ink-muted" />
                      <span>{getRoleHomeLabel(currentUser.role)}</span>
                    </div>
                  </Link>
                )}
                <Link
                  href="/"
                  onClick={() => setMobileMenuOpen(false)}
                  className={`flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium transition-colors ${
                    pathname === "/"
                      ? "bg-canvas-soft text-ink font-semibold"
                      : "text-ink-secondary hover:text-ink hover:bg-canvas-soft"
                  }`}
                >
                  <div className="flex items-center gap-2.5">
                    <Home className={`h-4 w-4 ${pathname === "/" ? "text-primary" : "text-ink-muted"}`} />
                    <span>Home</span>
                  </div>
                  {pathname === "/" && <span className="h-1.5 w-1.5 rounded-full bg-primary" />}
                </Link>
                <Link
                  href="/about"
                  onClick={() => setMobileMenuOpen(false)}
                  className={`flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium transition-colors ${
                    pathname === "/about"
                      ? "bg-canvas-soft text-ink font-semibold"
                      : "text-ink-secondary hover:text-ink hover:bg-canvas-soft"
                  }`}
                >
                  <div className="flex items-center gap-2.5">
                    <BookOpen className={`h-4 w-4 ${pathname === "/about" ? "text-primary" : "text-ink-muted"}`} />
                    <span>About PaperGrade</span>
                  </div>
                  {pathname === "/about" && <span className="h-1.5 w-1.5 rounded-full bg-primary" />}
                </Link>
                {showAuthenticatedActions && currentUser && (
                  <Link
                    href="/help"
                    onClick={() => setMobileMenuOpen(false)}
                    className={`flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium transition-colors ${pathname.startsWith("/help") ? "bg-canvas-soft text-ink font-semibold" : "text-ink-secondary hover:text-ink hover:bg-canvas-soft"}`}
                  >
                    <div className="flex items-center gap-2.5">
                      <HelpCircle className={`h-4 w-4 ${pathname.startsWith("/help") ? "text-primary" : "text-ink-muted"}`} />
                      <span>User Manual &amp; Guides</span>
                    </div>
                    {pathname.startsWith("/help") && <span className="h-1.5 w-1.5 rounded-full bg-primary" />}
                  </Link>
                )}
                <Link
                  href="/contact"
                  onClick={() => setMobileMenuOpen(false)}
                  className={`flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium transition-colors ${pathname.startsWith("/contact") ? "bg-canvas-soft text-ink font-semibold" : "text-ink-secondary hover:text-ink hover:bg-canvas-soft"}`}
                >
                  <div className="flex items-center gap-2.5">
                    <Mail className={`h-4 w-4 ${pathname.startsWith("/contact") ? "text-primary" : "text-ink-muted"}`} />
                    <span>Contact &amp; Pilot</span>
                  </div>
                  {pathname.startsWith("/contact") && <span className="h-1.5 w-1.5 rounded-full bg-primary" />}
                </Link>
              </nav>
            ) : (
            <nav className="flex-1 p-3 space-y-1">
              {(!currentUser || (currentUser.role !== "STUDENT" && currentUser.role !== "PARENT")) && (
                <Link
                  href="/"
                  onClick={() => setMobileMenuOpen(false)}
                  className={`flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium transition-colors ${
                    pathname === "/"
                      ? "bg-canvas-soft text-ink font-semibold"
                      : "text-ink-secondary hover:text-ink hover:bg-canvas-soft"
                  }`}
                >
                  <div className="flex items-center gap-2.5">
                    <Home className={`h-4 w-4 ${pathname === "/" ? "text-primary" : "text-ink-muted"}`} />
                    <span>Home</span>
                  </div>
                  {pathname === "/" && <span className="h-1.5 w-1.5 rounded-full bg-primary" />}
                </Link>
              )}

              <Link
                href={`${portalPrefix}/portal`}
                onClick={(e) => {
                  if (isStudent || isParent) {
                    handleStudentNavClick("dashboard", e);
                  } else {
                    setMobileMenuOpen(false);
                  }
                }}
                className={`flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium transition-colors ${
                  isPortalTab
                    ? "bg-canvas-soft text-ink font-semibold"
                    : "text-ink-secondary hover:text-ink hover:bg-canvas-soft"
                }`}
              >
                <div className="flex items-center gap-2.5">
                  <Clock className={`h-4 w-4 ${isPortalTab ? "text-primary" : "text-ink-muted"}`} />
                  <span>Dashboard</span>
                </div>
                {isPortalTab && <span className="h-1.5 w-1.5 rounded-full bg-primary" />}
              </Link>

              {showAuthenticatedActions && currentUser && (
                <>
                  <Link
                    href={`${portalPrefix}/portal?tab=exams`}
                    onClick={(e) => {
                      if (isStudent || isParent) {
                        handleStudentNavClick("exams", e);
                      } else {
                        setMobileMenuOpen(false);
                      }
                    }}
                    className={`flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium transition-colors ${
                      isPastExamsTab
                        ? "bg-canvas-soft text-ink font-semibold"
                        : "text-ink-secondary hover:text-ink hover:bg-canvas-soft"
                    }`}
                  >
                    <div className="flex items-center gap-2.5">
                      <BookOpen className={`h-4 w-4 ${isPastExamsTab ? "text-primary" : "text-ink-muted"}`} />
                      <span>Past Exams & Submissions</span>
                    </div>
                    {isPastExamsTab && (
                      <span className="h-1.5 w-1.5 rounded-full bg-primary" />
                    )}
                  </Link>

                  {showStudyResources && (
                    <Link
                      href="/student/resources"
                      onClick={() => setMobileMenuOpen(false)}
                      className={`flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium transition-colors ${
                        isResourcesTab
                          ? "bg-canvas-soft text-ink font-semibold"
                          : "text-ink-secondary hover:text-ink hover:bg-canvas-soft"
                      }`}
                    >
                      <div className="flex items-center gap-2.5">
                        <Library className={`h-4 w-4 ${isResourcesTab ? "text-primary" : "text-ink-muted"}`} />
                        <span>Study Resources</span>
                      </div>
                      {isResourcesTab && (
                        <span className="h-1.5 w-1.5 rounded-full bg-primary" />
                      )}
                    </Link>
                  )}

                  <Link
                    href={`${portalPrefix}/revaluation`}
                    onClick={() => setMobileMenuOpen(false)}
                    className={`flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium transition-colors ${
                      isRevalTab
                        ? "bg-canvas-soft text-ink font-semibold"
                        : "text-ink-secondary hover:text-ink hover:bg-canvas-soft"
                    }`}
                  >
                    <div className="flex items-center gap-2.5">
                      <RotateCcw className={`h-4 w-4 ${isRevalTab ? "text-primary" : "text-ink-muted"}`} />
                      <span>Revaluations & Appeals</span>
                    </div>
                    {isRevalTab && (
                      <span className="h-1.5 w-1.5 rounded-full bg-primary" />
                    )}
                  </Link>

                  <Link
                    href={`${portalPrefix}/analytics`}
                    onClick={() => setMobileMenuOpen(false)}
                    className={`flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium transition-colors ${
                      isAnalyticsTab
                        ? "bg-canvas-soft text-ink font-semibold"
                        : "text-ink-secondary hover:text-ink hover:bg-canvas-soft"
                    }`}
                  >
                    <div className="flex items-center gap-2.5">
                      <BarChart3 className={`h-4 w-4 ${isAnalyticsTab ? "text-primary" : "text-ink-muted"}`} />
                      <span>Academic Analytics</span>
                    </div>
                    {isAnalyticsTab && (
                      <span className="h-1.5 w-1.5 rounded-full bg-primary" />
                    )}
                  </Link>
                </>
              )}

              {isMounted && currentUser && (
                <Link
                  href="/help"
                  onClick={() => setMobileMenuOpen(false)}
                  className={`flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium transition-colors ${
                    pathname.startsWith("/help")
                      ? "bg-canvas-soft text-ink font-semibold"
                      : "text-ink-secondary hover:text-ink hover:bg-canvas-soft"
                  }`}
                >
                  <div className="flex items-center gap-2.5">
                    <HelpCircle className={`h-4 w-4 ${pathname.startsWith("/help") ? "text-primary" : "text-ink-muted"}`} />
                    <span>User Manual & Guides</span>
                  </div>
                  {pathname.startsWith("/help") && (
                    <span className="h-1.5 w-1.5 rounded-full bg-primary" />
                  )}
                </Link>
              )}

              {isAdminUser && (
                <Link
                  href="/overview"
                  onClick={() => setMobileMenuOpen(false)}
                  className="flex items-center justify-between rounded-md px-3 py-2 text-xs font-semibold text-primary bg-primary/10 hover:bg-primary/15 transition-colors border border-primary/20 mt-1"
                >
                  <div className="flex items-center gap-2.5">
                    <Layers className="h-4 w-4 text-primary" />
                    <span>Administrator Console</span>
                  </div>
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              )}
            </nav>
            )}

            {/* Quick Actions & Utilities */}
            <div className="px-3 pb-3 pt-1 border-t border-hairline space-y-1">
              {/* Visual Theme Toggle */}
              <div className="flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium text-ink-secondary">
                <span className="flex items-center gap-2.5">
                  <span className="h-4 w-4 flex items-center justify-center text-ink-muted text-[13px]">◐</span>
                  <span>Visual Theme</span>
                </span>
                <ThemeToggle size="sm" />
              </div>

              {showAuthenticatedActions && currentUser ? (
                <>
                  {currentUser.role !== "STUDENT" && currentUser.role !== "PARENT" && currentUser.role !== "ROOT_ADMIN" && !currentUser.has_changed_password && (
                    <button
                      type="button"
                      onClick={() => {
                        setMobileMenuOpen(false);
                        setChangePasswordOpen(true);
                      }}
                      className="w-full flex items-center gap-2.5 rounded-md px-3 py-2 text-xs font-medium text-ink-secondary hover:text-ink hover:bg-canvas-soft transition-colors cursor-pointer"
                    >
                      <KeyRound className="h-4 w-4 text-ink-muted" />
                      <span>One-Time Password Setup</span>
                    </button>
                  )}

                  {(currentUser.role === "PARENT" || currentUser.role === "STUDENT") && (
                    <button
                      type="button"
                      onClick={() => {
                        setMobileMenuOpen(false);
                        setReportIssueOpen(true);
                      }}
                      className="w-full flex items-center gap-2.5 rounded-md px-3 py-2 text-xs font-medium text-ink-secondary hover:text-ink hover:bg-canvas-soft transition-colors cursor-pointer"
                    >
                      <LifeBuoy className="h-4 w-4 text-ink-muted" />
                      <span>Report an Issue</span>
                    </button>
                  )}

                  <button
                    type="button"
                    onClick={handleLogout}
                    disabled={signingOut}
                    className="w-full flex items-center gap-2.5 rounded-md px-3 py-2 text-xs font-medium text-[#c93b3b] dark:text-[#f28b82] hover:bg-red-50/70 dark:hover:bg-red-950/30 transition-colors cursor-pointer disabled:opacity-60 disabled:cursor-wait"
                  >
                    {signingOut ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <LogOut className="h-4 w-4" />
                    )}
                    <span>{signingOut ? "Signing Out..." : "Sign Out"}</span>
                  </button>
                </>
              ) : (
                <div className="pt-1.5 space-y-2">
                  <Link
                    href="/auth/login"
                    onClick={() => setMobileMenuOpen(false)}
                    className="w-full btn-glass-primary inline-flex items-center justify-center h-9 px-4 rounded-md text-xs font-medium transition-colors cursor-pointer"
                  >
                    <span>Sign In to Portal</span>
                    <ArrowRight className="h-3.5 w-3.5 ml-1.5" />
                  </Link>
                  <div className="flex items-center justify-between text-[11px] px-1 text-ink-muted">
                    <Link
                      href="/auth/login?role=claim"
                      onClick={() => setMobileMenuOpen(false)}
                      className="hover:text-primary transition-colors underline-offset-2 hover:underline"
                    >
                      Claim Student ID
                    </Link>
                      {isMarketingPage ? (
                      <Link
                        href="/contact"
                        onClick={() => setMobileMenuOpen(false)}
                        className="hover:text-primary transition-colors underline-offset-2 hover:underline"
                      >
                        Request Pilot
                      </Link>
                      ) : isHelpPage || isContactPage ? (
                        <Link
                          href="/contact"
                          onClick={() => setMobileMenuOpen(false)}
                          className="hover:text-primary transition-colors underline-offset-2 hover:underline"
                        >
                          Contact
                        </Link>
                      ) : (
                      <Link
                        href="/help"
                        onClick={() => setMobileMenuOpen(false)}
                        className="hover:text-primary transition-colors underline-offset-2 hover:underline"
                      >
                        Help Center
                      </Link>
                    )}
                  </div>
                </div>
              )}
            </div>

            {/* Footer Status Pill */}
            <div
              className="px-4 py-2.5 border-t border-hairline flex items-center justify-between text-[11px] text-ink-muted bg-canvas-soft"
            >
              <div className="flex items-center gap-1.5">
                <span className="h-1.5 w-1.5 rounded-full bg-accent-green" />
                <span>PaperGrade AI Platform</span>
              </div>
              <span className="font-mono text-[10px]">Academic Pilot</span>
            </div>
          </aside>
        </div>
      )}

      {/* Report Issue Modal */}
      <ReportIssueModal
        isOpen={reportIssueOpen}
        onClose={() => setReportIssueOpen(false)}
      />

      {/* Change Password Modal */}
      <ChangePasswordModal
        isOpen={changePasswordOpen}
        onClose={() => setChangePasswordOpen(false)}
        onSuccess={() => {
          try {
            if (currentUser) {
              const updated = { ...currentUser, has_changed_password: 1 };
              setStoredUser(updated);
              refreshTenancy(updated);
            }
          } catch {}
        }}
        userEmail={currentUser?.email}
      />
    </header>
  );
}
