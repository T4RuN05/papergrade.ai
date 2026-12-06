"use client";

import React, { useEffect, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { Mic, MicOff, Send, Sparkles, X } from "lucide-react";
import { api, getAuthToken } from "@/lib/api";
import { useSlideDrawer } from "@/hooks/useSlideDrawer";
import { useDrawerDrag } from "@/hooks/useDrawerDrag";

const RichMarkdown = dynamic(
  async () => {
    const [{ default: ReactMarkdown }, { default: remarkGfm }, { default: remarkMath }, { default: rehypeKatex }] =
      await Promise.all([
        import("react-markdown"),
        import("remark-gfm"),
        import("remark-math"),
        import("rehype-katex"),
      ]);
    return function MarkdownRenderer({ text }: { text: string }) {
      return (
        <div className="prose prose-xs max-w-none text-ink-secondary prose-p:my-1 prose-ul:my-1 prose-li:my-0.5 prose-code:text-[11px]">
          <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]}>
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

export function ChatAssistantWidget() {
  const [enabled, setEnabled] = useState(false);
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [listening, setListening] = useState(false);
  const [sessionId, setSessionId] = useState<string | undefined>(undefined);
  const recognitionRef = useRef<any>(null);

  const toggleVoice = () => {
    if (typeof window === "undefined") return;
    const SpeechRec = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SpeechRec) return;

    if (listening && recognitionRef.current) {
      recognitionRef.current.stop();
      setListening(false);
      return;
    }

    const rec = new SpeechRec();
    rec.lang = "en-IN";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onresult = (event: any) => {
      const transcript = event?.results?.[0]?.[0]?.transcript;
      if (transcript) {
        setInput((prev) => (prev ? `${prev.trim()} ${transcript}` : transcript));
      }
    };
    rec.onend = () => setListening(false);
    rec.onerror = () => setListening(false);
    recognitionRef.current = rec;
    setListening(true);
    rec.start();
  };
  const [messages, setMessages] = useState<ChatMsg[]>([
    {
      id: "welcome",
      sender: "ASSISTANT",
      text: "Hi! Ask me about exam performance, lost marks, or PaperGrade policies.",
    },
  ]);

  const listRef = useRef<HTMLDivElement | null>(null);
  const { isRendered, isVisible } = useSlideDrawer(open, 340);
  const { sheetRef, backdropRef, handleProps, resetStyles } = useDrawerDrag({
    onClose: () => setOpen(false),
  });

  useEffect(() => {
    if (!getAuthToken()) return;
    api
      .getChatStatus()
      .then((res) => setEnabled(Boolean(res?.chat_enabled)))
      .catch(() => setEnabled(false));
  }, []);

  useEffect(() => {
    if (open) resetStyles();
  }, [open, resetStyles]);

  useEffect(() => {
    if (listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight;
    }
  }, [messages, sending, open]);

  if (!enabled) return null;

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = input.trim();
    if (!q || sending) return;
    setInput("");
    setMessages((prev) => [...prev, { id: `u_${Date.now()}`, sender: "USER", text: q }]);
    setSending(true);
    try {
      const res = await api.askChatAssistant({ query: q, session_id: sessionId });
      if (res?.session_id) setSessionId(res.session_id);
      setMessages((prev) => [
        ...prev,
        { id: `a_${Date.now()}`, sender: "ASSISTANT", text: res.reply || "No response." },
      ]);
    } catch (err: any) {
      setMessages((prev) => [
        ...prev,
        {
          id: `e_${Date.now()}`,
          sender: "ASSISTANT",
          text: err?.message || "Could not reach the assistant right now.",
        },
      ]);
    } finally {
      setSending(false);
    }
  };

  return (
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
      `}</style>

      {/* Ever-floating bottom-right Gemini-spark trigger */}
      {!open && (
        <button
          type="button"
          onClick={() => setOpen(true)}
          aria-label="Open PaperGrade AI Assistant"
          className="fixed bottom-5 right-5 z-40 h-12 w-12 rounded-full shadow-lg flex items-center justify-center text-white transition-transform hover:scale-105 active:scale-95"
          style={{
            background: "linear-gradient(135deg, #4285F4 0%, #9B72CB 55%, #D96570 100%)",
          }}
        >
          <Sparkles className="h-5 w-5" />
        </button>
      )}

      {isRendered && (
        <div
          ref={backdropRef}
          className={`fixed inset-0 z-50 sm:inset-auto sm:bottom-5 sm:right-5 flex items-end sm:items-end justify-center bg-black/40 sm:bg-transparent transition-opacity duration-[340ms] ${
            isVisible ? "opacity-100" : "opacity-0 pointer-events-none"
          }`}
          onClick={() => setOpen(false)}
        >
          <div
            ref={sheetRef}
            onClick={(e) => e.stopPropagation()}
            className={`w-full sm:w-[380px] h-[82vh] sm:h-[520px] flex flex-col rounded-t-2xl sm:rounded-xl bg-surface border border-hairline shadow-notion-modal overflow-hidden transition-all duration-[340ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
              isVisible
                ? "translate-y-0 sm:scale-100 opacity-100"
                : "translate-y-full sm:translate-y-4 sm:scale-95 opacity-0"
            }`}
          >
            {/* Mobile Drag Handle */}
            <div
              {...handleProps}
              className="sm:hidden flex justify-center pt-2 pb-1 cursor-grab active:cursor-grabbing touch-none"
            >
              <div className="w-10 h-1 rounded-full bg-hairline" />
            </div>

            {/* Header */}
            <div className="flex items-center justify-between px-4 py-3 border-b border-hairline">
              <div className="flex items-center gap-2">
                <span
                  className="h-6 w-6 rounded-full flex items-center justify-center text-white"
                  style={{
                    background: "linear-gradient(135deg, #4285F4 0%, #9B72CB 55%, #D96570 100%)",
                  }}
                >
                  <Sparkles className="h-3.5 w-3.5" />
                </span>
                <span className="text-xs font-semibold text-ink">PaperGrade Assistant</span>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="p-1 text-ink-muted hover:text-ink"
                aria-label="Close assistant"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Smart-scroll message list */}
            <div ref={listRef} className="flex-1 overflow-y-auto p-3.5 space-y-3 text-xs">
              {messages.map((m) => (
                <div
                  key={m.id}
                  className={`flex ${m.sender === "USER" ? "justify-end" : "justify-start"}`}
                >
                  <div
                    className={`max-w-[85%] rounded-xl px-3 py-2 leading-relaxed ${
                      m.sender === "USER"
                        ? "bg-canvas-soft border border-hairline text-ink"
                        : "text-ink-secondary"
                    }`}
                  >
                    {m.sender === "ASSISTANT" ? <RichMarkdown text={m.text} /> : m.text}
                  </div>
                </div>
              ))}
              {sending && (
                <div className="flex items-center gap-2 text-[11px] text-ink-muted px-1">
                  <span
                    className="h-2 w-2 rounded-full animate-pulse"
                    style={{
                      background: "linear-gradient(135deg, #4285F4, #9B72CB, #D96570)",
                    }}
                  />
                  <span>Thinking…</span>
                </div>
              )}
            </div>

            {/* Composer */}
            <form onSubmit={handleSend} className="p-2.5 border-t border-hairline flex items-center gap-2">
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Ask about marks, weak topics, or policies…"
                className="flex-1 bg-canvas-soft border border-hairline rounded-lg px-3 py-2 text-xs text-ink placeholder:text-ink-faint focus:outline-none focus:border-primary"
              />
              <button
                type="button"
                onClick={toggleVoice}
                className={`h-8 w-8 rounded-lg border flex items-center justify-center transition-colors ${
                  listening
                    ? "bg-red-500/10 border-red-500/40 text-red-500"
                    : "bg-canvas-soft border-hairline text-ink-muted hover:text-ink"
                }`}
                aria-label={listening ? "Stop voice input" : "Start voice input"}
                title="Voice input"
              >
                {listening ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
              </button>
              <button
                type="submit"
                disabled={!input.trim() || sending}
                className="h-8 w-8 rounded-lg bg-primary text-white flex items-center justify-center disabled:opacity-40"
                aria-label="Send"
              >
                <Send className="h-3.5 w-3.5" />
              </button>
            </form>
          </div>
        </div>
      )}
    </>
  );
}
