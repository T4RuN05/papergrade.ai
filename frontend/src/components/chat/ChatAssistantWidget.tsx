"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import dynamic from "next/dynamic";
import { usePathname, useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { History, Lock, Mic, MicOff, Plus, Send, Sparkles, X } from "lucide-react";
import { api, API_BASE, getAuthToken } from "@/lib/api";
import { useSlideDrawer } from "@/hooks/useSlideDrawer";
import { useDrawerDrag } from "@/hooks/useDrawerDrag";
import { useToast } from "@/lib/ToastContext";
import { LiquidGlass } from "@/components/ui/liquid-glass";
import { Skeleton } from "@/components/ui";
import ArtifactRenderer from "@/components/chat/artifacts/ArtifactRenderer";
import { isArtifact, type Artifact } from "@/components/chat/artifacts/types";
import "katex/dist/katex.min.css";

const RichMarkdown = dynamic(
  async () => {
    const [{ default: ReactMarkdown }, { default: remarkGfm }, { default: remarkMath }, { default: rehypeKatex }] =
      await Promise.all([
        import("react-markdown"),
        import("remark-gfm"),
        import("remark-math"),
        import("rehype-katex"),
      ]);
    return function MarkdownRenderer({
      text,
      onNavigate,
    }: {
      text: string;
      onNavigate?: (href: string) => void;
    }) {
      return (
        <div className="prose prose-xs max-w-none text-ink-secondary prose-p:my-1 prose-ul:my-1 prose-li:my-0.5 prose-code:text-[11px]">
          <ReactMarkdown
            remarkPlugins={[remarkGfm, remarkMath]}
            rehypePlugins={[rehypeKatex]}
            components={{
              a: ({ href, children }) => {
                const isInternal = Boolean(href && href.startsWith("/"));
                if (isInternal && href && onNavigate) {
                  return (
                    <button
                      type="button"
                      onClick={() => onNavigate(href)}
                      className="inline-flex items-center gap-1 px-1.5 py-0.5 mx-0.5 rounded-md bg-primary/10 text-primary hover:bg-primary/20 font-medium text-[11px] transition-colors"
                    >
                      {children}
                    </button>
                  );
                }
                return (
                  <a href={href} target="_blank" rel="noreferrer" className="text-primary underline">
                    {children}
                  </a>
                );
              },
            }}
          >
            {text}
          </ReactMarkdown>
        </div>
      );
    };
  },
  { ssr: false }
);

interface ChatMsg {
  id: string;
  sender: "USER" | "ASSISTANT";
  text: string;
  artifacts?: Artifact[];
}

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
const INPUT_RESERVED_RIGHT = 88;

const ChatMessageBubble = React.memo(function ChatMessageBubble({
  msg,
  isStreaming,
  onNavigate,
}: {
  msg: ChatMsg;
  isStreaming: boolean;
  onNavigate: (href: string) => void;
}) {
  return (
    <div
      className={`flex ${msg.sender === "USER" ? "justify-end origin-bottom-right" : "justify-start"}`}
      style={{
        animation:
          msg.sender === "USER"
            ? "chatBubbleRise 0.36s cubic-bezier(0.22, 1, 0.36, 1)"
            : "geminiWordIn 0.28s cubic-bezier(0.16, 1, 0.3, 1)",
      }}
    >
      <div
        className={`flex min-w-0 flex-col gap-1 ${
          msg.sender === "USER" ? "max-w-[85%] items-end" : "w-full items-stretch"
        }`}
      >
        {msg.text ? (
          <div
            className={`leading-relaxed ${
              msg.sender === "USER"
                ? "max-w-full rounded-2xl px-3.5 py-2.5 bg-canvas-soft border border-hairline text-ink"
                : "w-full px-0.5 py-1 text-ink-secondary"
            }`}
          >
            {msg.sender === "ASSISTANT" ? (
              isStreaming ? (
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
          <ArtifactRenderer artifacts={msg.artifacts} />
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
  const [open, setOpen] = useState(false);
  const [peekCollapsed, setPeekCollapsed] = useState(false);
  const [vvRect, setVvRect] = useState<{ top: number; height: number } | null>(null);
  const baseSheetHeightRef = useRef<number | null>(null);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [listening, setListening] = useState(false);
  const [voiceLevel, setVoiceLevel] = useState(0);
  const [sessionId, setSessionId] = useState<string | undefined>(undefined);
  const [streamingMsgId, setStreamingMsgId] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(false);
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
  const recognitionRef = useRef<any>(null);
  const voiceBaseRef = useRef<string>("");
  const audioCleanupRef = useRef<(() => void) | null>(null);
  const { toast } = useToast();
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const [expandedComposer, setExpandedComposer] = useState(false);
  const mirrorRef = useRef<HTMLDivElement | null>(null);

  // Grow/shrink the textarea from a hidden mirror so height can transition
  // smoothly in both directions (scrollHeight alone cannot measure shrink).
  useEffect(() => {
    const el = textareaRef.current;
    const mirror = mirrorRef.current;
    if (!el || !mirror) return;
    const width = el.clientWidth;
    if (width <= 0) return;

    const reservedWidth = Math.max(40, width - INPUT_RESERVED_RIGHT);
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
  }, [input]);

  const stopVoiceAudio = () => {
    if (audioCleanupRef.current) {
      audioCleanupRef.current();
      audioCleanupRef.current = null;
    }
    setVoiceLevel(0);
  };

  const startVoiceAudio = async () => {
    try {
      if (!navigator.mediaDevices?.getUserMedia) return;
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const AudioCtx = window.AudioContext || (window as any).webkitAudioContext;
      const ctx = new AudioCtx();
      const src = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      analyser.smoothingTimeConstant = 0.6;
      src.connect(analyser);
      const data = new Uint8Array(analyser.fftSize);
      let rafId = 0;
      const tick = () => {
        analyser.getByteTimeDomainData(data);
        let sumSq = 0;
        for (let i = 0; i < data.length; i++) {
          const norm = (data[i] - 128) / 128;
          sumSq += norm * norm;
        }
        const rms = Math.sqrt(sumSq / data.length);
        setVoiceLevel(Math.min(1, rms * 6.5));
        rafId = requestAnimationFrame(tick);
      };
      rafId = requestAnimationFrame(tick);
      audioCleanupRef.current = () => {
        cancelAnimationFrame(rafId);
        stream.getTracks().forEach((t) => t.stop());
        ctx.close().catch(() => {});
      };
    } catch {
      // mic permission or audio context unavailable
    }
  };

  const toggleVoice = () => {
    if (typeof window === "undefined") return;
    const SpeechRec = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SpeechRec) {
      toast.info("Voice input is not supported in this browser or PWA view. Please type your question.", {
        title: "Voice Unavailable",
      });
      return;
    }

    if (listening && recognitionRef.current) {
      try {
        recognitionRef.current.stop();
      } catch {}
      stopVoiceAudio();
      setListening(false);
      return;
    }

    const rec = new SpeechRec();
    rec.lang = "en-IN";
    rec.interimResults = true;
    rec.continuous = true;
    rec.maxAlternatives = 1;
    voiceBaseRef.current = input.trim();
    rec.onresult = (event: any) => {
      let full = "";
      for (let i = 0; i < event.results.length; i++) {
        full += event.results[i][0]?.transcript || "";
      }
      const prefix = voiceBaseRef.current ? `${voiceBaseRef.current} ` : "";
      setInput(`${prefix}${full}`.trimStart());
    };
    rec.onend = () => {
      stopVoiceAudio();
      setListening(false);
    };
    rec.onerror = (ev: any) => {
      stopVoiceAudio();
      setListening(false);
      const code = ev?.error;
      if (code === "aborted" || code === "no-speech") return;
      if (code === "not-allowed" || code === "service-not-allowed") {
        toast.error("Microphone permission was blocked. Please allow microphone access in your browser/app settings.", {
          title: "Microphone Blocked",
        });
      } else if (code === "language-not-supported" || code === "network") {
        toast.error("Speech recognition service or language pack is unavailable right now.", {
          title: "Speech Service Error",
        });
      } else if (code === "audio-capture") {
        toast.error("Could not access microphone hardware. Close other apps using the mic and try again.", {
          title: "Microphone Unavailable",
        });
      }
    };
    recognitionRef.current = rec;
    try {
      rec.start();
      setListening(true);
      // Only open a parallel WebAudio stream on desktop; on mobile/PWA it can contest hardware mic ownership.
      if (window.innerWidth >= 640) {
        startVoiceAudio();
      }
    } catch {
      stopVoiceAudio();
      setListening(false);
      toast.error("Could not start voice recognition. Please allow microphone permissions and try again.", {
        title: "Voice Start Failed",
      });
    }
  };
  const [messages, setMessages] = useState<ChatMsg[]>([
    {
      id: "welcome",
      sender: "ASSISTANT",
      text: "Hi, I'm Mark! Ask me about exam performance, lost marks, or PaperGrade policies.",
    },
  ]);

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
    if (enabled) return;
    api
      .getChatStatus()
      .then((res) => setEnabled(Boolean(res?.chat_enabled)))
      .catch(() => setEnabled(false));
  }, [pathname, enabled]);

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
    document.body.style.overflow = "hidden";
    return () => {
      vv?.removeEventListener("resize", updateViewport);
      vv?.removeEventListener("scroll", updateViewport);
      document.body.style.overflow = prevOverflow;
    };
  }, [open, peekCollapsed, resetStyles]);

  useEffect(() => {
    const scrollToBottom = () => {
      if (listRef.current) {
        listRef.current.scrollTop = listRef.current.scrollHeight;
      }
    };
    scrollToBottom();
    const raf = requestAnimationFrame(scrollToBottom);
    const t = setTimeout(scrollToBottom, 120);
    return () => {
      cancelAnimationFrame(raf);
      clearTimeout(t);
    };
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

  if (!enabled || !mounted) return null;

  const isWaitingForFirstToken =
    sending && Boolean(streamingMsgId) && messages.some((m) => m.id === streamingMsgId && m.text === "");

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
          }))
        );
        setShowHistory(false);
      }
    } catch {
      // ignore
    }
  };

  const startNewChat = () => {
    setSessionId(undefined);
    setSessionLocked(false);
    setMessages([
      {
        id: "welcome",
        sender: "ASSISTANT",
        text: "Hi, I'm Mark! Ask me about exam performance, lost marks, or PaperGrade policies.",
      },
    ]);
    setShowHistory(false);
  };

  const handleSend = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const q = input.trim();
    if (!q || sending) return;
    setInput("");
    if (listening && recognitionRef.current) {
      recognitionRef.current.stop();
      setListening(false);
    }
    const assistantId = `a_${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      { id: `u_${Date.now()}`, sender: "USER", text: q },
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
        throw new Error(errData?.detail || `Request failed (${resp.status})`);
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
          } else if (payload.type === "artifact" && Array.isArray(payload.artifacts)) {
            const cards = payload.artifacts.filter(isArtifact);
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, artifacts: cards } : m))
            );
          } else if (payload.type === "chunk" && payload.text) {
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, text: m.text + payload.text } : m))
            );
          } else if (payload.type === "done" && payload.session_locked) {
            setSessionLocked(true);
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
            background-position: 150% 0;
          }
          100% {
            background-position: -150% 0;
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
            className={`relative pointer-events-auto sm:w-[380px] sm:h-[520px] flex flex-col bg-surface border border-hairline shadow-2xl sm:shadow-notion-modal overflow-hidden origin-bottom-right transition-all duration-[340ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
              peekCollapsed
                ? "w-[calc(100%-20px)] h-[24vh] mx-2.5 mb-2.5 rounded-[28px] sm:w-[380px] sm:mx-0 sm:mb-0 sm:rounded-xl cursor-grab touch-none"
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
                    onClick={() => setShowHistory((prev) => !prev)}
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
                <div className="w-1/2 h-full flex flex-col min-h-0">
                  {/* Smart-scroll message list */}
                  <div ref={listRef} className="flex-1 overflow-y-auto overscroll-contain p-3.5 space-y-3 text-xs">
                    {messages
                      .filter((m) => m.text !== "" || m.sender === "USER" || (m.artifacts?.length ?? 0) > 0)
                      .map((m) => (
                        <ChatMessageBubble
                          key={m.id}
                          msg={m}
                          isStreaming={m.id === streamingMsgId}
                          onNavigate={handleNavigate}
                        />
                      ))}
                    {isWaitingForFirstToken && (
                      <div className="flex items-center gap-2 text-xs px-1">
                        <span className="h-2 w-2 rounded-full bg-primary animate-pulse shrink-0" />
                        <span
                          className="font-medium bg-clip-text text-transparent"
                          style={{
                            backgroundImage:
                              "linear-gradient(90deg, rgba(140,140,150,0.65) 0%, rgba(140,140,150,0.65) 35%, #2383E2 50%, rgba(140,140,150,0.65) 65%, rgba(140,140,150,0.65) 100%)",
                            backgroundSize: "200% 100%",
                            animation: "markThinkingShimmer 1.6s linear infinite",
                          }}
                        >
                          Thinking…
                        </span>
                      </div>
                    )}
                  </div>

                  {/* Gemini-style inline Composer or Session Lock Blob */}
                  <div
                    className="shrink-0"
                    style={{
                      paddingBottom: "env(safe-area-inset-bottom, 0px)",
                    }}
                  >
                  {sessionLocked ? (
                    <div className="p-3 border-t border-hairline">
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
                    <form onSubmit={handleSend} className="p-3 border-t border-hairline bg-surface">
                      <div
                        className={`relative overflow-hidden rounded-3xl bg-canvas-soft border border-hairline px-3.5 pt-1.5 transition-[padding] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] ${
                          expandedComposer ? "pb-[46px]" : "pb-1.5"
                        }`}
                      >
                        <div
                          ref={mirrorRef}
                          aria-hidden="true"
                          className="pointer-events-none invisible absolute left-0 top-0 box-border whitespace-pre-wrap break-words text-[13px] leading-relaxed"
                          style={{ paddingTop: "6px", paddingBottom: "6px" }}
                        />
                        {listening && (
                          <div
                            aria-hidden="true"
                            className="pointer-events-none absolute inset-0 transition-all duration-75"
                            style={{
                              opacity: 0.22 + voiceLevel * 0.45,
                              background: `radial-gradient(circle at 86% 50%, rgba(35, 131, 226, 0.85) 0%, rgba(139, 92, 246, 0.55) ${32 + voiceLevel * 20}%, transparent ${62 + voiceLevel * 28}%)`,
                            }}
                          />
                        )}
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
                          placeholder={listening ? "Listening…" : "Ask Mark…"}
                          className={`relative z-10 block w-full resize-none bg-transparent text-[13px] text-ink placeholder:text-ink-faint outline-none focus:outline-none focus-visible:outline-none focus:ring-0 overflow-y-auto py-1.5 leading-relaxed transition-all duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] ${
                            expandedComposer ? "pr-0" : "pr-[88px]"
                          }`}
                        />
                        <div className="absolute bottom-1.5 right-3.5 z-10 flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={toggleVoice}
                            className={`h-8 w-8 rounded-full flex items-center justify-center transition-colors ${
                              listening
                                ? "bg-red-500/15 text-red-500"
                                : "text-ink-muted hover:text-ink hover:bg-canvas"
                            }`}
                            aria-label={listening ? "Stop voice input" : "Start voice input"}
                            title="Voice input"
                          >
                            {listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
                          </button>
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
            </div>
          </div>
        </div>
      )}
    </>,
    document.body
  );
});
