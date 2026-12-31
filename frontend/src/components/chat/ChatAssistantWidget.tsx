"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import dynamic from "next/dynamic";
import { usePathname, useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, BookOpen, Check, Copy, FileText, Flag, History, Lock, Plus, Send, Sparkles, X } from "lucide-react";
import { api, API_BASE, getAuthToken, getStoredUser } from "@/lib/api";
import { useSlideDrawer } from "@/hooks/useSlideDrawer";
import { useDrawerDrag } from "@/hooks/useDrawerDrag";
import { useToast } from "@/lib/ToastContext";
import { LiquidGlass } from "@/components/ui/liquid-glass";
import { Skeleton } from "@/components/ui";
import ArtifactRenderer from "@/components/chat/artifacts/ArtifactRenderer";
import VoiceMicButton, { type VoiceMicHandle } from "@/components/chat/VoiceMicButton";
import { RichMarkdown } from "@/components/chat/ChatMarkdown";
import { SuggestedPromptChips, type SuggestedChip } from "@/components/chat/SuggestedPromptChips";
import { CitationPdfSlidePane } from "@/components/chat/CitationPdfSlidePane";
import { isArtifact, type Artifact } from "@/components/chat/artifacts/types";
import type { MarkReportPreset } from "@/components/ReportIssueModal";
interface ChatSource {
  title: string;
  doc_type?: string;
  document_id?: string | null;
  page_number?: number | null;
  page_count?: number | null;
  score?: number;
  citation_excerpt?: string | null;
  can_open_pdf?: boolean;
  href?: string;
  question_id?: string;
  student_name?: string;
}

interface ChatMsg {
  id: string;
  sender: "USER" | "ASSISTANT";
  text: string;
  artifacts?: Artifact[];
  sources?: ChatSource[];
  userMessageId?: string;
  assistantMessageId?: string;
}

const ReportIssueModal = dynamic(
  () => import("@/components/ReportIssueModal").then((mod) => mod.ReportIssueModal),
  { ssr: false }
);

function StreamingWords({ text }: { text: string }) {
  const words = text.split(/\s+/).filter(Boolean);
  return (
    <span>
      {words.map((w, i) => (
        <span
          key={i}
          className="inline-block mr-1 opacity-0"
          style={{
            animation: "geminiWordIn 0.38s cubic-bezier(0.16, 1, 0.3, 1) forwards",
            animationDelay: `${Math.min(i * 0.032, 1.8)}s`,
          }}
        >
          {w}
        </span>
      ))}
    </span>
  );
}

const MAX_INPUT_HEIGHT = 112;
// Language toggle + mic + send = 100px at rest; this is only the pre-measure
// fallback for the first frame, so it must never be narrower than the cluster.
const INPUT_RESERVED_RIGHT = 112;

function CopyResponseButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    },
    []
  );

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      if (timerRef.current) clearTimeout(timerRef.current);
      timerRef.current = setTimeout(() => setCopied(false), 1600);
    } catch {
      // Clipboard can be blocked; leave the button unchanged.
    }
  }, [text]);

  return (
    <button
      type="button"
      onClick={handleCopy}
      aria-label={copied ? "Response copied" : "Copy response"}
      title={copied ? "Copied" : "Copy response"}
      className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] text-ink-faint transition-colors hover:bg-canvas-soft hover:text-ink active:scale-95"
    >
      {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
      <span>{copied ? "Copied" : "Copy"}</span>
    </button>
  );
}

function ChatSourcesStrip({
  sources,
  onNavigate,
  onOpenCitation,
}: {
  sources: ChatSource[];
  onNavigate: (href: string) => void;
  onOpenCitation?: (src: ChatSource) => void;
}) {
  const [showAll, setShowAll] = useState(false);
  const visible = showAll ? sources : sources.slice(0, 3);
  return (
    <div className="flex flex-wrap items-center gap-1.5 pt-0.5 px-0.5">
      <span className="text-[10px] font-medium text-ink-faint mr-0.5">Sources:</span>
      {visible.map((src, idx) => {
        const docType = (src.doc_type || "").toUpperCase();
        const isTextbook = docType === "TEXTBOOK";
        const isPaper = docType === "PAPER";
        const clickableHref = src.href && src.href.startsWith("/") ? src.href : null;
        const canSlidePdf = Boolean(
          onOpenCitation &&
            src.can_open_pdf &&
            src.document_id &&
            src.page_number
        );
        const labelTitle = src.page_number
          ? `${src.title} (Page ${src.page_number})`
          : src.title;
        if (canSlidePdf) {
          return (
            <button
              key={`${src.document_id || src.title}-${src.page_number ?? "none"}-${idx}`}
              type="button"
              onClick={() => onOpenCitation!(src)}
              title={`Preview ${labelTitle}`}
              className="inline-flex items-center gap-1 rounded-md border border-hairline bg-canvas-soft px-2 py-0.5 text-[10px] text-ink-secondary max-w-[260px] cursor-pointer transition-colors hover:border-primary/40 hover:bg-primary/5 hover:text-ink active:scale-[0.98]"
            >
              <BookOpen className="h-2.5 w-2.5 text-primary shrink-0" />
              <span className="truncate">{src.title}</span>
              {src.page_number ? (
                <span className="font-mono text-ink-muted shrink-0">p.{src.page_number}</span>
              ) : null}
              <span className="text-primary/80 shrink-0" aria-hidden="true">→</span>
            </button>
          );
        }
        if (clickableHref) {
          return (
            <button
              key={`${src.title}-${src.page_number ?? "none"}-${clickableHref}-${idx}`}
              type="button"
              onClick={() => onNavigate(clickableHref)}
              title={`Open ${labelTitle}`}
              className="inline-flex items-center gap-1 rounded-md border border-hairline bg-canvas-soft px-2 py-0.5 text-[10px] text-ink-secondary max-w-[260px] cursor-pointer transition-colors hover:border-primary/40 hover:bg-primary/5 hover:text-ink active:scale-[0.98]"
            >
              <FileText className={`h-2.5 w-2.5 shrink-0 ${isPaper ? "text-primary" : "text-ink-muted"}`} />
              <span className="truncate">{src.title}</span>
              {src.page_number ? (
                <span className="font-mono text-ink-muted shrink-0">p.{src.page_number}</span>
              ) : null}
              <span className="text-primary/80 shrink-0" aria-hidden="true">→</span>
            </button>
          );
        }
        return (
          <span
            key={`${src.title}-${src.page_number ?? "none"}-${idx}`}
            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-canvas-soft px-2 py-0.5 text-[10px] text-ink-secondary max-w-[260px]"
            title={labelTitle}
          >
            {isTextbook ? (
              <BookOpen className="h-2.5 w-2.5 text-primary shrink-0" />
            ) : (
              <FileText className="h-2.5 w-2.5 text-ink-muted shrink-0" />
            )}
            <span className="truncate">{src.title}</span>
            {src.page_number ? (
              <span className="font-mono text-ink-muted shrink-0">p.{src.page_number}</span>
            ) : null}
          </span>
        );
      })}
      {sources.length > 3 && (
        <button
          type="button"
          onClick={() => setShowAll((prev) => !prev)}
          className="text-[10px] font-medium text-primary hover:underline px-1 cursor-pointer"
        >
          {showAll ? "Less" : `+${sources.length - 3} more`}
        </button>
      )}
    </div>
  );
}

const ChatMessageBubble = React.memo(function ChatMessageBubble({
  msg,
  isStreaming,
  animateWelcome = false,
  onNavigate,
  onOpenCitation,
  onReport,
}: {
  msg: ChatMsg;
  isStreaming: boolean;
  animateWelcome?: boolean;
  onNavigate: (href: string) => void;
  onOpenCitation?: (src: ChatSource) => void;
  onReport?: (msg: ChatMsg) => void;
}) {
  const bubbleAnim =
    msg.id === "welcome" && !animateWelcome
      ? undefined
      : msg.sender === "USER"
        ? "chatBubbleRise 0.36s cubic-bezier(0.22, 1, 0.36, 1)"
        : "geminiWordIn 0.28s cubic-bezier(0.16, 1, 0.3, 1)";
  return (
    <div
      data-user-turn={msg.sender === "USER" ? "true" : undefined}
      className={`flex ${msg.sender === "USER" ? "justify-end origin-bottom-right" : "justify-start"}`}
      style={bubbleAnim ? { animation: bubbleAnim } : undefined}
    >
      <div
        className={`flex min-w-0 flex-col gap-1 ${
          msg.sender === "USER" ? "max-w-[85%] items-end" : "w-full items-stretch"
        }`}
      >
        {msg.text ? (
          <div
            className={`leading-relaxed min-w-0 ${
              msg.sender === "USER"
                ? "max-w-full rounded-2xl px-3.5 py-2.5 bg-canvas-soft border border-hairline text-ink"
                : "w-full max-w-full overflow-hidden px-0.5 py-1 text-ink-secondary"
            }`}
          >
            {msg.sender === "ASSISTANT" ? (
              isStreaming || Boolean(animateWelcome) ? (
                <StreamingWords text={msg.text} />
              ) : (
                <RichMarkdown text={msg.text} onNavigate={onNavigate} />
              )
            ) : (
              msg.text
            )}
          </div>
        ) : null}
        {msg.sender === "ASSISTANT" && msg.artifacts && msg.artifacts.length > 0 ? (
          <ArtifactRenderer artifacts={msg.artifacts} onNavigate={onNavigate} />
        ) : null}
        {msg.sender === "ASSISTANT" && msg.sources && msg.sources.length > 0 && !isStreaming ? (
          <ChatSourcesStrip
            sources={msg.sources}
            onNavigate={onNavigate}
            onOpenCitation={onOpenCitation}
          />
        ) : null}
        {msg.sender === "ASSISTANT" && msg.text && !isStreaming && msg.id !== "welcome" ? (
          <div className="flex items-center justify-start gap-1 px-0.5">
            <CopyResponseButton text={msg.text} />
            {onReport && msg.assistantMessageId ? (
              <button
                type="button"
                onClick={() => onReport(msg)}
                aria-label="Report this answer"
                title="Report this answer"
                className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] text-ink-faint transition-colors hover:bg-canvas-soft hover:text-ink active:scale-95"
              >
                <Flag className="h-3.5 w-3.5" />
                <span>Report</span>
              </button>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
});

export const ChatAssistantWidget = React.memo(function ChatAssistantWidget() {
  const router = useRouter();
  const pathname = usePathname() || "";
  const [mounted, setMounted] = useState(false);
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    setMounted(true);
  }, []);
  const [sessionLocked, setSessionLocked] = useState(false);
  const [examLock, setExamLock] = useState<{
    title?: string;
    message?: string;
    unlocksAt?: string;
  } | null>(null);
  const isExamLocked = examLock !== null;
  const [open, setOpen] = useState(false);
  const [peekCollapsed, setPeekCollapsed] = useState(false);
  const [showScrollDown, setShowScrollDown] = useState(false);
  const [voiceLevel, setVoiceLevel] = useState(0);
  const [voiceRecording, setVoiceRecording] = useState(false);
  const [vvRect, setVvRect] = useState<{ top: number; height: number } | null>(null);
  const baseSheetHeightRef = useRef<number | null>(null);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [sessionId, setSessionId] = useState<string | undefined>(undefined);
  const [reportPreset, setReportPreset] = useState<MarkReportPreset | null>(null);
  const [streamingMsgId, setStreamingMsgId] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const [activeCitation, setActiveCitation] = useState<ChatSource | null>(null);
  const queryClient = useQueryClient();
  const { data: sessions = [], isLoading: sessionsLoading } = useQuery<
    Array<{ id: string; title: string; updated_at: string }>
  >({
    queryKey: ["chat-sessions"],
    queryFn: async () => {
      const token = getAuthToken();
      const res = await fetch(`${API_BASE}/api/chat/sessions`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) return [];
      const data = await res.json();
      return data.sessions || [];
    },
    enabled: enabled && open && showHistory,
    staleTime: 30_000,
  });
  const { toast } = useToast();
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const micRef = useRef<VoiceMicHandle | null>(null);

  const [expandedComposer, setExpandedComposer] = useState(false);
  const [controlsWidth, setControlsWidth] = useState(0);
  const mirrorRef = useRef<HTMLDivElement | null>(null);
  const controlsRef = useRef<HTMLDivElement | null>(null);
  const pendingRevealRef = useRef(false);
  const followStreamRef = useRef(true);
  const programmaticScrollUntilRef = useRef(0);

  // The language toggle + mic + send cluster is absolutely positioned, so the
  // textarea must reserve its real width (not a guessed constant), otherwise the
  // last line slides under the "EN" toggle instead of wrapping around it. The
  // sheet only mounts a frame after `open` flips (useSlideDrawer), so an effect
  // keyed on `open` measured a null node and never re-ran; a callback ref
  // measures the moment the cluster actually mounts.
  const controlsObserverRef = useRef<ResizeObserver | null>(null);
  const setControlsRef = useCallback((node: HTMLDivElement | null) => {
    controlsRef.current = node;
    controlsObserverRef.current?.disconnect();
    controlsObserverRef.current = null;
    if (!node) {
      setControlsWidth(0);
      return;
    }
    const update = () => setControlsWidth(node.offsetWidth);
    update();
    if (typeof ResizeObserver !== "undefined") {
      const observer = new ResizeObserver(update);
      observer.observe(node);
      controlsObserverRef.current = observer;
    }
  }, []);
  useEffect(() => () => controlsObserverRef.current?.disconnect(), []);

  // Grow/shrink the textarea from a hidden mirror so height can transition
  // smoothly in both directions (scrollHeight alone cannot measure shrink).
  useEffect(() => {
    const el = textareaRef.current;
    const mirror = mirrorRef.current;
    if (!el || !mirror) return;
    const width = el.clientWidth;
    if (width <= 0) return;

    const reservedRight = controlsWidth > 0 ? controlsWidth + 8 : INPUT_RESERVED_RIGHT;
    const reservedWidth = Math.max(40, width - reservedRight);
    mirror.style.width = `${reservedWidth}px`;
    mirror.textContent = "\u200b";
    const singleLine = mirror.scrollHeight;

    mirror.textContent = `${input}\u200b`;
    const expanded = mirror.scrollHeight > singleLine + 1;
    setExpandedComposer(expanded);

    mirror.style.width = `${expanded ? width : reservedWidth}px`;
    const contentHeight = mirror.scrollHeight;
    const target = Math.min(Math.max(contentHeight, singleLine), MAX_INPUT_HEIGHT);
    el.style.height = `${target}px`;
    el.style.overflowY = contentHeight > MAX_INPUT_HEIGHT ? "auto" : "hidden";
  }, [input, controlsWidth]);

  const [messages, setMessages] = useState<ChatMsg[]>([
    {
      id: "welcome",
      sender: "ASSISTANT",
      text: "Hi, I'm Mark! Ask me about exam performance, lost marks, or PaperGrade policies.",
    },
  ]);
  const [suggestedChips, setSuggestedChips] = useState<SuggestedChip[]>([]);
  const [loadingChips, setLoadingChips] = useState(false);
  const [chipSeed, setChipSeed] = useState(0);

  const loadSuggestions = useCallback(
    async (seedOverride?: number) => {
      if (!getAuthToken() || !enabled || examLock) return;
      setLoadingChips(true);
      try {
        let seen: string[] = [];
        try {
          const raw = sessionStorage.getItem("pg_mark_seen_chips");
          if (raw) seen = JSON.parse(raw);
        } catch {}
        const s = typeof seedOverride === "number" ? seedOverride : chipSeed;
        const res = await api.getChatSuggestions({
          route: pathname || "/",
          exclude: Array.isArray(seen) ? seen.slice(-12) : [],
          seed: s,
        });
        const nextChips = res?.chips || [];
        setSuggestedChips(nextChips);
        try {
          const merged = Array.from(
            new Set([...(Array.isArray(seen) ? seen : []), ...nextChips.map((c) => c.id)])
          ).slice(-12);
          sessionStorage.setItem("pg_mark_seen_chips", JSON.stringify(merged));
        } catch {}
      } catch {
        // Non-fatal: zero-state still works without chips
      } finally {
        setLoadingChips(false);
      }
    },
    [enabled, examLock, pathname, chipSeed]
  );

  useEffect(() => {
    if (open && enabled && !examLock && messages.length <= 1) {
      const nextSeed = chipSeed + 1;
      setChipSeed(nextSeed);
      loadSuggestions(nextSeed);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, enabled, examLock]);

  const listRef = useRef<HTMLDivElement | null>(null);
  const peekDragYRef = useRef<number | null>(null);
  const { isRendered, isVisible } = useSlideDrawer(open, 340);
  const { sheetRef, backdropRef, handleProps, resetStyles } = useDrawerDrag({
    onClose: () => setOpen(false),
    disabled: peekCollapsed,
  });

  useEffect(() => {
    const isPublicRoute =
      pathname === "/" ||
      pathname.startsWith("/auth/") ||
      pathname === "/parent/login" ||
      pathname === "/about" ||
      pathname === "/contact" ||
      pathname === "/privacy" ||
      pathname === "/terms" ||
      pathname === "/faq";
    if (isPublicRoute || !getAuthToken()) {
      setEnabled(false);
      setExamLock(null);
      setOpen(false);
      if (!getAuthToken()) {
        setSessionId(undefined);
        setSessionLocked(false);
        setShowHistory(false);
        setMessages([
          {
            id: "welcome",
            sender: "ASSISTANT",
            text: "Hi, I'm Mark! Ask me about exam performance, lost marks, or PaperGrade policies.",
          },
        ]);
        queryClient.removeQueries({ queryKey: ["chat-sessions"] });
      }
      return;
    }

    let cancelled = false;
    const syncChatStatus = () => {
      api
        .getChatStatus()
        .then((res) => {
          if (cancelled) return;
          if (res?.locked_reason === "EXAM_WINDOW_LOCKED") {
            setExamLock({
              title: res.locked_exam_title,
              message: res.lock_message,
              unlocksAt: res.unlocks_at,
            });
            setEnabled(false);
            micRef.current?.stop();
          } else {
            setExamLock(null);
            setEnabled(Boolean(res?.chat_enabled));
          }
        })
        .catch(() => {
          if (!cancelled) setEnabled(false);
        });
    };

    syncChatStatus();

    const shouldPollExamLock = pathname.startsWith("/student") || isExamLocked;
    if (!shouldPollExamLock) {
      return () => {
        cancelled = true;
      };
    }

    const onVisibilityChange = () => {
      if (document.visibilityState === "visible") syncChatStatus();
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") syncChatStatus();
    }, 45000);

    return () => {
      cancelled = true;
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.clearInterval(interval);
    };
  }, [pathname, open, queryClient, isExamLocked]);

  useEffect(() => {
    if (open) resetStyles();
    if (!open) {
      setPeekCollapsed(false);
      setVvRect(null);
      baseSheetHeightRef.current = null;
      return;
    }
    if (peekCollapsed || typeof window === "undefined") return;
    if (window.innerWidth >= 640) return;

    const fullH = window.visualViewport?.height || window.innerHeight;
    if (baseSheetHeightRef.current === null) {
      baseSheetHeightRef.current = Math.round(fullH * 0.82);
    }

    const updateViewport = () => {
      const vv = window.visualViewport;
      if (!vv) return;
      const isKbOpen = vv.height < fullH - 80 || vv.offsetTop > 0;
      setVvRect(isKbOpen ? { top: Math.round(vv.offsetTop), height: Math.round(vv.height) } : null);
    };
    updateViewport();

    const vv = window.visualViewport;
    vv?.addEventListener("resize", updateViewport);
    vv?.addEventListener("scroll", updateViewport);

    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "clip";
    return () => {
      vv?.removeEventListener("resize", updateViewport);
      vv?.removeEventListener("scroll", updateViewport);
      document.body.style.overflow = prevOverflow;
    };
  }, [open, peekCollapsed, resetStyles]);

  useEffect(() => {
    const el = listRef.current;
    if (!el) return;

    // After the user sends, lift their turn smoothly to the top of the viewport so
    // the full-screen reserved whitespace below it holds the incoming response.
    if (pendingRevealRef.current) {
      pendingRevealRef.current = false;
      const reveal = () => {
        const node = listRef.current;
        if (!node) return;
        const turns = node.querySelectorAll<HTMLElement>("[data-user-turn='true']");
        const last = turns[turns.length - 1];
        if (!last) return;
        const max = Math.max(0, node.scrollHeight - node.clientHeight);
        const offset = last.getBoundingClientRect().top - node.getBoundingClientRect().top;
        const target = Math.min(Math.max(0, node.scrollTop + offset - 12), max);
        programmaticScrollUntilRef.current = Date.now() + 900;
        node.scrollTo({ top: target, behavior: "smooth" });
      };
      const raf = requestAnimationFrame(reveal);
      const t = setTimeout(reveal, 90);
      return () => {
        cancelAnimationFrame(raf);
        clearTimeout(t);
      };
    }

    if (!sending || !followStreamRef.current) return;
    const scrollToBottom = () => {
      if (listRef.current) {
        listRef.current.scrollTop = listRef.current.scrollHeight;
      }
    };
    const raf = requestAnimationFrame(scrollToBottom);
    return () => cancelAnimationFrame(raf);
  }, [messages, sending, open, showHistory, vvRect]);

  const handleNavigate = useCallback(
    (href: string) => {
      if (typeof window !== "undefined" && window.innerWidth < 640) {
        setPeekCollapsed(true);
      }
      router.push(href);
    },
    [router]
  );

  const handleReportMessage = useCallback(
    (msg: ChatMsg) => {
      if (!sessionId) return;
      const idx = messages.findIndex((m) => m.id === msg.id);
      let query = "";
      for (let i = (idx >= 0 ? idx : messages.length) - 1; i >= 0; i -= 1) {
        if (messages[i].sender === "USER") {
          query = messages[i].text;
          break;
        }
      }
      setReportPreset({
        sessionRef: sessionId,
        referenceType: "TURN",
        turnRef: msg.assistantMessageId || msg.id,
        queryPreview: query,
        answerPreview: msg.text,
      });
    },
    [messages, sessionId]
  );

  if ((!enabled && !(open && examLock)) || !mounted) return null;

  const isWaitingForFirstToken =
    sending && Boolean(streamingMsgId) && messages.some((m) => m.id === streamingMsgId && m.text === "");

  const storedRole = getStoredUser()?.role as string | undefined;
  const canReportAnswer =
    !!storedRole &&
    ["STUDENT", "PARENT", "BRANCH_MANAGER", "INSTITUTE_DIRECTOR"].includes(storedRole);

  const openSession = async (sid: string) => {
    try {
      const token = getAuthToken();
      const res = await fetch(`${API_BASE}/api/chat/sessions/${sid}/messages`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (res.ok) {
        const data = await res.json();
        setSessionId(sid);
        setMessages(
          (data.messages || []).map((m: any) => ({
            id: m.id,
            sender: m.sender,
            text: m.text,
            artifacts: Array.isArray(m.artifacts) ? m.artifacts.filter(isArtifact) : [],
            sources: Array.isArray(m.sources) ? m.sources : [],
            userMessageId: m.sender === "USER" ? m.id : undefined,
            assistantMessageId: m.sender === "ASSISTANT" ? m.id : undefined,
          }))
        );
        setActiveCitation(null);
        setShowHistory(false);
      }
    } catch {
      // ignore
    }
  };

  const startNewChat = () => {
    micRef.current?.stop();
    setSessionId(undefined);
    setSessionLocked(false);
    setActiveCitation(null);
    setMessages([
      {
        id: "welcome",
        sender: "ASSISTANT",
        text: "Hi, I'm Mark! Ask me about exam performance, lost marks, or PaperGrade policies.",
      },
    ]);
    setShowHistory(false);
    const nextSeed = chipSeed + 1;
    setChipSeed(nextSeed);
    loadSuggestions(nextSeed);
  };

  const handleSend = async (e?: React.FormEvent, promptOverride?: string) => {
    e?.preventDefault();
    const q = (promptOverride !== undefined ? promptOverride : input).trim();
    if (!q || sending) return;
    // Sending ends dictation: a live mic keeps appending its transcript to the
    // composer, which re-filled the box with stale text after the turn started.
    micRef.current?.stop();
    setInput("");
    pendingRevealRef.current = true;
    followStreamRef.current = false;
    const assistantId = `a_${Date.now()}`;
    const userId = `u_${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      { id: userId, sender: "USER", text: q },
      { id: assistantId, sender: "ASSISTANT", text: "" },
    ]);
    setSending(true);
    setStreamingMsgId(assistantId);
    try {
      const token = getAuthToken();
      const resp = await fetch(`${API_BASE}/api/chat/stream`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ query: q, session_id: sessionId }),
      });

      if (!resp.ok || !resp.body) {
        const errData = await resp.json().catch(() => ({}));
        const detail = errData?.detail;
        if (
          resp.status === 403 &&
          detail &&
          typeof detail === "object" &&
          detail.code === "EXAM_WINDOW_LOCKED"
        ) {
          setExamLock({
            title: detail.exam_title,
            message: detail.message,
            unlocksAt: detail.unlocks_at,
          });
          setEnabled(false);
          micRef.current?.stop();
          setMessages((prev) => prev.filter((m) => m.id !== assistantId && m.id !== userId));
          return;
        }
        const errMsg =
          typeof detail === "string"
            ? detail
            : detail?.message || `Request failed (${resp.status})`;
        throw new Error(errMsg);
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n\n");
        buffer = lines.pop() || "";
        for (const frame of lines) {
          // SSE frames may carry an `event:` line before `data:`; read the data line itself.
          const dataLine = frame
            .split("\n")
            .map((l) => l.trim())
            .find((l) => l.startsWith("data:"));
          if (!dataLine) continue;
          const payload = JSON.parse(dataLine.slice(5).trim());
          if (payload.type === "meta" && payload.session_id) {
            setSessionId(payload.session_id);
            if (payload.assistant_message_id || payload.user_message_id) {
              setMessages((prev) =>
                prev.map((m) => {
                  if (m.id === assistantId) {
                    return { ...m, assistantMessageId: payload.assistant_message_id };
                  }
                  if (m.id === userId) {
                    return { ...m, userMessageId: payload.user_message_id };
                  }
                  return m;
                })
              );
            }
          } else if (payload.type === "artifact" && Array.isArray(payload.artifacts)) {
            const cards = payload.artifacts.filter(isArtifact);
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, artifacts: cards } : m))
            );
          } else if (payload.type === "chunk" && payload.text) {
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, text: m.text + payload.text } : m))
            );
          } else if (payload.type === "done") {
            if (payload.session_locked) setSessionLocked(true);
            if (Array.isArray(payload.sources) && payload.sources.length > 0) {
              const srcs: ChatSource[] = payload.sources.filter(
                (s: any) => s && typeof s.title === "string" && s.title.trim().length > 0
              );
              if (srcs.length > 0) {
                setMessages((prev) =>
                  prev.map((m) => (m.id === assistantId ? { ...m, sources: srcs } : m))
                );
              }
            }
          } else if (payload.type === "error") {
            if (payload.session_locked) setSessionLocked(true);
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, text: payload.message || "Limit reached." } : m
              )
            );
          }
        }
      }
    } catch (err: any) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId
            ? { ...m, text: err?.message || "Could not reach the assistant right now." }
            : m
        )
      );
    } finally {
      setSending(false);
      setStreamingMsgId(null);
      queryClient.invalidateQueries({ queryKey: ["chat-sessions"] });
    }
  };

  return createPortal(
    <>
      <style jsx global>{`
        @keyframes geminiWordIn {
          from {
            opacity: 0;
            filter: blur(4px);
            transform: translateY(4px);
          }
          to {
            opacity: 1;
            filter: blur(0);
            transform: translateY(0);
          }
        }
        @keyframes chatBubbleRise {
          0% {
            opacity: 0;
            transform: translate3d(0, 28px, 0) scale(0.94);
          }
          100% {
            opacity: 1;
            transform: translate3d(0, 0, 0) scale(1);
          }
        }
        @keyframes markThinkingShimmer {
          0% {
            background-position: 200% 0;
          }
          100% {
            background-position: -200% 0;
          }
        }
      `}</style>

      {/* Ever-floating bottom-right Mark Liquid Glass trigger */}
      <div
        className={`fixed bottom-5 right-5 z-40 transition-all duration-[340ms] ease-[cubic-bezier(0.22,1,0.36,1)] hover:scale-105 active:scale-90 ${
          open ? "scale-0 opacity-0 pointer-events-none" : "scale-100 opacity-100"
        }`}
        style={{ isolation: "isolate" }}
      >
        <LiquidGlass
          onClick={() => setOpen(true)}
          ariaLabel="Open Mark"
          width="54px"
          height="54px"
          borderRadius="50%"
          bevel={0.17}
          refraction={0.25}
          frost={1.5}
          shadowIntensity="md"
          glowIntensity="md"
          className="flex items-center justify-center"
        >
          <img
            src="/mark-logo.png"
            alt="Mark"
            className="relative z-10 h-8 w-8 object-contain pointer-events-none"
          />
        </LiquidGlass>
      </div>

      {isRendered && (
        <div
          className="fixed inset-x-0 top-0 bottom-0 z-50 sm:inset-auto sm:bottom-5 sm:right-5 flex items-end justify-center pointer-events-none"
          style={
            !peekCollapsed && vvRect
              ? { top: `${vvRect.top}px`, height: `${vvRect.height}px`, bottom: "auto" }
              : undefined
          }
        >
          <div
            ref={backdropRef}
            className={`fixed inset-0 bg-black/40 sm:hidden transition-opacity duration-[340ms] ${
              isVisible && !peekCollapsed ? "opacity-100 pointer-events-auto" : "opacity-0 pointer-events-none"
            }`}
            onClick={() => setOpen(false)}
            aria-hidden="true"
          />
          <div
            ref={sheetRef}
            onPointerDown={(e) => {
              if (peekCollapsed) peekDragYRef.current = e.clientY;
            }}
            onPointerUp={(e) => {
              if (peekCollapsed && peekDragYRef.current !== null) {
                const dy = e.clientY - peekDragYRef.current;
                peekDragYRef.current = null;
                if (dy > 45) {
                  setOpen(false);
                } else if (dy < -20 || Math.abs(dy) <= 8) {
                  setPeekCollapsed(false);
                }
              }
            }}
            onClick={(e) => e.stopPropagation()}
            style={
              !peekCollapsed && vvRect && baseSheetHeightRef.current
                ? {
                    height: `${Math.max(240, Math.min(baseSheetHeightRef.current, vvRect.height - 16))}px`,
                    maxHeight: `${Math.max(240, vvRect.height - 12)}px`,
                  }
                : undefined
            }
            className={`relative pointer-events-auto flex flex-col bg-surface border border-hairline shadow-2xl sm:shadow-notion-modal overflow-hidden origin-bottom-right will-change-transform [contain:layout_style_paint] transition-[transform,opacity,width,height,margin,border-radius] duration-[280ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
              activeCitation
                ? "sm:w-[460px] sm:h-[600px]"
                : "sm:w-[380px] sm:h-[520px]"
            } ${
              peekCollapsed
                ? "w-[calc(100%-20px)] h-[24vh] mx-2.5 mb-2.5 rounded-[28px] sm:mx-0 sm:mb-0 sm:rounded-xl cursor-grab touch-none"
                : "w-full h-[82dvh] rounded-t-2xl sm:rounded-xl"
            } ${
              isVisible
                ? "translate-y-0 sm:scale-100 opacity-100"
                : "translate-y-full sm:translate-y-0 sm:scale-0 sm:rounded-full opacity-100 sm:opacity-0"
            }`}
          >
            {/* Mobile Drag Handle + Header (combined drag zone on mobile) */}
            <div {...handleProps} data-drawer-handle="true" className="sm:cursor-default cursor-grab active:cursor-grabbing touch-none select-none shrink-0">
              <div className="sm:hidden flex justify-center pt-2.5 pb-1">
                <div className="w-10 h-1 rounded-full bg-ink-muted/30" />
              </div>

              {/* Header */}
              <div className="flex items-center justify-between px-4 py-2.5 border-b border-hairline">
                <div className="flex items-center gap-2">
                  <img src="/mark-logo.png" alt="Mark" className="h-5 w-5 object-contain shrink-0 block -translate-y-[1px]" />
                  <span className="text-sm font-semibold text-ink leading-none">Mark</span>
                </div>
                <div className="flex items-center gap-1" onPointerDown={(e) => e.stopPropagation()}>
                  <button
                    type="button"
                    onClick={() => {
                      setActiveCitation(null);
                      setShowHistory((prev) => !prev);
                    }}
                    className="p-2 rounded-lg text-ink-muted hover:text-ink hover:bg-canvas-soft"
                    aria-label="Past chats"
                    title="Past chats"
                  >
                    <History className="h-4 w-4" />
                  </button>
                  <button
                    type="button"
                    onClick={startNewChat}
                    className="p-2 rounded-lg text-ink-muted hover:text-ink hover:bg-canvas-soft"
                    aria-label="New chat"
                    title="New chat"
                  >
                    <Plus className="h-4 w-4" />
                  </button>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      setActiveCitation(null);
                      setOpen(false);
                    }}
                    className="p-2 rounded-lg text-ink-muted hover:text-ink hover:bg-canvas-soft"
                    aria-label="Close assistant"
                  >
                    <X className="h-[18px] w-[18px]" />
                  </button>
                </div>
              </div>
            </div>

            {/* Horizontal slider: Active Chat (left) <-> Past Chats (right) */}
            <div className="relative flex-1 min-h-0 overflow-hidden">
              <div
                className={`flex w-[200%] h-full transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] ${
                  showHistory ? "-translate-x-1/2" : "translate-x-0"
                }`}
              >
                {/* Left pane: Active Chat */}
                <div className="relative w-1/2 h-full min-h-0 overflow-hidden">
                  {/* Smart-scroll message list. It runs the full pane height and
                      fades out under the composer, so replies slide behind the
                      composer instead of being boxed above it. */}
                  <div
                    ref={listRef}
                    onScroll={() => {
                      const el = listRef.current;
                      if (!el) return;
                      const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
                      setShowScrollDown(distance > 120);
                      if (Date.now() >= programmaticScrollUntilRef.current) {
                        followStreamRef.current = distance < 160;
                      }
                    }}
                    className="absolute inset-0 overflow-y-auto overscroll-contain px-3.5 pt-3.5 pb-[156px] space-y-3 text-xs"
                    style={{
                      maskImage:
                        "linear-gradient(to bottom, transparent 0px, #000 12px, #000 calc(100% - 108px), transparent 100%)",
                      WebkitMaskImage:
                        "linear-gradient(to bottom, transparent 0px, #000 12px, #000 calc(100% - 108px), transparent 100%)",
                    }}>
                    {(() => {
                      const visibleMsgs = messages.filter(
                        (m) => m.text !== "" || m.sender === "USER" || (m.artifacts?.length ?? 0) > 0
                      );
                      let lastUserIdx = -1;
                      for (let i = visibleMsgs.length - 1; i >= 0; i--) {
                        if (visibleMsgs[i].sender === "USER") {
                          lastUserIdx = i;
                          break;
                        }
                      }
                      const earlier = lastUserIdx > 0 ? visibleMsgs.slice(0, lastUserIdx) : [];
                      const activeTurn = lastUserIdx >= 0 ? visibleMsgs.slice(lastUserIdx) : visibleMsgs;
                      const renderBubble = (m: ChatMsg) => (
                        <ChatMessageBubble
                          key={m.id}
                          msg={m}
                          isStreaming={m.id === streamingMsgId}
                          animateWelcome={m.id === "welcome" && messages.length === 1}
                          onNavigate={handleNavigate}
                          onOpenCitation={setActiveCitation}
                          onReport={canReportAnswer ? handleReportMessage : undefined}
                        />
                      );
                      return (
                        <>
                          {earlier.map(renderBubble)}
                          <div
                            className="space-y-3"
                            style={
                              lastUserIdx >= 0
                                ? { minHeight: "calc(100% - 28px)" }
                                : undefined
                            }
                          >
                            {activeTurn.map(renderBubble)}
                            {isWaitingForFirstToken && (
                              <div className="flex items-center gap-2 text-xs px-1">
                                <span className="h-2 w-2 rounded-full bg-primary animate-pulse shrink-0" />
                                <span
                                  className="font-medium bg-clip-text text-transparent"
                                  style={{
                                    backgroundImage:
                                      "linear-gradient(90deg, rgba(140,140,150,0.65) 0%, rgba(140,140,150,0.65) 35%, #2383E2 50%, rgba(140,140,150,0.65) 65%, rgba(140,140,150,0.65) 100%)",
                                    backgroundSize: "200% 100%",
                                    animation: "markThinkingShimmer 2.4s linear infinite",
                                  }}
                                >
                                  Thinking…
                                </span>
                              </div>
                            )}
                            {messages.length <= 1 && !sending && !examLock && !sessionLocked && (
                              <SuggestedPromptChips
                                chips={suggestedChips}
                                loading={loadingChips}
                                onRefresh={() => {
                                  const nextSeed = chipSeed + 1;
                                  setChipSeed(nextSeed);
                                  loadSuggestions(nextSeed);
                                }}
                                onSelect={(chip) => {
                                  if (chip.mode === "prefill") {
                                    setInput(chip.prompt);
                                    requestAnimationFrame(() => textareaRef.current?.focus());
                                  } else {
                                    handleSend(undefined, chip.prompt);
                                  }
                                }}
                              />
                            )}
                          </div>
                        </>
                      );
                    })()}
                  </div>

                  {/* Gemini-style composer floats over the message list */}
                  <div
                    className="pointer-events-none absolute inset-x-0 bottom-0 z-20"
                    style={{
                      paddingBottom: "env(safe-area-inset-bottom, 0px)",
                    }}
                  >
                  {examLock ? (
                    <div className="pointer-events-auto p-3 bg-gradient-to-t from-surface via-surface/95 to-transparent">
                      <div className="flex items-start gap-2.5 rounded-2xl bg-amber-50/90 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800/50 px-3.5 py-2.5 text-xs text-amber-800 dark:text-amber-200">
                        <Lock className="h-4 w-4 shrink-0 mt-0.5 text-amber-600 dark:text-amber-400" />
                        <div className="min-w-0 space-y-0.5">
                          <div className="font-semibold">
                            Mark is paused{examLock.title ? ` (${examLock.title})` : ""}
                          </div>
                          <p className="text-[11px] leading-relaxed text-amber-700/90 dark:text-amber-300/90">
                            {examLock.message ||
                              "Mark is temporarily paused during an active exam submission window and will unlock automatically once the window and grace period close."}
                          </p>
                        </div>
                      </div>
                    </div>
                  ) : sessionLocked ? (
                    <div className="pointer-events-auto p-3 bg-gradient-to-t from-surface via-surface/95 to-transparent">
                      <div className="flex items-center justify-between gap-2 rounded-2xl bg-canvas-soft border border-hairline px-3.5 py-2.5 text-xs">
                        <div className="flex items-center gap-2 text-ink-muted">
                          <Lock className="h-3.5 w-3.5 shrink-0" />
                          <span>Chat limit reached. Start a new chat to continue.</span>
                        </div>
                        <button
                          type="button"
                          onClick={startNewChat}
                          className="shrink-0 px-2.5 py-1 rounded-full bg-primary text-white text-[11px] font-medium hover:opacity-90"
                        >
                          New Chat
                        </button>
                      </div>
                    </div>
                  ) : (
                    <>
                    {showScrollDown && (
                      <div className="relative flex justify-center pb-1 pointer-events-none">
                        <button
                          type="button"
                          onClick={() => {
                            const el = listRef.current;
                            if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
                          }}
                          aria-label="Scroll to latest message"
                          className="pointer-events-auto h-8 w-8 rounded-full border border-hairline bg-surface/95 backdrop-blur-sm shadow-md flex items-center justify-center text-ink-muted hover:text-ink hover:bg-canvas-soft transition-transform active:scale-95"
                        >
                          <ArrowDown className="h-4 w-4" />
                        </button>
                      </div>
                    )}
                    <form onSubmit={handleSend} className="pointer-events-auto relative p-3 pt-2">
                      <div
                        className={`relative overflow-hidden rounded-3xl bg-canvas-soft border border-hairline px-3.5 pt-1.5 transition-[padding] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] ${
                          expandedComposer ? "pb-[46px]" : "pb-1.5"
                        }`}
                      >
                        {/* Always present so the composer never pops; only the level
                            (and therefore the motion) comes from an active mic. */}
                        <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden">
                          <div
                            className="absolute -inset-8 origin-[84%_55%] will-change-transform"
                            style={{
                              opacity: voiceRecording ? 0.4 + voiceLevel * 0.24 : 0.24,
                              transform: `scale(${voiceRecording ? 1 + voiceLevel * 0.05 : 1})`,
                              background:
                                "radial-gradient(ellipse 78% 145% at 84% 55%, rgba(66,133,244,0.34) 0%, rgba(155,114,203,0.24) 42%, rgba(217,101,112,0.14) 70%, transparent 100%)",
                              transition: "opacity 220ms ease-out, transform 160ms ease-out",
                            }}
                          />
                        </div>
                        <div
                          ref={mirrorRef}
                          aria-hidden="true"
                          className="pointer-events-none invisible absolute left-0 top-0 box-border whitespace-pre-wrap break-words text-[13px] leading-relaxed"
                          style={{ paddingTop: "6px", paddingBottom: "6px" }}
                        />
                        <textarea
                          ref={textareaRef}
                          rows={1}
                          value={input}
                          onChange={(e) => setInput(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" && !e.shiftKey) {
                              e.preventDefault();
                              handleSend();
                            }
                          }}
                          placeholder="Ask Mark…"
                          className={`relative z-10 block w-full resize-none bg-transparent text-[13px] text-ink placeholder:text-ink-faint outline-none focus:outline-none focus-visible:outline-none focus:ring-0 overflow-y-auto py-1.5 leading-relaxed break-words [overflow-wrap:anywhere] transition-[padding,height] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] ${
                            expandedComposer ? "pr-0" : "pr-[88px]"
                          }`}
                          style={
                            expandedComposer
                              ? undefined
                              : { paddingRight: controlsWidth > 0 ? controlsWidth + 8 : INPUT_RESERVED_RIGHT }
                          }
                        />
                        <div ref={setControlsRef} className="absolute bottom-1.5 right-3.5 z-10 flex items-center gap-1.5">
                          <VoiceMicButton ref={micRef} value={input} onChange={setInput} disabled={sending} onAudioLevel={setVoiceLevel} onRecordingChange={setVoiceRecording} />
                          <button
                            type="submit"
                            disabled={!input.trim() || sending}
                            className="h-8 w-8 rounded-full bg-primary text-white flex items-center justify-center disabled:opacity-35 transition-opacity hover:opacity-90"
                            aria-label="Send"
                          >
                            <Send className="h-4 w-4" />
                          </button>
                        </div>
                      </div>
                    </form>
                    </>
                  )}
                  </div>
                </div>

                {/* Right pane: Past Chats */}
                <div className="w-1/2 h-full overflow-y-auto overscroll-contain p-3 space-y-1.5">
                  <div className="flex items-center justify-between px-1 pb-1.5 border-b border-hairline">
                    <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">
                      Past Chats
                    </span>
                    <button
                      type="button"
                      onClick={() => setShowHistory(false)}
                      className="text-[11px] text-primary hover:underline"
                    >
                      Back to chat
                    </button>
                  </div>
                  {sessionsLoading ? (
                    <div className="space-y-2 pt-1">
                      {Array.from({ length: 5 }).map((_, i) => (
                        <Skeleton key={i} className="h-8 w-full rounded-xl" />
                      ))}
                    </div>
                  ) : sessions.length === 0 ? (
                    <div className="text-xs text-ink-muted px-2 py-6 text-center">No past chats yet.</div>
                  ) : (
                    sessions.map((s) => (
                      <button
                        key={s.id}
                        type="button"
                        onClick={() => openSession(s.id)}
                        className={`w-full text-left px-3 py-2 rounded-xl text-xs truncate transition-colors ${
                          s.id === sessionId
                            ? "bg-primary/10 text-primary font-medium"
                            : "text-ink-secondary hover:bg-canvas-soft"
                        }`}
                      >
                        {s.title || "Untitled chat"}
                      </button>
                    ))
                  )}
                </div>
              </div>

              <CitationPdfSlidePane
                citation={activeCitation}
                canOpenFullResources={storedRole === "STUDENT"}
                onClose={() => setActiveCitation(null)}
                onOpenFullReader={(href) => {
                  setActiveCitation(null);
                  handleNavigate(href);
                }}
              />
            </div>
          </div>
        </div>
      )}

      <ReportIssueModal
        isOpen={!!reportPreset}
        onClose={() => setReportPreset(null)}
        userRole={storedRole}
        preset={reportPreset}
      />
    </>,
    document.body
  );
});
