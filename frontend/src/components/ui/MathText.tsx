"use client";

import React, { useMemo, useState, useEffect } from "react";

let cachedKatex: any = null;
let katexPromise: Promise<any> | null = null;

function loadKatexAsync(): Promise<any> {
  if (cachedKatex) return Promise.resolve(cachedKatex);
  if (!katexPromise) {
    katexPromise = Promise.all([
      import("katex"),
      // @ts-expect-error -- Next.js bundles CSS side-effect imports dynamically even without TS CSS declarations
      import("katex/dist/katex.min.css"),
    ]).then(([mod]) => {
      cachedKatex = mod.default || mod;
      return cachedKatex;
    });
  }
  return katexPromise;
}

export interface MathTextProps {
  text?: string | null;
  className?: string;
  displayMode?: boolean;
  rich?: boolean;
}

interface Token {
  type: "text" | "math";
  value: string;
  display?: boolean;
}

const STOP_WORDS = /^(are|and|if|then|or|where|when|find|evaluate|prove|calculate|show|that|with|for|selection|letter|value|options?|in|of|is)\b/i;

function scanMathExpression(str: string, startIdx: number, initialPrefix: string = "") {
  let idx = startIdx;
  let mathStr = initialPrefix;

  while (idx < str.length) {
    const char = str[idx];

    if (char === "\\") {
      const cmdMatch = str.slice(idx).match(/^(\\[a-zA-Z]+)/);
      if (cmdMatch) {
        mathStr += cmdMatch[1];
        idx += cmdMatch[1].length;

        // Consume arguments: {arg1}{arg2} or [opt]{arg} or ^... or _...
        while (idx < str.length && (str[idx] === "{" || str[idx] === "[" || str[idx] === "^" || str[idx] === "_")) {
          if (str[idx] === "{" || str[idx] === "[") {
            const openC = str[idx];
            const closeC = openC === "{" ? "}" : "]";
            let depth = 0;
            let arg = "";
            while (idx < str.length) {
              const c = str[idx];
              arg += c;
              idx++;
              if (c === openC) depth++;
              else if (c === closeC) {
                depth--;
                if (depth === 0) break;
              }
            }
            mathStr += arg;
          } else if (str[idx] === "^" || str[idx] === "_") {
            mathStr += str[idx];
            idx++;
            if (idx < str.length && str[idx] === "{") {
              let depth = 0;
              let arg = "";
              while (idx < str.length) {
                const c = str[idx];
                arg += c;
                idx++;
                if (c === "{") depth++;
                else if (c === "}") {
                  depth--;
                  if (depth === 0) break;
                }
              }
              mathStr += arg;
            } else if (idx < str.length) {
              mathStr += str[idx];
              idx++;
            }
          }
        }
        continue;
      } else {
        mathStr += str.slice(idx, idx + 2);
        idx += 2;
        continue;
      }
    }

    const remaining = str.slice(idx).trimStart();
    if (STOP_WORDS.test(remaining)) {
      break;
    }

    // Stop at line breaks
    if (char === "\n" || char === "\r") {
      break;
    }

    // Stop at quotes
    if (char === '"' || char === "'" || char === "`" || char === "“" || char === "”") {
      break;
    }

    if ((char === "." || char === "?" || char === "!" || char === ":") && (idx + 1 === str.length || /\s/.test(str[idx + 1]))) {
      break;
    }

    if (char === "," && (idx + 1 === str.length || /\s+[a-zA-Z]/.test(str.slice(idx + 1)))) {
      const afterComma = str.slice(idx + 1).trimStart();
      if (STOP_WORDS.test(afterComma)) {
        break;
      }
    }

    if (char === ")" && idx + 1 < str.length && /\s*(and|or|are|then)\b/i.test(str.slice(idx + 1))) {
      break;
    }

    mathStr += char;
    idx++;
  }

  // Balance unmatched closing parentheses
  let openCount = (mathStr.match(/\(/g) || []).length;
  let closeCount = (mathStr.match(/\)/g) || []).length;
  while (closeCount > openCount && mathStr.endsWith(")")) {
    mathStr = mathStr.slice(0, -1).trimEnd();
    closeCount--;
    idx--;
  }

  // Balance unmatched closing brackets
  let openBrack = (mathStr.match(/\[/g) || []).length;
  let closeBrack = (mathStr.match(/\]/g) || []).length;
  while (closeBrack > openBrack && mathStr.endsWith("]")) {
    mathStr = mathStr.slice(0, -1).trimEnd();
    closeBrack--;
    idx--;
  }

  return { math: mathStr.trim(), nextIdx: idx };
}

export function parseLatexTokens(str: string): Token[] {
  if (!str) return [];

  // Delimited LaTeX: $, $$, \(, \[
  if (/\$|\\\(|\\\[/.test(str)) {
    const normalized = str
      .replace(/\\\[([\s\S]*?)\\\]/g, (_, m) => `$$${m}$$`)
      .replace(/\\\(([\s\S]*?)\\\)/g, (_, m) => `$${m}$`);

    const tokens: Token[] = [];
    const regex = /(\$\$[\s\S]*?\$\$|\$[^\$]+?\$)/g;
    let lastIdx = 0;
    let m;
    while ((m = regex.exec(normalized)) !== null) {
      if (m.index > lastIdx) {
        tokens.push({ type: "text", value: normalized.slice(lastIdx, m.index) });
      }
      const raw = m[1];
      const isBlock = raw.startsWith("$$");
      tokens.push({
        type: "math",
        value: isBlock ? raw.slice(2, -2) : raw.slice(1, -1),
        display: isBlock,
      });
      lastIdx = regex.lastIndex;
    }
    if (lastIdx < normalized.length) {
      tokens.push({ type: "text", value: normalized.slice(lastIdx) });
    }
    return tokens;
  }

  // Raw un-delimited LaTeX:
  const tokens: Token[] = [];
  let i = 0;

  while (i < str.length) {
    const backslashIdx = str.indexOf("\\", i);
    if (backslashIdx === -1) {
      tokens.push({ type: "text", value: str.slice(i) });
      break;
    }

    if (backslashIdx > i) {
      const textBefore = str.slice(i, backslashIdx);
      const eqPrefixMatch = textBefore.match(/([a-zA-Z0-9_]+\s*=\s*)$/);
      if (eqPrefixMatch && !/\b(if|and|or|then|where|when)\s*=\s*$/i.test(eqPrefixMatch[1])) {
        const prefix = eqPrefixMatch[1];
        const pureText = textBefore.slice(0, -prefix.length);
        if (pureText) tokens.push({ type: "text", value: pureText });
        const mathRes = scanMathExpression(str, backslashIdx, prefix);
        tokens.push({ type: "math", value: mathRes.math, display: false });
        i = mathRes.nextIdx;
        continue;
      } else {
        tokens.push({ type: "text", value: textBefore });
      }
    }

    const mathRes = scanMathExpression(str, backslashIdx, "");
    tokens.push({ type: "math", value: mathRes.math, display: false });
    i = mathRes.nextIdx;
  }

  return tokens;
}

export function hasLatexMath(str?: string | null): boolean {
  if (!str) return false;
  return /\$|\\\(|\\\[|\\(?:frac|sqrt|cos|sin|tan|sec|csc|cot|pi|theta|alpha|beta|gamma|lambda|mu|sigma|omega|Delta|triangle|int|sum|prod|times|div|pm|mp|le|ge|neq|approx|cdot|vec|hat|bar|text|[a-zA-Z]+)/.test(
    str
  );
}

function renderInlineMarkdown(text: string, keyPrefix: string): React.ReactNode[] {
  const parts: React.ReactNode[] = [];
  const pattern = /(\*\*[^*\n]+?\*\*|`[^`\n]+?`|\*(?!\s)[^*\n]+?(?<!\s)\*)/g;
  let lastIdx = 0;
  let match: RegExpExecArray | null;
  let i = 0;

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIdx) {
      parts.push(text.slice(lastIdx, match.index));
    }
    const token = match[0];
    if (token.startsWith("**") && token.endsWith("**")) {
      parts.push(
        <strong key={`${keyPrefix}-b-${i++}`} className="font-semibold text-ink not-italic">
          {token.slice(2, -2)}
        </strong>
      );
    } else if (token.startsWith("`") && token.endsWith("`")) {
      parts.push(
        <code
          key={`${keyPrefix}-c-${i++}`}
          className="font-mono text-[11px] px-1 py-0.5 rounded bg-canvas-soft border border-hairline not-italic"
        >
          {token.slice(1, -1)}
        </code>
      );
    } else if (token.startsWith("*") && token.endsWith("*")) {
      parts.push(
        <em key={`${keyPrefix}-i-${i++}`} className="italic">
          {token.slice(1, -1)}
        </em>
      );
    }
    lastIdx = match.index + token.length;
  }

  if (lastIdx < text.length) {
    parts.push(text.slice(lastIdx));
  }
  return parts.length > 0 ? parts : [text];
}

function renderLineTokens(
  line: string,
  k: any,
  displayMode: boolean,
  rich: boolean,
  keyPrefix: string
): React.ReactNode {
  if (!line) return null;
  const isLatex = hasLatexMath(line);
  if (!isLatex) {
    return rich ? <>{renderInlineMarkdown(line, keyPrefix)}</> : <span>{line}</span>;
  }

  const tokens = parseLatexTokens(line);
  return tokens.map((token, idx) => {
    if (token.type === "text") {
      return (
        <React.Fragment key={`${keyPrefix}-t-${idx}`}>
          {rich ? renderInlineMarkdown(token.value, `${keyPrefix}-t-${idx}`) : token.value}
        </React.Fragment>
      );
    }

    if (!k) {
      return (
        <span key={`${keyPrefix}-m-${idx}`} className="font-mono text-ink-muted">
          {token.value}
        </span>
      );
    }

    try {
      const html = k.renderToString(token.value, {
        displayMode: token.display ?? displayMode,
        throwOnError: false,
        output: "htmlAndMathml",
      });

      return (
        <span
          key={`${keyPrefix}-m-${idx}`}
          className="inline-math inline-block align-baseline font-normal px-0.5"
          dangerouslySetInnerHTML={{ __html: html }}
        />
      );
    } catch {
      return (
        <span key={`${keyPrefix}-m-${idx}`} className="font-mono text-ink-muted">
          {token.value}
        </span>
      );
    }
  });
}

export function MathText({ text, className = "", displayMode = false, rich = false }: MathTextProps) {
  const content = text ?? "";
  const isLatex = useMemo(() => hasLatexMath(content), [content]);
  const [katexReady, setKatexReady] = useState<boolean>(() => Boolean(cachedKatex));

  useEffect(() => {
    if (isLatex && !cachedKatex) {
      loadKatexAsync().then(() => setKatexReady(true));
    }
  }, [isLatex]);

  const renderedElements = useMemo(() => {
    if (!content) return null;
    const k = cachedKatex;

    if (!rich) {
      return renderLineTokens(content, k, displayMode, false, "inline");
    }

    const lines = content.replace(/\r\n/g, "\n").split("\n");
    return (
      <div className="space-y-1.5 whitespace-pre-wrap">
        {lines.map((rawLine, lineIdx) => {
          if (!rawLine.trim()) {
            return <div key={`ln-${lineIdx}`} className="h-1.5" />;
          }

          const bulletMatch = rawLine.match(/^([\t ]*)(?:[-*•])\s+(.*)$/);
          if (bulletMatch) {
            const indentLevel = Math.min(3, Math.floor(bulletMatch[1].replace(/\t/g, "  ").length / 2));
            return (
              <div
                key={`ln-${lineIdx}`}
                className="flex items-start gap-2"
                style={{ paddingLeft: `${indentLevel * 14 + 4}px` }}
              >
                <span className="mt-1.5 h-1.5 w-1.5 rounded-full bg-ink-muted shrink-0" />
                <div className="min-w-0 flex-1">
                  {renderLineTokens(bulletMatch[2], k, displayMode, true, `b-${lineIdx}`)}
                </div>
              </div>
            );
          }

          const numMatch = rawLine.match(/^([\t ]*)(\d+[.)])\s+(.*)$/);
          if (numMatch) {
            const indentLevel = Math.min(3, Math.floor(numMatch[1].replace(/\t/g, "  ").length / 2));
            return (
              <div
                key={`ln-${lineIdx}`}
                className="flex items-start gap-2"
                style={{ paddingLeft: `${indentLevel * 14 + 4}px` }}
              >
                <span className="font-mono text-[11px] font-semibold text-ink-muted shrink-0 mt-0.5 tabular-nums">
                  {numMatch[2]}
                </span>
                <div className="min-w-0 flex-1">
                  {renderLineTokens(numMatch[3], k, displayMode, true, `n-${lineIdx}`)}
                </div>
              </div>
            );
          }

          return (
            <div key={`ln-${lineIdx}`}>
              {renderLineTokens(rawLine, k, displayMode, true, `p-${lineIdx}`)}
            </div>
          );
        })}
      </div>
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [content, displayMode, isLatex, katexReady, rich]);

  if (!content) return null;

  if (rich) {
    return <div className={`math-text-container ${className}`}>{renderedElements}</div>;
  }
  return <span className={`math-text-container ${className}`}>{renderedElements}</span>;
}

