"use client";

import React, { useEffect, useState, useCallback } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { AlertTriangle, AlertCircle, CheckCircle2, Eye, EyeOff, X } from "lucide-react";
import { useDrawerDrag } from "@/hooks/useDrawerDrag";

export interface ButtonPrimaryProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  children: React.ReactNode;
  size?: "sm" | "md" | "lg";
  isLoading?: boolean;
  icon?: React.ReactNode;
  href?: string;
}

export function ButtonPrimary({
  children,
  size = "md",
  isLoading = false,
  icon,
  className = "",
  disabled,
  href,
  ...props
}: ButtonPrimaryProps) {
  const sizeClasses = {
    sm: "h-8 px-3.5 text-xs font-medium rounded-md",
    md: "h-9 sm:h-10 px-4 text-xs sm:text-sm font-medium rounded-md",
    lg: "h-11 sm:h-12 px-5 text-sm sm:text-base font-medium rounded-md",
  }[size];

  if (href) {
    return (
      <Link
        href={href}
        className={`inline-flex items-center justify-center font-medium btn-glass-primary transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${sizeClasses} ${className}`}
      >
        {icon && <span className="inline-flex items-center mr-1.5 shrink-0">{icon}</span>}
        {children}
      </Link>
    );
  }

  return (
    <button
      className={`inline-flex items-center justify-center font-medium btn-glass-primary transition-colors disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer ${sizeClasses} ${className}`}
      disabled={disabled || isLoading}
      {...props}
    >
      {isLoading ? (
        <svg
          className="animate-spin -ml-0.5 mr-1.5 h-3.5 w-3.5 sm:h-4 sm:w-4 shrink-0 text-white"
          xmlns="http://www.w3.org/2000/svg"
          fill="none"
          viewBox="0 0 24 24"
        >
          <circle
            className="opacity-25"
            cx="12"
            cy="12"
            r="10"
            stroke="currentColor"
            strokeWidth="4"
          ></circle>
          <path
            className="opacity-75"
            fill="currentColor"
            d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
          ></path>
        </svg>
      ) : (
        icon && <span className="inline-flex items-center mr-1.5 shrink-0">{icon}</span>
      )}
      {children}
    </button>
  );
}

export interface ButtonUtilityProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  children: React.ReactNode;
  variant?: "default" | "danger" | "danger-solid" | "ghost";
  size?: "sm" | "md" | "lg";
  isLoading?: boolean;
  icon?: React.ReactNode;
  href?: string;
}

export function ButtonUtility({
  children,
  variant = "default",
  size = "md",
  isLoading = false,
  icon,
  className = "",
  disabled,
  href,
  ...props
}: ButtonUtilityProps) {
  const variantClasses = {
    default: "btn-glass-utility",
    danger: "btn-glass-danger-utility",
    "danger-solid": "btn-glass-danger",
    ghost: "bg-transparent text-ink-secondary hover:text-ink hover:bg-canvas-soft",
  }[variant];

  const sizeClasses = {
    sm: "h-8 px-3.5 text-xs font-medium rounded-md",
    md: "h-9 sm:h-10 px-4 text-xs sm:text-sm font-medium rounded-md",
    lg: "h-11 sm:h-12 px-5 text-sm sm:text-base font-medium rounded-md",
  }[size];

  if (href) {
    return (
      <Link
        href={href}
        className={`inline-flex items-center justify-center font-medium transition-colors ${sizeClasses} ${variantClasses} ${className}`}
      >
        {icon && <span className="inline-flex items-center mr-1.5 shrink-0">{icon}</span>}
        {children}
      </Link>
    );
  }

  return (
    <button
      className={`inline-flex items-center justify-center font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer ${sizeClasses} ${variantClasses} ${className}`}
      disabled={disabled || isLoading}
      {...props}
    >
      {isLoading ? (
        <svg
          className="animate-spin -ml-0.5 mr-1.5 h-3.5 w-3.5 shrink-0 text-current"
          xmlns="http://www.w3.org/2000/svg"
          fill="none"
          viewBox="0 0 24 24"
        >
          <circle
            className="opacity-25"
            cx="12"
            cy="12"
            r="10"
            stroke="currentColor"
            strokeWidth="4"
          ></circle>
          <path
            className="opacity-75"
            fill="currentColor"
            d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
          ></path>
        </svg>
      ) : (
        icon && <span className="inline-flex items-center mr-1.5 shrink-0">{icon}</span>
      )}
      {children}
    </button>
  );
}

export interface FeatureCardProps extends React.HTMLAttributes<HTMLDivElement> {
  children: React.ReactNode;
  hoverable?: boolean;
}

export function FeatureCard({
  children,
  hoverable = false,
  className = "",
  ...props
}: FeatureCardProps) {
  const hasCustomPadding = /\bp(?:-[0-9.]+|x-[0-9.]+|y-[0-9.]+|t-[0-9.]+|b-[0-9.]+|l-[0-9.]+|r-[0-9.]+)\b/.test(className);
  return (
    <div
      className={`bg-surface border border-hairline rounded-lg shadow-notion-card ${hasCustomPadding ? "" : "p-4 sm:p-6"} ${
        hoverable ? "hover:border-[#d0d0d0] dark:hover:border-[#444444] transition-colors" : ""
      } ${className}`}
      {...props}
    >
      {children}
    </div>
  );
}

export interface StatusWellProps extends Omit<React.HTMLAttributes<HTMLDivElement>, "title"> {
  variant?: "amber" | "blue" | "green" | "rose" | "purple" | "neutral";
  icon?: React.ReactNode;
  title: React.ReactNode;
  description?: React.ReactNode;
  badge?: React.ReactNode;
  children?: React.ReactNode;
}

export function StatusWell({
  variant = "neutral",
  icon,
  title,
  description,
  badge,
  children,
  className = "",
  ...props
}: StatusWellProps) {
  const accentBorder = {
    amber: "border-amber-200/80 bg-amber-50/40 dark:bg-[#1d160e]/80 dark:border-[#382613]",
    blue: "border-sky-200/80 bg-sky-50/40 dark:bg-[#0e1724]/80 dark:border-[#1a2d46]",
    green: "border-emerald-200/80 bg-emerald-50/40 dark:bg-[#101d15]/80 dark:border-[#1a3324]",
    rose: "border-rose-200/80 bg-rose-50/40 dark:bg-[#221014]/80 dark:border-[#3f1922]",
    purple: "border-purple-200/80 bg-purple-50/40 dark:bg-[#1a1024]/80 dark:border-[#311c46]",
    neutral: "border-hairline bg-surface",
  }[variant];

  return (
    <div
      className={`flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 p-3.5 rounded-lg border ${accentBorder} ${className}`}
      {...props}
    >
      <div className="flex items-start sm:items-center gap-3 min-w-0">
        {icon && (
          <div className="h-7 w-7 rounded-md bg-canvas-soft border border-hairline flex items-center justify-center text-ink-secondary shrink-0 mt-0.5 sm:mt-0">
            {icon}
          </div>
        )}
        <div className="min-w-0">
          <div className="text-xs font-semibold text-ink flex flex-wrap items-center gap-2">
            {title}
          </div>
          {description && (
            <div className="text-[11px] text-ink-muted mt-0.5 leading-relaxed">
              {description}
            </div>
          )}
          {children && (
            <div className="text-[11px] text-ink-muted mt-0.5 leading-relaxed">
              {children}
            </div>
          )}
        </div>
      </div>
      {badge && <div className="shrink-0 self-start sm:self-auto">{badge}</div>}
    </div>
  );
}

export interface CascadeContainerProps extends React.HTMLAttributes<HTMLDivElement> {
  children: React.ReactNode;
  speed?: "normal" | "fast";
}

export function CascadeContainer({
  children,
  speed = "normal",
  className = "",
  ...props
}: CascadeContainerProps) {
  const groupClass = speed === "fast" ? "cascade-fast" : "cascade-group";
  return (
    <div className={`${groupClass} ${className}`} {...props}>
      {children}
    </div>
  );
}

export function RefetchProgressLine({ isFetching }: { isFetching?: boolean }) {
  const [isMounted, setIsMounted] = useState(false);

  useEffect(() => {
    setIsMounted(true);
  }, []);

  if (!isMounted || !isFetching) return null;

  return createPortal(
    <div
      className="fixed top-0 left-0 right-0 h-0.5 bg-primary/15 overflow-hidden pointer-events-none z-50 animate-in fade-in duration-200"
      aria-hidden="true"
    >
      <div className="h-full bg-primary toast-bar-primary absolute inset-y-0" />
    </div>,
    document.body
  );
}

export type StickerColor =
  | "green"
  | "teal"
  | "sky"
  | "indigo"
  | "purple"
  | "pink"
  | "orange"
  | "brown"
  | "gray"
  | "red";

export interface BadgePillProps {
  label: string;
  color?: StickerColor;
  className?: string;
  rounded?: "md" | "sm" | "full";
}

export function BadgePill({ label, color = "gray", rounded = "md", className = "" }: BadgePillProps) {
  const colorMap: Record<StickerColor, string> = {
    green: "bg-[#edf5f0] text-[#1e613b] border-[#c8e2d2] dark:bg-[#13231a] dark:text-[#86d4a4] dark:border-[#1d3d2a]",
    teal: "bg-[#eaf4f3] text-[#165651] border-[#c4e2df] dark:bg-[#0e2322] dark:text-[#80cbc4] dark:border-[#173d3a]",
    sky: "bg-[#ebf4fa] text-[#1b5380] border-[#c2def1] dark:bg-[#102030] dark:text-[#90caf9] dark:border-[#1d3550]",
    indigo: "bg-[#edf0f9] text-[#2c3e80] border-[#c8d4f0] dark:bg-[#141b30] dark:text-[#9db2f8] dark:border-[#1e2c50]",
    purple: "bg-[#f3eff8] text-[#552e80] border-[#d8c8ed] dark:bg-[#20152e] dark:text-[#c4b5fd] dark:border-[#35204c]",
    pink: "bg-[#fcf0f3] text-[#7f263f] border-[#f4c6d2] dark:bg-[#281318] dark:text-[#f4a7b5] dark:border-[#461e27]",
    orange: "bg-[#faf4ec] text-[#7a4e18] border-[#e8dac5] dark:bg-[#241a10] dark:text-[#e5ad68] dark:border-[#422c17]",
    brown: "bg-[#f4f1ec] text-[#594532] border-[#ded5c7] dark:bg-[#221c17] dark:text-[#d7ba9d] dark:border-[#3a2f26]",
    gray: "bg-zinc-100 text-zinc-700 border-zinc-200/80 dark:bg-white/[0.05] dark:text-zinc-300 dark:border-white/[0.08]",
    red: "bg-[#faeeee] text-[#7c2626] border-[#f0c4c4] dark:bg-[#2a1313] dark:text-[#f28b82] dark:border-[#4a1f1f]",
  };

  const roundedClass = rounded === "full" ? "rounded-full" : rounded === "sm" ? "rounded-sm" : "rounded-md";

  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 ${roundedClass} text-xs font-semibold border whitespace-nowrap ${colorMap[color]} ${className}`}
    >
      {label}
    </span>
  );
}

export interface FormInputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  error?: string;
}

export function FormInput({ label, error, className = "", id, type, ...props }: FormInputProps) {
  const [showPassword, setShowPassword] = useState(false);
  const isPassword = type === "password";
  const actualType = isPassword ? (showPassword ? "text" : "password") : type;
  const inputId = id || (label ? label.toLowerCase().replace(/\s+/g, "-") : undefined);

  return (
    <div className="w-full flex flex-col space-y-1.5">
      {label && (
        <label htmlFor={inputId} className="text-xs font-semibold text-ink-secondary">
          {label}
        </label>
      )}
      <div className="relative w-full">
        <input
          id={inputId}
          type={actualType}
          className={`w-full rounded-xs border border-[#dddddd] dark:border-[#333333] bg-surface px-3 py-1.5 text-sm text-ink placeholder:text-ink-faint focus:border-primary focus:outline-none focus:shadow-notion-card transition-colors ${
            isPassword ? "pr-10" : ""
          } ${error ? "border-red-400 focus:border-red-500" : ""} ${className}`}
          {...props}
        />
        {isPassword && (
          <button
            type="button"
            onClick={() => setShowPassword((prev) => !prev)}
            tabIndex={-1}
            className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-ink-muted hover:text-ink transition-colors cursor-pointer rounded-xs focus:outline-none"
            title={showPassword ? "Hide password" : "Show password"}
            aria-label={showPassword ? "Hide password" : "Show password"}
          >
            {showPassword ? (
              <EyeOff className="h-4 w-4 text-ink-muted hover:text-ink" />
            ) : (
              <Eye className="h-4 w-4 text-ink-muted hover:text-ink" />
            )}
          </button>
        )}
      </div>
      {error && <span className="text-xs text-red-500">{error}</span>}
    </div>
  );
}

export interface ModalCardProps {
  isOpen?: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
  maxWidth?: string;
  className?: string;
  preventBackdropClose?: boolean;
  disableClose?: boolean;
  disableDrag?: boolean;
}

export function ModalCard({
  isOpen = true,
  onClose,
  title,
  children,
  maxWidth = "max-w-lg",
  className = "",
  preventBackdropClose = false,
  disableClose = false,
  disableDrag = false,
}: ModalCardProps) {
  const [mounted, setMounted] = useState(false);
  const [isRendered, setIsRendered] = useState(isOpen);
  const [isExiting, setIsExiting] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  const resetStylesRef = React.useRef<() => void>(() => {});
  const prevIsOpenRef = React.useRef<boolean>(false);

  const handleRequestClose = useCallback((fromDrag?: any) => {
    if (disableClose || isExiting) return;
    if (fromDrag === true) {
      onClose();
      setIsRendered(false);
      return;
    }
    // Clean up any gesture inline styles so CSS exit animation takes over cleanly
    resetStylesRef.current();
    setIsExiting(true);
    setTimeout(() => {
      onClose();
      setIsRendered(false);
      setIsExiting(false);
    }, 340);
  }, [disableClose, isExiting, onClose]);

  const { sheetRef, backdropRef, handleProps, resetStyles } = useDrawerDrag({
    onClose: handleRequestClose,
    disabled: disableClose || disableDrag,
  });

  resetStylesRef.current = resetStyles;

  useEffect(() => {
    if (isOpen && !prevIsOpenRef.current) {
      setIsRendered(true);
      setIsExiting(false);
      resetStyles();
    } else if (isOpen && !isRendered) {
      setIsRendered(true);
      setIsExiting(false);
    } else if (!isOpen && isRendered) {
      resetStyles();
      setIsExiting(true);
      const timer = setTimeout(() => {
        setIsRendered(false);
        setIsExiting(false);
      }, 340);
      prevIsOpenRef.current = isOpen;
      return () => clearTimeout(timer);
    }
    prevIsOpenRef.current = isOpen;
  }, [isOpen, isRendered, resetStyles]);

  // Lock body scroll and handle Escape key while modal is open
  useEffect(() => {
    if (!isRendered || !mounted) return;

    const originalOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !disableClose) {
        handleRequestClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);

    return () => {
      document.body.style.overflow = originalOverflow;
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [isRendered, mounted, disableClose, handleRequestClose]);

  if (!isRendered || !mounted) return null;

  const handleBackdropClick = (e: React.MouseEvent) => {
    if (preventBackdropClose || disableClose || isExiting) {
      // Prevent accidental dismissal of modal on outside click
      return;
    }
    handleRequestClose();
  };

  return createPortal(
    <div className="fixed inset-0 z-[100] flex items-end sm:items-center justify-center p-0 sm:p-4 overflow-hidden pointer-events-auto">
      <div
        ref={backdropRef}
        className={`fixed inset-0 bg-black/45 ${
          isExiting ? "animate-modal-backdrop-out" : "animate-modal-backdrop-in"
        }`}
        onClick={handleBackdropClick}
        aria-hidden="true"
      />
      <div
        ref={sheetRef}
        className={`relative w-full ${maxWidth} max-h-[92vh] sm:max-h-[88vh] flex flex-col bg-surface rounded-t-lg sm:rounded-lg shadow-notion-modal border-t border-x sm:border border-hairline z-10 overflow-hidden overscroll-contain ${
          isExiting ? "animate-drawer-out" : "animate-drawer-in"
        } ${className}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="modal-card-title"
      >
        {/* Mobile Drawer Drag Handle Pill */}
        <div
          {...handleProps}
          data-drawer-handle="true"
          className="sm:hidden w-full flex items-center justify-center pt-3 pb-2 cursor-grab active:cursor-grabbing touch-none select-none shrink-0"
          title="Drag down to close"
          aria-label="Drag down to close"
        >
          <div className="w-12 h-1.5 bg-ink-muted/30 hover:bg-ink-muted/50 rounded-full transition-colors pointer-events-none" />
        </div>

        {/* Sticky Header */}
        <div className="flex items-center justify-between px-3.5 py-2.5 sm:px-5 sm:py-3.5 border-b border-hairline bg-surface shrink-0">
          <h2 id="modal-card-title" className="notion-section-title text-sm sm:text-base font-bold text-ink truncate pr-2">
            {title}
          </h2>
          {!disableClose && (
            <button
              type="button"
              onClick={handleRequestClose}
              className="hidden sm:inline-flex items-center justify-center text-ink-muted hover:text-ink p-1 rounded-md hover:bg-canvas-soft transition-colors cursor-pointer shrink-0"
              title="Close modal"
              aria-label="Close modal"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>
        {/* Scrollable Content Body */}
        <div className="overflow-y-auto px-3.5 py-3 sm:px-5 sm:py-4 flex-1 flex flex-col min-h-0 overscroll-contain">
          {children}
        </div>
      </div>
    </div>,
    document.body
  );
}

export * from "./Skeleton";
export { useConfirm, ConfirmProvider } from "@/lib/ConfirmContext";
export type { ConfirmOptions, ConfirmVariant } from "@/lib/ConfirmContext";

export interface ConfirmModalProps {
  isOpen: boolean;
  onClose: () => void;
  onConfirm: () => void;
  title?: string;
  message: string;
  confirmText?: string;
  cancelText?: string;
  variant?: "danger" | "warning" | "primary" | "info";
  destructive?: boolean;
}

export function ConfirmModal({
  isOpen,
  onClose,
  onConfirm,
  title = "Confirmation",
  message,
  confirmText = "Confirm",
  cancelText = "Cancel",
  variant = "primary",
  destructive = false,
}: ConfirmModalProps) {
  const [mounted, setMounted] = useState(false);
  const [isRendered, setIsRendered] = useState(isOpen);
  const [isExiting, setIsExiting] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (isOpen) {
      setIsRendered(true);
      setIsExiting(false);
    } else if (isRendered) {
      setIsExiting(true);
      const timer = setTimeout(() => {
        setIsRendered(false);
        setIsExiting(false);
      }, 340);
      return () => clearTimeout(timer);
    }
  }, [isOpen, isRendered]);

  const handleRequestClose = useCallback(() => {
    if (isExiting) return;
    setIsExiting(true);
    setTimeout(() => {
      onClose();
      setIsRendered(false);
      setIsExiting(false);
    }, 340);
  }, [isExiting, onClose]);

  const handleRequestConfirm = useCallback(() => {
    if (isExiting) return;
    setIsExiting(true);
    setTimeout(() => {
      onConfirm();
      setIsRendered(false);
      setIsExiting(false);
    }, 340);
  }, [isExiting, onConfirm]);

  useEffect(() => {
    if (!isRendered || !mounted) return;
    const originalOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        handleRequestClose();
      } else if (e.key === "Enter") {
        e.preventDefault();
        handleRequestConfirm();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      document.body.style.overflow = originalOverflow;
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [isRendered, mounted, handleRequestClose, handleRequestConfirm]);

  if (!isRendered || !mounted) return null;

  const isDanger = variant === "danger" || destructive;
  const isWarning = variant === "warning";

  let icon = <AlertCircle className="h-5 w-5 text-primary" />;
  let iconBgClass = "bg-primary/10 text-primary border border-primary/20";
  let confirmBtnClass = "bg-primary hover:bg-primary-active text-on-primary";

  if (isDanger) {
    icon = <AlertTriangle className="h-5 w-5 text-red-600 dark:text-red-400" />;
    iconBgClass = "bg-red-50 text-red-600 border border-red-200/70";
    confirmBtnClass = "bg-red-600 hover:bg-red-700 text-white";
  } else if (isWarning) {
    icon = <AlertTriangle className="h-5 w-5 text-amber-600 dark:text-amber-400" />;
    iconBgClass = "bg-amber-50 text-amber-600 border border-amber-200/70";
    confirmBtnClass = "bg-amber-600 hover:bg-amber-700 text-white";
  }

  return createPortal(
    <div
      className={`fixed inset-0 z-[120] flex items-center justify-center p-3 sm:p-4 ${
        isExiting ? "animate-modal-backdrop-out" : "animate-modal-backdrop-in"
      }`}
      role="dialog"
      aria-modal="true"
    >
      <div
        className="fixed inset-0 bg-black/45 transition-opacity"
        onClick={handleRequestClose}
        aria-hidden="true"
      />
      <div
        className={`relative w-full max-w-md bg-surface rounded-lg shadow-notion-modal border border-hairline z-10 overflow-hidden p-5 sm:p-6 space-y-4 ${
          isExiting ? "animate-modal-content-out" : "animate-modal-content-in"
        }`}
      >
        <div className="flex items-start gap-3.5">
          <div className={`flex h-10 w-10 items-center justify-center rounded-lg shrink-0 ${iconBgClass}`}>
            {icon}
          </div>
          <div className="space-y-1.5 min-w-0 flex-1">
            <h3 className="text-base font-bold text-ink leading-tight">{title}</h3>
            <p className="text-xs sm:text-sm text-ink-muted leading-relaxed">{message}</p>
          </div>
        </div>
        <div className="flex flex-col-reverse sm:flex-row items-stretch sm:items-center justify-end gap-2 pt-3 border-t border-hairline">
          <button
            type="button"
            onClick={handleRequestClose}
            className="px-3.5 py-2 sm:py-1.5 rounded-md border border-hairline bg-surface hover:bg-canvas-soft text-ink-secondary hover:text-ink text-xs sm:text-sm font-medium transition-colors cursor-pointer"
          >
            {cancelText}
          </button>
          <button
            type="button"
            onClick={handleRequestConfirm}
            autoFocus
            className={`px-4 py-2 sm:py-1.5 rounded-md text-xs sm:text-sm font-medium transition-colors cursor-pointer ${confirmBtnClass}`}
          >
            {confirmText}
          </button>
        </div>
      </div>
    </div>,
    document.body
  );
}

export { MathText, hasLatexMath, parseLatexTokens } from "./MathText";
export type { MathTextProps } from "./MathText";

export { KatexTextarea } from "./KatexTextarea";
export type { KatexTextareaProps } from "./KatexTextarea";

export { AppleNumberStepper } from "./AppleNumberStepper";
export type { AppleNumberStepperProps } from "./AppleNumberStepper";

export { AppleSelect } from "./AppleSelect";
export type { AppleSelectProps, AppleSelectOption } from "./AppleSelect";

export { PageBackBar } from "./PageBackBar";
export type { PageBackBarProps } from "./PageBackBar";

export { AnimatedNumber, AnimatedMetricValue, NumberFlowGroup } from "./AnimatedNumber";
export type { AnimatedNumberProps, AnimatedMetricValueProps } from "./AnimatedNumber";




