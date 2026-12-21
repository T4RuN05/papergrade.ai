"use client";

import React, { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

const useIsomorphicLayoutEffect =
  typeof window !== "undefined" ? useLayoutEffect : useEffect;

type Intensity = "none" | "xs" | "sm" | "md" | "lg" | "xl" | "2xl";

export interface LiquidGlassProps {
  children?: React.ReactNode;
  width?: string;
  height?: string;
  borderRadius?: string;
  /** Thickness of the rounded bevel, as a fraction of the shorter side. */
  bevel?: number;
  /** Strength of the optical displacement. Zero leaves the backdrop undistorted. */
  refraction?: number;
  /** Frost radius in CSS pixels. Use zero for clear glass. */
  frost?: number;
  /** Optional fill/tint for the glass surface (e.g. for readable floating docks). */
  tint?: string;
  blurIntensity?: "sm" | "md" | "lg" | "xl";
  glowIntensity?: Intensity;
  shadowIntensity?: Intensity;
  className?: string;
  style?: React.CSSProperties;
  onClick?: (e: React.MouseEvent<HTMLDivElement>) => void;
  onAnimationEnd?: React.AnimationEventHandler<HTMLDivElement>;
  "data-phase"?: string;
  ariaLabel?: string;
  title?: string;
}

const strength: Record<Intensity, number> = {
  none: 0,
  xs: 0.25,
  sm: 0.45,
  md: 0.65,
  lg: 0.8,
  xl: 1,
  "2xl": 1.25,
};

const clamp = (n: number, a: number, b: number) => Math.max(a, Math.min(b, n));

/**
 * Snell's law optical displacement field & Fresnel bevel highlight generator
 * for a rounded-rectangle signed distance field (1.48 IOR + interior magnification).
 */
function displacement(
  width: number,
  height: number,
  radius: number,
  bevel: number,
  refraction: number
) {
  const factor = Math.min(1, 420 / Math.max(width, height));
  const w = Math.max(2, Math.round(width * factor));
  const h = Math.max(2, Math.round(height * factor));
  const map = document.createElement("canvas");
  map.width = w;
  map.height = h;
  const ctx = map.getContext("2d")!;
  const reflection = document.createElement("canvas");
  reflection.width = w;
  reflection.height = h;
  const reflectionCtx = reflection.getContext("2d")!;
  const highlights = reflectionCtx.createImageData(w, h);
  const pixels = ctx.createImageData(w, h);
  const r = clamp(radius, 1, Math.min(width, height) / 2);
  const rim = Math.max(1.5, Math.min(width, height) * bevel);
  const extent = Math.max(
    1,
    (rim * 2.4 + Math.max(width, height) * 0.025) * refraction
  );

  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const px = ((x + 0.5) / w) * width - width / 2;
      const py = ((y + 0.5) / h) * height - height / 2;
      const qx = Math.abs(px) - width / 2 + r;
      const qy = Math.abs(py) - height / 2 + r;
      const ax = Math.max(qx, 0);
      const ay = Math.max(qy, 0);
      const length = Math.hypot(ax, ay);
      const inside = -(length + Math.min(Math.max(qx, qy), 0) - r);
      const nx = Math.sign(px) * (length ? ax / length : Number(qx > qy));
      const ny = Math.sign(py) * (length ? ay / length : Number(qy >= qx));
      const curve = clamp(1 - inside / rim, 0, 1);
      const incident = Math.asin(clamp(curve, 0, 0.997));
      const bend =
        Math.tan(incident - Math.asin(Math.sin(incident) / 1.48)) *
        rim *
        refraction;
      const i = y * w + x;
      const dx = -nx * bend - px * 0.04 * refraction;
      const dy = -ny * bend - py * 0.04 * refraction;
      const nz = Math.sqrt(Math.max(0, 1 - curve * curve));
      const fresnel = 0.045 + 0.955 * (1 - nz) ** 5;

      highlights.data.set([244, 249, 255, 255 * curve * 0.65 * fresnel], 4 * i);
      pixels.data[4 * i] = clamp(128 + (127 * dx) / extent, 0, 255);
      pixels.data[4 * i + 1] = clamp(128 + (127 * dy) / extent, 0, 255);
      pixels.data[4 * i + 2] = 128;
      pixels.data[4 * i + 3] = 255;
    }
  }

  ctx.putImageData(pixels, 0, 0);
  reflectionCtx.putImageData(highlights, 0, 0);
  return {
    reflection: reflection.toDataURL(),
    map: map.toDataURL(),
    scale: 2 * extent,
  };
}

export function LiquidGlass({
  children,
  width,
  height,
  borderRadius = "32px",
  bevel = 0.16,
  refraction = 1.15,
  frost,
  tint,
  blurIntensity,
  shadowIntensity = "md",
  glowIntensity = "sm",
  className = "",
  style,
  onClick,
  onAnimationEnd,
  "data-phase": dataPhase,
  ariaLabel,
  title,
}: LiquidGlassProps) {
  const host = useRef<HTMLDivElement>(null);
  const uid = "liquid-" + useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const fieldKeyRef = useRef<string>("");
  const [field, setField] = useState<{
    url: string;
    reflection: string;
    scale: number;
  } | null>(null);

  const frostPx = clamp(
    frost ?? (blurIntensity ? { sm: 1, md: 3, lg: 6, xl: 10 }[blurIntensity] : 0),
    0,
    24
  );

  // Measure before first paint so the refractive rim and edge highlights are
  // present from frame one and animate in together with the host.
  useIsomorphicLayoutEffect(() => {
    const node = host.current;
    if (!node) return;

    function measure() {
      // offsetWidth/Height ignore CSS transforms so entrance animations that
      // scale the host never poison the optical displacement field.
      const boxWidth = node!.offsetWidth;
      const boxHeight = node!.offsetHeight;
      if (boxWidth <= 0 || boxHeight <= 0) return;

      // Use the declared radius rather than getComputedStyle: while the host
      // animates its border-radius, the computed value is still mid-morph.
      const declaredRadius = borderRadius.trim();
      const r = declaredRadius.endsWith("%")
        ? (Math.min(boxWidth, boxHeight) * parseFloat(declaredRadius)) / 100
        : parseFloat(declaredRadius) || 0;
      const safeBevel = clamp(bevel, 0.01, 0.49);
      const safeRefraction = clamp(refraction, 0, 3);
      const key = `${boxWidth}x${boxHeight}:${r}:${safeBevel}:${safeRefraction}`;
      // ResizeObserver fires once right after observe(); skip redundant work
      // so the rim assets are never regenerated after the pop has started.
      if (fieldKeyRef.current === key) return;
      fieldKeyRef.current = key;

      const optics = displacement(
        boxWidth,
        boxHeight,
        r,
        safeBevel,
        safeRefraction
      );
      setField({
        url: optics.map,
        reflection: optics.reflection,
        scale: optics.scale,
      });
    }

    const resize = new ResizeObserver(measure);
    resize.observe(node);
    measure();
    return () => resize.disconnect();
  }, [borderRadius, bevel, refraction, frostPx]);

  const rim = strength[shadowIntensity];
  const shadow = strength[glowIntensity];
  const effect = field
    ? `url("#${uid}") saturate(1.15) blur(${frostPx}px)`
    : `saturate(1.15) blur(${frostPx}px)`;

  const layer: React.CSSProperties = {
    position: "absolute",
    inset: 0,
    borderRadius: "inherit",
    pointerEvents: "none",
  };

  return (
    <div
      ref={host}
      role="button"
      tabIndex={0}
      aria-label={ariaLabel}
      title={title}
      onClick={onClick}
      onKeyDown={(e) => {
        if ((e.key === "Enter" || e.key === " ") && onClick) {
          e.preventDefault();
          onClick(e as unknown as React.MouseEvent<HTMLDivElement>);
        }
      }}
      className={className}
      style={{
        position: "relative",
        zIndex: 0,
        borderRadius,
        width,
        height,
        boxShadow: shadow
          ? `0 ${shadow * 8}px ${shadow * 23}px rgba(13,22,25,${shadow * 0.26})`
          : undefined,
        cursor: "pointer",
        ...style,
      }}
      data-phase={dataPhase}
      onAnimationEnd={onAnimationEnd}
    >
      {field && (
        <svg
          aria-hidden="true"
          width="0"
          height="0"
          style={{ position: "absolute", pointerEvents: "none" }}
        >
          <defs>
            <filter
              id={uid}
              x="0%"
              y="0%"
              width="100%"
              height="100%"
              colorInterpolationFilters="sRGB"
            >
              <feImage
                href={field.url}
                x="0%"
                y="0%"
                width="100%"
                height="100%"
                preserveAspectRatio="none"
                result="surface"
              />
              <feDisplacementMap
                in="SourceGraphic"
                in2="surface"
                scale={field.scale}
                xChannelSelector="R"
                yChannelSelector="G"
              />
            </filter>
          </defs>
        </svg>
      )}
      <span
        aria-hidden="true"
        data-liquid-glass-backdrop="true"
        style={{
          ...layer,
          overflow: "hidden",
          zIndex: -2,
          WebkitBackdropFilter: `saturate(1.15) blur(${frostPx}px)`,
          backdropFilter: effect,
          background: tint || "rgba(255,255,255,.035)",
        }}
      />
      <span
        aria-hidden="true"
        data-liquid-glass-backdrop="true"
        className="ring-1 ring-inset ring-white/55 dark:ring-white/15 opacity-95 dark:opacity-35"
        style={{
          ...layer,
          zIndex: -1,
          backgroundImage: field ? `url("${field.reflection}")` : undefined,
          backgroundSize: "100% 100%",
        }}
      />
      {children}
    </div>
  );
}

export const LiquidGlassCard = LiquidGlass;
