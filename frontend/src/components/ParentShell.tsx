"use client";

import React, { useEffect, useState } from "react";
import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bell, GraduationCap, Loader2, LogOut, Menu, Settings, X } from "lucide-react";
import { getStoredUser } from "@/lib/api";
import { useTenant } from "@/lib/TenantContext";
import { ThemeToggle } from "@/lib/ThemeContext";
import { useSlideDrawer } from "@/hooks/useSlideDrawer";
import { useNotifications } from "@/lib/NotificationContext";
import { NotificationDrawer } from "@/components/NotificationDrawer";
import { PersonAvatar } from "@/components/PersonAvatar";

const NAV_ITEMS = [
  { href: "/parent/portal", label: "My Child's Results", icon: GraduationCap },
  { href: "/parent/settings", label: "Account & Settings", icon: Settings },
];

export function ParentShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { logout } = useTenant();
  const { unreadCount, openDrawer } = useNotifications();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [parent, setParent] = useState<any>(null);
  const { isRendered, isVisible } = useSlideDrawer(mobileOpen, 320);

  useEffect(() => {
    setParent(getStoredUser());
  }, []);

  useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  const handleSignOut = () => {
    if (signingOut) return;
    setSigningOut(true);
    logout();
  };

  const navLinks = (
    <nav className="flex-1 p-3 space-y-1">
      {NAV_ITEMS.map((item) => {
        const Icon = item.icon;
        const active = pathname.startsWith(item.href);
        return (
          <Link
            key={item.href}
            href={item.href}
            onClick={() => setMobileOpen(false)}
            className={`flex items-center gap-2.5 rounded-md px-2.5 py-2 text-xs font-medium border transition-colors ${
              active
                ? "bg-canvas-soft text-ink font-semibold border-hairline"
                : "text-ink-secondary hover:text-ink hover:bg-canvas-soft/70 border-transparent"
            }`}
          >
            <Icon className={`h-4 w-4 shrink-0 ${active ? "text-primary" : "text-ink-muted"}`} />
            <span className="truncate">{item.label}</span>
          </Link>
        );
      })}
    </nav>
  );

  const sidebarBody = (
    <div className="flex flex-col h-full bg-surface">
      <div className="flex items-center justify-between h-14 px-3 border-b border-hairline shrink-0">
        <Link href="/parent/portal" className="flex items-center gap-2.5 min-w-0">
          <div className="relative flex h-7 w-7 items-center justify-center shrink-0">
            <Image src="/logo-icon.png" alt="PaperGrade AI" width={28} height={28} className="h-7 w-7 object-contain" />
          </div>
          <div className="flex flex-col min-w-0 leading-tight">
            <span className="text-xs font-bold tracking-tight text-ink">
              PaperGrade <span className="text-primary font-semibold">AI</span>
            </span>
            <span className="text-[10px] text-ink-faint truncate">Parent Portal</span>
          </div>
        </Link>
        <button
          type="button"
          onClick={() => setMobileOpen(false)}
          className="md:hidden p-1.5 rounded-md text-ink-muted hover:text-ink hover:bg-canvas-soft"
          aria-label="Close menu"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {navLinks}

      <div className="p-3 border-t border-hairline bg-canvas-soft/50 space-y-2 shrink-0">
        <div className="flex items-center justify-between px-1 py-1 text-[11px] text-ink-muted">
          <span className="flex items-center gap-1.5">
            <PersonAvatar name={parent?.full_name} src={parent?.google_picture} size={22} />
            <span className="truncate max-w-[110px]">{parent?.full_name || "Parent"}</span>
          </span>
          <ThemeToggle size="sm" />
        </div>
        <button
          type="button"
          onClick={handleSignOut}
          disabled={signingOut}
          className="w-full flex items-center justify-center gap-2 py-2 px-3 rounded-md notion-btn-danger text-xs font-medium transition-colors cursor-pointer disabled:opacity-60 disabled:cursor-wait"
        >
          {signingOut ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <LogOut className="h-3.5 w-3.5" />}
          <span>{signingOut ? "Signing Out..." : "Sign Out"}</span>
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-canvas-soft text-ink selection:bg-primary selection:text-white">
      <aside className="hidden md:flex flex-col h-screen sticky top-0 shrink-0 w-60 z-30 border-r border-hairline">
        {sidebarBody}
      </aside>

      <div className="flex-1 flex flex-col min-w-0">
        <header className="md:hidden sticky top-0 z-40 flex h-14 items-center justify-between gap-3 border-b border-hairline bg-surface px-3">
          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            className="p-1.5 rounded-md text-ink-muted hover:text-ink hover:bg-canvas-soft"
            aria-label="Open navigation menu"
          >
            <Menu className="h-5 w-5" />
          </button>
          <Link href="/parent/portal" className="flex items-center gap-2 min-w-0">
            <Image src="/logo-icon.png" alt="" width={24} height={24} className="h-6 w-6 object-contain" />
            <span className="text-sm font-bold tracking-tight text-ink truncate">
              PaperGrade <span className="text-primary font-semibold">AI</span>
            </span>
          </Link>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={openDrawer}
              className="relative p-1.5 rounded-md text-ink-muted hover:text-ink hover:bg-canvas-soft transition-colors"
              aria-label="Open Notifications"
              title="Notifications"
            >
              <Bell className="h-4 w-4" />
              {unreadCount > 0 && (
                <span className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full bg-primary text-[10px] font-bold text-white flex items-center justify-center">
                  {unreadCount > 99 ? "99+" : unreadCount}
                </span>
              )}
            </button>
            <Link href="/parent/settings" aria-label="Account settings" className="shrink-0">
              <PersonAvatar name={parent?.full_name} src={parent?.google_picture} size={28} />
            </Link>
          </div>
        </header>

        {/* Desktop Header Bar with Bell */}
        <header className="hidden md:flex sticky top-0 z-30 h-14 items-center justify-end gap-3 border-b border-hairline bg-surface/90 backdrop-blur-sm px-6">
          <button
            type="button"
            onClick={openDrawer}
            className="relative p-2 rounded-md text-ink-muted hover:text-ink hover:bg-canvas-soft transition-colors"
            aria-label="Open Notifications"
            title="Notifications"
          >
            <Bell className="h-4 w-4" />
            {unreadCount > 0 && (
              <span className="absolute top-0.5 right-0.5 min-w-[16px] h-4 px-1 rounded-full bg-primary text-[10px] font-bold text-white flex items-center justify-center">
                {unreadCount > 99 ? "99+" : unreadCount}
              </span>
            )}
          </button>
          <Link href="/parent/settings" aria-label="Account settings" className="shrink-0">
            <PersonAvatar name={parent?.full_name} src={parent?.google_picture} size={28} />
          </Link>
        </header>

        <main className="flex-1 w-full min-w-0">{children}</main>

        <footer className="border-t border-hairline bg-canvas-soft px-4 py-4 text-xs text-ink-muted">
          <div className="mx-auto max-w-5xl flex flex-col sm:flex-row items-center justify-between gap-2 text-center sm:text-left">
            <p>PaperGrade AI • High-Integrity Academic Evaluation</p>
            <div className="flex items-center gap-3">
              <Link href="/privacy" className="hover:text-ink transition-colors">
                Privacy Policy
              </Link>
              <Link href="/terms" className="hover:text-ink transition-colors">
                Terms of Service
              </Link>
            </div>
          </div>
        </footer>
      </div>

      {isRendered && (
        <div className="fixed inset-0 z-[60] md:hidden" role="dialog" aria-modal="true" aria-label="Parent navigation">
          <div
            className={`fixed inset-0 bg-black/40 transition-opacity duration-300 ${isVisible ? "opacity-100" : "opacity-0"}`}
            onClick={() => setMobileOpen(false)}
            aria-hidden="true"
          />
          <aside
            className={`fixed inset-y-0 left-0 w-64 max-w-[80vw] h-[100dvh] border-r border-hairline bg-surface shadow-notion-modal transition-transform duration-300 ${
              isVisible ? "translate-x-0" : "-translate-x-full"
            }`}
          >
            {sidebarBody}
          </aside>
        </div>
      )}

      <NotificationDrawer />
    </div>
  );
}
