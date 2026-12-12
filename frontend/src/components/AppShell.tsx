"use client";

import React from "react";
import { NotificationProvider } from "@/lib/NotificationContext";
import { BannerProvider } from "@/lib/BannerContext";
import { TenantProvider } from "@/lib/TenantContext";
import { BreadcrumbProvider } from "@/lib/BreadcrumbContext";
import { ToastProvider } from "@/lib/ToastContext";
import { ConfirmProvider } from "@/lib/ConfirmContext";
import { NavigationProgressBar } from "@/components/NavigationProgressBar";
import { RouteGuard } from "@/components/RouteGuard";
import { ChatAssistantWidget } from "@/components/chat/ChatAssistantWidget";
import { UpdateBannerHost } from "@/components/banners/UpdateBannerHost";

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <ToastProvider>
      <ConfirmProvider>
        <TenantProvider>
          <NotificationProvider>
            <BannerProvider>
              <BreadcrumbProvider>
                <NavigationProgressBar />
                <RouteGuard>{children}</RouteGuard>
                <UpdateBannerHost />
                <ChatAssistantWidget />
              </BreadcrumbProvider>
            </BannerProvider>
          </NotificationProvider>
        </TenantProvider>
      </ConfirmProvider>
    </ToastProvider>
  );
}
