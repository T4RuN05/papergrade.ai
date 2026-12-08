"use client";

import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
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
export interface VoiceMicHandle {
  /** Stop listening/recording and discard anything not yet transcribed. */
  stop: () => void;
}

const VoiceMicButton = forwardRef<VoiceMicHandle, VoiceMicButtonProps>(function VoiceMicButton(
  { value, onChange, disabled = false, onAudioLevel, onRecordingChange },
  ref,
) {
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
  const levelRef = useRef(0);
  const baselineRef = useRef(0);
  // Bumped by stop(): an in-flight transcription that started under an older
  // generation must never write its text into a composer that already sent.
  const generationRef = useRef(0);
  const [bars, setBars] = useState<[number, number, number]>([5, 6, 5]);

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
    levelRef.current = 0;
    baselineRef.current = 0;
    setBars([5, 6, 5]);
    onAudioLevel?.(0);
  }, [onAudioLevel]);

  const startAnalyser = useCallback((stream: MediaStream) => {
    stopAnalyser();
    try {
      const AC = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (!AC) return;
      const ctx = new AC();
      const analyser = ctx.createAnalyser();
      // 512 bins is ~86 Hz each at 48 kHz. The old fftSize of 64 gave 690 Hz
      // bins, so DC, desk bumps and low rumble all landed in the bins the bars
      // read and spiked the whole visual.
      analyser.fftSize = 512;
      analyser.smoothingTimeConstant = 0.5;
      analyser.minDecibels = -90;
      analyser.maxDecibels = -20;
      const source = ctx.createMediaStreamSource(stream);
      source.connect(analyser);
      const data = new Uint8Array(analyser.frequencyBinCount);
      audioCtxRef.current = ctx;

      const binHz = ctx.sampleRate / analyser.fftSize;
      const binAt = (hz: number) => Math.min(data.length - 1, Math.max(1, Math.round(hz / binHz)));
      // Speech lives ~120 Hz-3.4 kHz. Read only that band, and read it as three
      // sub-bands so a low hum cannot lift every bar at once.
      const voiceLo = binAt(120);
      const voiceHi = binAt(3400);
      const bands: Array<[number, number]> = [
        [binAt(150), binAt(550)],
        [binAt(550), binAt(1500)],
        [binAt(1500), binAt(3400)],
      ];
      const bandAvg = (from: number, to: number) => {
        let sum = 0;
        for (let i = from; i <= to; i += 1) sum += data[i];
        return sum / ((to - from + 1) * 255);
      };

      let lastEmit = 0;
      const tick = (now: number) => {
        analyser.getByteFrequencyData(data);
        const raw = bandAvg(voiceLo, voiceHi);
        // Track the room's own noise floor: it drops quickly and rises slowly,
        // so silence reads ~0 whether the mic is quiet or the room is loud.
        const floor = baselineRef.current;
        baselineRef.current = raw < floor ? floor + (raw - floor) * 0.3 : floor + (raw - floor) * 0.004;
        const gate = Math.max(0, (raw - baselineRef.current * 1.15) / 0.5);
        const shaped = Math.min(1, Math.pow(gate, 0.8));

        // Asymmetric smoothing: open fast enough to feel live, close gently so
        // single frames never spike or flicker.
        const prev = levelRef.current;
        const next = prev + (shaped - prev) * (shaped > prev ? 0.3 : 0.08);
        levelRef.current = next;

        if (now - lastEmit >= 50) {
          lastEmit = now;
          const bar = (from: number, to: number, min: number, max: number) => {
            const value = Math.max(0, (bandAvg(from, to) - baselineRef.current * 1.15) / 0.5);
            return Math.round(min + Math.min(1, Math.pow(value, 0.8)) * (max - min));
          };
          setBars([
            bar(bands[0][0], bands[0][1], 5, 12),
            bar(bands[1][0], bands[1][1], 6, 16),
            bar(bands[2][0], bands[2][1], 5, 12),
          ]);
          onAudioLevel?.(next);
        }
        rafRef.current = requestAnimationFrame(tick);
      };
      rafRef.current = requestAnimationFrame(tick);
    } catch {}
  }, [stopAnalyser, onAudioLevel]);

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

  /** Hard stop: no upload, no transcript, mic released. Used when the user sends. */
  const stopVoice = useCallback(() => {
    generationRef.current += 1;
    baseRef.current = "";
    const rec = recognitionRef.current;
    recognitionRef.current = null;
    virtualTier1Ref.current = false;
    if (rec) {
      try {
        // Detach first: `onend`/`onerror` would otherwise keep reporting state
        // for a session the composer no longer owns.
        rec.onresult = null;
        rec.onend = null;
        rec.onerror = null;
        rec.onspeechstart = null;
        rec.abort();
      } catch {}
    }
    chunksRef.current = [];
    const recorder = recorderRef.current;
    recorderRef.current = null;
    if (recorder) {
      try {
        recorder.onstop = null;
        recorder.stop();
      } catch {}
    }
    releaseMic();
    setNotice(null);
    setPhase("idle");
  }, [releaseMic]);

  useImperativeHandle(ref, () => ({ stop: stopVoice }), [stopVoice]);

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
      const generation = generationRef.current;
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
          if (generation !== generationRef.current) return;
          setNotice(parseErrorDetail(detail, "Could not transcribe that clip. Please type your message."));
          return;
        }
        const data = await res.json();
        if (generation !== generationRef.current) return;
        if (data?.text) appendText(String(data.text));
        else setNotice("No speech detected. Please try again a little closer to the mic.");
      } catch {
        if (generation !== generationRef.current) return;
        setNotice("Could not reach the transcription service. Please type your message.");
      } finally {
        if (generation === generationRef.current) setPhase("idle");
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
    // Tier 1 gives no audio stream, so decay a small envelope instead of
    // snapping the veil to a hard peak on every result.
    let pulseTimer: ReturnType<typeof setInterval> | null = null;
    let pulseLevel = 0.08;
    const paintTier1 = () => {
      pulseLevel = Math.max(0.08, pulseLevel * 0.8);
      setBars([
        Math.round(5 + pulseLevel * 8),
        Math.round(6 + pulseLevel * 12),
        Math.round(5 + pulseLevel * 8),
      ]);
      onAudioLevel?.(pulseLevel);
    };
    const bumpTier1 = (strength: number) => {
      pulseLevel = Math.max(pulseLevel, Math.min(0.5, strength));
      if (!pulseTimer) pulseTimer = setInterval(paintTier1, 90);
    };
    const stopPulse = () => {
      if (pulseTimer) {
        clearInterval(pulseTimer);
        pulseTimer = null;
      }
      pulseLevel = 0.08;
      setBars([5, 6, 5]);
      onAudioLevel?.(0);
    };
    rec.onspeechstart = () => bumpTier1(0.26);
    rec.onresult = (event: any) => {
      bumpTier1(0.4);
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
      stopPulse();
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
      stopPulse();
      recognitionRef.current = null;
      virtualTier1Ref.current = false;
      setPhase("idle");
    };
    rec.onerror = (event: any) => {
      clearTimeout(startWatchdog);
      stopPulse();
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
    if (!recording) {
      // Drop any level from the last frame so the parent can never keep a
      // stale value pulsing the veil after the mic stops.
      levelRef.current = 0;
      onAudioLevel?.(0);
    }
  }, [recording, onAudioLevel, onRecordingChange]);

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
            <span className="w-[2.5px] rounded-full bg-white transition-[height] duration-150 ease-out" style={{ height: `${bars[0]}px` }} />
            <span className="w-[2.5px] rounded-full bg-white transition-[height] duration-150 ease-out" style={{ height: `${bars[1]}px` }} />
            <span className="w-[2.5px] rounded-full bg-white transition-[height] duration-150 ease-out" style={{ height: `${bars[2]}px` }} />
          </span>
        ) : (
          <Mic className="h-4 w-4" />
        )}
      </button>
    </div>
  );
});

export default VoiceMicButton;
