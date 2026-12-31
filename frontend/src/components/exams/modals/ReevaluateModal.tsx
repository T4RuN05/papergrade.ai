"use client";

import React, { useState, useEffect } from "react";
import { RotateCcw, Sparkles, Cpu, Cloud, AlertTriangle } from "lucide-react";
import { ModalCard } from "@/components/ui";
import type { VertexBatchModel } from "@/lib/types";

export type ReevalEngineChoice = "GEMINI_POOL" | "AI_GATEWAY_QWEN" | "VERTEX_BATCH";

export interface ReevalTarget {
  scope: "selected" | "all" | "stale_rubric";
  submissionIds?: string[];
  label: string;
  hasPublishedPapers?: boolean;
}

interface ReevaluateModalProps {
  isOpen: boolean;
  onClose: () => void;
  target: ReevalTarget | null;
  defaultEvaluationMode?: "REALTIME" | "VERTEX_BATCH";
  defaultRealtimeEngine?: "GEMINI_POOL" | "AI_GATEWAY_QWEN";
  defaultVertexBatchModel?: VertexBatchModel;
  aiGatewayAvailable?: boolean;
  aiGatewayModel?: string | null;
  vertexBatchAvailable?: boolean;
  isSubmitting?: boolean;
  onConfirm: (options: {
    evaluation_mode: "REALTIME" | "VERTEX_BATCH";
    realtime_engine: "GEMINI_POOL" | "AI_GATEWAY_QWEN";
    vertex_batch_model?: VertexBatchModel;
    preserve_manual_overrides: boolean;
  }) => void;
}

export function ReevaluateModal({
  isOpen,
  onClose,
  target,
  defaultEvaluationMode = "REALTIME",
  defaultRealtimeEngine = "GEMINI_POOL",
  defaultVertexBatchModel = "gemini-3.8-flash",
  aiGatewayAvailable = false,
  aiGatewayModel,
  vertexBatchAvailable = false,
  isSubmitting = false,
  onConfirm,
}: ReevaluateModalProps) {
  const [engineChoice, setEngineChoice] = useState<ReevalEngineChoice>("GEMINI_POOL");
  const [batchModel, setBatchModel] = useState<VertexBatchModel>("gemini-3.8-flash");
  const [preserveManualOverrides, setPreserveManualOverrides] = useState(false);

  useEffect(() => {
    if (!isOpen) return;
    if (defaultEvaluationMode === "VERTEX_BATCH" && vertexBatchAvailable) {
      setEngineChoice("VERTEX_BATCH");
    } else if (defaultRealtimeEngine === "AI_GATEWAY_QWEN" && aiGatewayAvailable) {
      setEngineChoice("AI_GATEWAY_QWEN");
    } else {
      setEngineChoice("GEMINI_POOL");
    }
    setBatchModel(
      defaultVertexBatchModel === "gemini-3-flash-preview"
        ? "gemini-3-flash-preview"
        : "gemini-3.8-flash"
    );
    setPreserveManualOverrides(false);
  }, [
    isOpen,
    defaultEvaluationMode,
    defaultRealtimeEngine,
    defaultVertexBatchModel,
    aiGatewayAvailable,
    vertexBatchAvailable,
  ]);

  if (!target) return null;

  const qwenLabel = aiGatewayModel ? aiGatewayModel.replace(/^alibaba\//, "") : "Qwen";

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (engineChoice === "VERTEX_BATCH") {
      onConfirm({
        evaluation_mode: "VERTEX_BATCH",
        realtime_engine: "GEMINI_POOL",
        vertex_batch_model: batchModel,
        preserve_manual_overrides: preserveManualOverrides,
      });
    } else {
      onConfirm({
        evaluation_mode: "REALTIME",
        realtime_engine: engineChoice,
        preserve_manual_overrides: preserveManualOverrides,
      });
    }
  };

  return (
    <ModalCard
      isOpen={isOpen}
      onClose={onClose}
      title="Re-evaluate Submissions"
      disableClose={isSubmitting}
      preventBackdropClose={isSubmitting}
      maxWidth="max-w-lg"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        <p className="text-xs text-ink-muted -mt-1">{target.label}</p>
        {target.hasPublishedPapers && (
          <div className="flex items-start gap-2.5 rounded-md border border-amber-300/80 dark:border-amber-800/70 bg-amber-50/70 dark:bg-amber-950/30 p-3 text-xs text-amber-900 dark:text-amber-200">
            <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
            <div className="space-y-1 leading-relaxed">
              <p className="font-semibold">Already-published papers included</p>
              <p>
                Published papers sent for re-evaluation will be unpublished, held in{" "}
                <span className="font-mono font-semibold">Needs Review</span> until you manually
                clear and republish them, and students will receive a notification with their before
                and after marks upon republication.
              </p>
            </div>
          </div>
        )}

        <div className="space-y-2">
          <label className="block text-xs font-semibold text-ink">Evaluation Engine</label>
          <div className="grid grid-cols-1 gap-2">
            <button
              type="button"
              onClick={() => setEngineChoice("GEMINI_POOL")}
              className={`flex items-start gap-3 rounded-lg border p-3 text-left transition-colors cursor-pointer ${
                engineChoice === "GEMINI_POOL"
                  ? "border-primary bg-primary/5"
                  : "border-hairline bg-surface hover:bg-canvas-soft/60"
              }`}
            >
              <Sparkles className="h-4 w-4 text-primary shrink-0 mt-0.5" />
              <div className="min-w-0 flex-1">
                <div className="text-xs font-semibold text-ink">
                  Gemini Free Pool{" "}
                  <span className="text-[10px] font-normal text-ink-muted">/ multikey, realtime</span>
                </div>
                <p className="text-[11px] text-ink-muted mt-0.5">
                  Processes selected papers in roll-number order using the rotating Gemini key pool.
                </p>
              </div>
            </button>

            <button
              type="button"
              disabled={!aiGatewayAvailable}
              onClick={() => setEngineChoice("AI_GATEWAY_QWEN")}
              className={`flex items-start gap-3 rounded-lg border p-3 text-left transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${
                engineChoice === "AI_GATEWAY_QWEN"
                  ? "border-primary bg-primary/5"
                  : "border-hairline bg-surface hover:bg-canvas-soft/60 cursor-pointer"
              }`}
            >
              <Cpu className="h-4 w-4 text-primary shrink-0 mt-0.5" />
              <div className="min-w-0 flex-1">
                <div className="text-xs font-semibold text-ink">
                  {qwenLabel}{" "}
                  <span className="text-[10px] font-normal text-ink-muted">/ AI Gateway, single key</span>
                </div>
                <p className="text-[11px] text-ink-muted mt-0.5">
                  {aiGatewayAvailable
                    ? "Realtime grading via AI Gateway Qwen model with no Gemini pool fallback."
                    : "AI Gateway key is not configured on this server."}
                </p>
              </div>
            </button>

            <button
              type="button"
              disabled={!vertexBatchAvailable}
              onClick={() => setEngineChoice("VERTEX_BATCH")}
              className={`flex items-start gap-3 rounded-lg border p-3 text-left transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${
                engineChoice === "VERTEX_BATCH"
                  ? "border-primary bg-primary/5"
                  : "border-hairline bg-surface hover:bg-canvas-soft/60 cursor-pointer"
              }`}
            >
              <Cloud className="h-4 w-4 text-primary shrink-0 mt-0.5" />
              <div className="min-w-0 flex-1">
                <div className="text-xs font-semibold text-ink">
                  Vertex Batch{" "}
                  <span className="text-[10px] font-normal text-ink-muted">/ paid, async</span>
                </div>
                <p className="text-[11px] text-ink-muted mt-0.5">
                  {vertexBatchAvailable
                    ? "Paid Google Vertex AI Batch queue (asynchronous, up to 72 hours, no realtime fallback)."
                    : "Vertex Batch is not enabled/configured for this exam."}
                </p>
              </div>
            </button>
          </div>
        </div>

        {engineChoice === "VERTEX_BATCH" && vertexBatchAvailable && (
          <div className="space-y-1.5 rounded-md border border-hairline bg-canvas-soft/60 p-3">
            <label className="block text-xs font-semibold text-ink">Batch Model</label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setBatchModel("gemini-3.8-flash")}
                className={`rounded-md border px-3 py-2 text-left text-xs transition-colors cursor-pointer ${
                  batchModel === "gemini-3.8-flash"
                    ? "border-primary bg-primary/5 text-ink font-semibold"
                    : "border-hairline bg-surface text-ink-secondary hover:bg-canvas-soft"
                }`}
              >
                <div>Gemini 3.8 Flash</div>
                <div className="text-[10px] font-normal text-ink-muted">Default ($0.75/$3.75 per 1M)</div>
              </button>
              <button
                type="button"
                onClick={() => setBatchModel("gemini-3-flash-preview")}
                className={`rounded-md border px-3 py-2 text-left text-xs transition-colors cursor-pointer ${
                  batchModel === "gemini-3-flash-preview"
                    ? "border-primary bg-primary/5 text-ink font-semibold"
                    : "border-hairline bg-surface text-ink-secondary hover:bg-canvas-soft"
                }`}
              >
                <div>Gemini 3 Flash Preview</div>
                <div className="text-[10px] font-normal text-ink-muted">~3.4× cheaper ($0.25/$1.50 per 1M)</div>
              </button>
            </div>
          </div>
        )}

        <label className="flex items-start gap-2.5 rounded-md border border-hairline bg-canvas-soft/60 p-3 cursor-pointer select-none">
          <input
            type="checkbox"
            checked={preserveManualOverrides}
            onChange={(e) => setPreserveManualOverrides(e.target.checked)}
            className="mt-0.5 h-3.5 w-3.5 rounded border-hairline accent-primary"
          />
          <div className="text-xs">
            <span className="font-medium text-ink block">Preserve manual teacher overrides</span>
            <span className="text-[11px] text-ink-muted">
              Leave unchecked to cleanly re-grade every question against the current approved rubric.
            </span>
          </div>
        </label>

        <div className="flex items-center justify-end gap-2 pt-2 border-t border-hairline">
          <button
            type="button"
            onClick={onClose}
            disabled={isSubmitting}
            className="notion-btn-utility"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={isSubmitting}
            className="notion-btn-primary disabled:opacity-50"
          >
            <RotateCcw className={`h-3.5 w-3.5 shrink-0 ${isSubmitting ? "animate-spin" : ""}`} />
            <span>{isSubmitting ? "Queueing..." : "Start Re-evaluation"}</span>
          </button>
        </div>
      </form>
    </ModalCard>
  );
}
