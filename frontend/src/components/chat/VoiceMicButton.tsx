"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, Mic, MicOff } from "lucide-react";
import { API_BASE, getAuthHeaders, parseErrorDetail } from "@/lib/api";

type VoiceLang = "en-IN" | "hi-IN" | "mr-IN";

const LANGS: Array<{ code: VoiceLang; label: string }> = [
  { code: "en-IN", label: "EN" },
  { code: "hi-IN", label: "हिं" },
  { code: "mr-IN", label: "मरा" },
];

const STORAGE_KEY = "mark_voice_lang";
const MAX_SECONDS = 25;
const MAX_BYTES = 512_000;
const FALLBACK_ERRORS = new Set(["service-not-allowed", "network", "audio-capture", "language-not-supported"]);

type Phase = "idle" | "recording" | "transcribing";

function readStoredLang(): VoiceLang {
  if (typeof window === "undefined") return "en-IN";
  const saved = window.localStorage.getItem(STORAGE_KEY);
  return LANGS.some((l) => l.code === saved) ? (saved as VoiceLang) : "en-IN";
}

function isBrokenWebView(ua: string): boolean {
  if (/WhatsApp|FBAN|FBAV|Instagram/i.test(ua)) return true;
  // iOS Chrome/Firefox run a WebKit shell where recognition routinely fails.
  return /iPhone|iPad|iPod/i.test(ua) && /CriOS|FxiOS/i.test(ua);
}

function pickMimeType(): string | undefined {
  if (typeof MediaRecorder === "undefined") return undefined;
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/mp4",
    "audio/ogg;codecs=opus",
  ];
  return candidates.find((type) => MediaRecorder.isTypeSupported(type));
}

function formatClock(seconds: number): string {
  return `0:${String(Math.min(seconds, MAX_SECONDS)).padStart(2, "0")}`;
}

export interface VoiceMicButtonProps {
  value: string;
  onChange: (next: string) => void;
  disabled?: boolean;
  onAudioLevel?: (level: number) => void;
  onRecordingChange?: (recording: boolean) => void;
}

/**
 * 2-tier voice dictation for Mark.
 * Tier 1: Browser Web Speech API (no server cost). Tier 2: MediaRecorder →
 * POST /api/chat/transcribe (iOS Safari, in-app browsers, Firefox Android).
 */
export default function VoiceMicButton({ value, onChange, disabled = false, onAudioLevel, onRecordingChange }: VoiceMicButtonProps) {
  const [lang, setLang] = useState<VoiceLang>("en-IN");
  const [phase, setPhase] = useState<Phase>("idle");
  const [seconds, setSeconds] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [tier1Supported, setTier1Supported] = useState(false);
  const [tier2Supported, setTier2Supported] = useState(false);

  const baseRef = useRef("");
  const recognitionRef = useRef<any>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const startedAtRef = useRef(0);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const virtualTier1Ref = useRef(false);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const rafRef = useRef<number | null>(null);
  const [bars, setBars] = useState<[number, number, number]>([6, 10, 6]);

  const stopAnalyser = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (audioCtxRef.current) {
      try {
        void audioCtxRef.current.close();
      } catch {}
      audioCtxRef.current = null;
    }
    setBars([6, 10, 6]);
    onAudioLevel?.(0);
  }, [onAudioLevel]);

  const startAnalyser = useCallback((stream: MediaStream) => {
    stopAnalyser();
    try {
      const AC = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (!AC) return;
      const ctx = new AC();
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 64;
      analyser.smoothingTimeConstant = 0.6;
      const source = ctx.createMediaStreamSource(stream);
      source.connect(analyser);
      const data = new Uint8Array(analyser.frequencyBinCount);
      audioCtxRef.current = ctx;

      const tick = () => {
        analyser.getByteFrequencyData(data);
        // Sample 3 voice-band frequency buckets and map 0..255 -> 4..16px
        const b0 = Math.max(4, Math.min(16, Math.round(4 + ((data[1] + data[2]) / 510) * 14)));
        const b1 = Math.max(4, Math.min(18, Math.round(4 + ((data[3] + data[4] + data[5]) / 765) * 16)));
        const b2 = Math.max(4, Math.min(16, Math.round(4 + ((data[6] + data[7]) / 510) * 14)));
        setBars([b0, b1, b2]);
        const avg = (data[1] + data[2] + data[3] + data[4] + data[5] + data[6]) / (6 * 255);
        onAudioLevel?.(Math.min(1, avg * 1.8));
        rafRef.current = requestAnimationFrame(tick);
      };
      rafRef.current = requestAnimationFrame(tick);
    } catch {}
  }, [stopAnalyser]);

  useEffect(() => {
    setLang(readStoredLang());
    const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    const ua = navigator.userAgent || "";
    setTier1Supported(Boolean(SR) && !isBrokenWebView(ua));
    setTier2Supported(
      typeof MediaRecorder !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia),
    );
  }, []);

  const releaseMic = useCallback(() => {
    stopAnalyser();
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      try {
        recorderRef.current.stop();
      } catch {}
    }
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
  }, []);

  const stopRecognition = useCallback(() => {
    const rec = recognitionRef.current;
    recognitionRef.current = null;
    if (rec) {
      try {
        rec.stop();
      } catch {}
    }
  }, []);

  useEffect(() => {
    return () => {
      stopRecognition();
      releaseMic();
    };
  }, [releaseMic, stopRecognition]);

  const appendText = useCallback(
    (text: string) => {
      const base = baseRef.current;
      const next = `${base}${base ? " " : ""}${text}`.trimStart();
      onChange(next);
    },
    [onChange],
  );

  const uploadClip = useCallback(
    async (blob: Blob, durationSec: number) => {
      if (blob.size > MAX_BYTES) {
        setNotice("That clip is too long to upload. Please try a shorter note.");
        setPhase("idle");
        return;
      }
      setPhase("transcribing");
      try {
        const form = new FormData();
        form.append("audio", blob, "voice.webm");
        form.append("lang", lang);
        form.append("duration_sec", String(durationSec));
        const res = await fetch(`${API_BASE}/api/chat/transcribe`, {
          method: "POST",
          headers: getAuthHeaders(),
          body: form,
        });
        if (!res.ok) {
          let detail: any = null;
          try {
            detail = await res.json();
          } catch {}
          setNotice(parseErrorDetail(detail, "Could not transcribe that clip. Please type your message."));
          return;
        }
        const data = await res.json();
        if (data?.text) appendText(String(data.text));
        else setNotice("No speech detected. Please try again a little closer to the mic.");
      } catch {
        setNotice("Could not reach the transcription service. Please type your message.");
      } finally {
        setPhase("idle");
      }
    },
    [appendText, lang],
  );

  const finishTier2 = useCallback(() => {
    const secondsSpoken = Math.max(1, Math.round((Date.now() - startedAtRef.current) / 1000));
    const chunks = chunksRef.current;
    chunksRef.current = [];
    const mime = recorderRef.current?.mimeType || "audio/webm";
    releaseMic();
    recorderRef.current = null;
    const blob = new Blob(chunks, { type: mime });
    if (blob.size <= 1) {
      setPhase("idle");
      return;
    }
    void uploadClip(blob, Math.min(secondsSpoken, MAX_SECONDS));
  }, [releaseMic, uploadClip]);

  const startTier2 = useCallback(async () => {
    setNotice(null);
    baseRef.current = value.trim();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      startAnalyser(stream);
      const mime = pickMimeType();
      const recorder = new MediaRecorder(stream, {
        ...(mime ? { mimeType: mime } : {}),
        audioBitsPerSecond: 24_000,
      });
      recorderRef.current = recorder;
      chunksRef.current = [];
      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) chunksRef.current.push(event.data);
      };
      recorder.onstop = () => finishTier2();
      recorder.start(250);
      startedAtRef.current = Date.now();
      setSeconds(0);
      setPhase("recording");
      timerRef.current = setInterval(() => {
        const elapsed = Math.floor((Date.now() - startedAtRef.current) / 1000);
        setSeconds(elapsed);
        if (elapsed >= MAX_SECONDS) {
          if (timerRef.current) {
            clearInterval(timerRef.current);
            timerRef.current = null;
          }
          try {
            recorder.stop();
          } catch {}
          setPhase("transcribing");
        }
      }, 250);
    } catch (err: any) {
      releaseMic();
      setPhase("idle");
      const name = err?.name || "";
      if (name === "NotAllowedError" || name === "SecurityError") {
        setNotice("Microphone access blocked. Allow mic permission in browser settings or type below.");
      } else {
        setNotice("Could not start the microphone. Please type your message.");
      }
    }
  }, [finishTier2, releaseMic, value]);

  const stopTier2 = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      try {
        recorder.stop();
      } catch {}
      setPhase("transcribing");
    } else {
      releaseMic();
      setPhase("idle");
    }
  }, [releaseMic]);

  const startTier1 = useCallback(() => {
    const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SR) {
      void startTier2();
      return;
    }
    setNotice(null);
    baseRef.current = value.trim();
    const rec = new SR();
    rec.lang = lang;
    rec.interimResults = true;
    rec.continuous = false;
    rec.maxAlternatives = 1;
    virtualTier1Ref.current = true;
    let pulseTimer: ReturnType<typeof setTimeout> | null = null;
    const pulseTier1 = (strength: number) => {
      if (pulseTimer) clearTimeout(pulseTimer);
      const b0 = Math.round(6 + strength * 8);
      const b1 = Math.round(8 + strength * 10);
      const b2 = Math.round(5 + strength * 8);
      setBars([b0, b1, b2]);
      onAudioLevel?.(strength);
      pulseTimer = setTimeout(() => {
        setBars([6, 10, 6]);
        onAudioLevel?.(0.15);
      }, 220);
    };
    rec.onspeechstart = () => pulseTier1(0.75);
    rec.onresult = (event: any) => {
      pulseTier1(0.95);
      let full = "";
      for (let i = 0; i < event.results.length; i += 1) {
        full += event.results[i][0]?.transcript || "";
      }
      appendText(full);
    };
    let started = false;
    const startWatchdog = setTimeout(() => {
      if (started) return;
      try {
        rec.abort();
      } catch {}
      recognitionRef.current = null;
      virtualTier1Ref.current = false;
      if (tier2Supported) {
        void startTier2();
      } else {
        setPhase("idle");
        setNotice("Voice pack is downloading or unavailable. Please type your message for now.");
      }
    }, 2000);
    rec.onstart = () => {
      started = true;
      clearTimeout(startWatchdog);
    };
    rec.onend = () => {
      clearTimeout(startWatchdog);
      recognitionRef.current = null;
      virtualTier1Ref.current = false;
      setPhase("idle");
    };
    rec.onerror = (event: any) => {
      clearTimeout(startWatchdog);
      const code = event?.error || "";
      recognitionRef.current = null;
      virtualTier1Ref.current = false;
      if (code === "aborted" || code === "no-speech") {
        setPhase("idle");
        return;
      }
      if (FALLBACK_ERRORS.has(code) && tier2Supported) {
        // Tier 1 is broken on this device/browser; record and upload instead.
        void startTier2();
        return;
      }
      setPhase("idle");
      if (code === "not-allowed" || code === "service-not-allowed") {
        setNotice("Microphone access blocked. Allow mic permission in browser settings or type below.");
      } else {
        setNotice("Voice input is unavailable right now. Please type your message.");
      }
    };
    recognitionRef.current = rec;
    try {
      rec.start();
      setPhase("recording");
    } catch {
      recognitionRef.current = null;
      if (tier2Supported) void startTier2();
      else {
        setPhase("idle");
        setNotice("Voice input is unavailable right now. Please type your message.");
      }
    }
  }, [appendText, lang, startTier2, tier2Supported, value]);

  const handleMic = useCallback(() => {
    if (disabled) return;
    setNotice(null);
    if (phase === "transcribing") return;
    if (phase === "recording") {
      if (recognitionRef.current) {
        stopRecognition();
        setPhase("idle");
      } else {
        stopTier2();
      }
      return;
    }
    if (tier1Supported) startTier1();
    else void startTier2();
  }, [disabled, phase, startTier1, startTier2, stopRecognition, stopTier2, tier1Supported]);

  const cycleLang = useCallback(() => {
    if (phase !== "idle") return;
    const index = LANGS.findIndex((l) => l.code === lang);
    const next = LANGS[(index + 1) % LANGS.length];
    setLang(next.code);
    try {
      window.localStorage.setItem(STORAGE_KEY, next.code);
    } catch {}
  }, [lang, phase]);

  const recording = phase === "recording";
  useEffect(() => {
    onRecordingChange?.(recording);
  }, [recording, onRecordingChange]);

  if (!tier1Supported && !tier2Supported) return null;

  const busy = phase === "transcribing";
  const langLabel = LANGS.find((l) => l.code === lang)?.label || "EN";

  return (
    <div className="relative flex items-center gap-1.5">
      {notice && (
        <div
          role="status"
          className="absolute bottom-full right-0 mb-2 w-[228px] rounded-md border border-hairline bg-surface px-2.5 py-2 text-[11px] leading-snug text-ink-muted shadow-sm"
        >
          {notice}
        </div>
      )}
      {busy && <span className="text-[11px] text-ink-faint">Transcribing…</span>}
      <button
        type="button"
        onClick={cycleLang}
        disabled={phase !== "idle"}
        className="h-6 min-w-6 rounded-md border border-hairline px-1 text-[10px] font-medium text-ink-muted transition-colors hover:text-ink disabled:opacity-40"
        aria-label={`Voice language: ${langLabel}. Tap to change.`}
        title="Voice language"
      >
        {langLabel}
      </button>
      <button
        type="button"
        onClick={handleMic}
        disabled={disabled || busy}
        className={`relative flex h-8 w-8 items-center justify-center transition-colors disabled:opacity-40 ${
          recording
            ? "rounded-full bg-[#E5484D] text-white shadow-sm"
            : "rounded-md text-ink-muted hover:bg-canvas hover:text-ink"
        }`}
        aria-label={recording ? "Stop voice input" : "Start voice input"}
        title={recording ? "Stop and transcribe" : "Voice input"}
      >
        {recording && (
          <svg
            className="pointer-events-none absolute -inset-[3px] h-[38px] w-[38px] -rotate-90"
            viewBox="0 0 36 36"
            aria-hidden="true"
          >
            <circle
              cx="18"
              cy="18"
              r="16"
              fill="none"
              stroke="#FCA5A5"
              strokeWidth="2"
              strokeLinecap="round"
              strokeDasharray="100.53"
              strokeDashoffset={(100.53 * Math.min(seconds, MAX_SECONDS)) / MAX_SECONDS}
              className="transition-[stroke-dashoffset] duration-200 linear"
            />
          </svg>
        )}
        {busy ? (
          <Loader2 className="h-4 w-4 animate-spin" />
        ) : recording ? (
          <span className="flex items-center justify-center gap-[2.5px] h-4" aria-hidden="true">
            <span className="w-[2.5px] rounded-full bg-white transition-[height] duration-75" style={{ height: `${bars[0]}px` }} />
            <span className="w-[2.5px] rounded-full bg-white transition-[height] duration-75" style={{ height: `${bars[1]}px` }} />
            <span className="w-[2.5px] rounded-full bg-white transition-[height] duration-75" style={{ height: `${bars[2]}px` }} />
          </span>
        ) : (
          <Mic className="h-4 w-4" />
        )}
      </button>
    </div>
  );
}
