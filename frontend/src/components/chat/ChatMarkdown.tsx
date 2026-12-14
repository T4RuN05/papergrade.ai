"use client";

import dynamic from "next/dynamic";
import "katex/dist/katex.min.css";

const ChemStructureBlock = dynamic(() => import("./ChemStructureBlock"), { ssr: false });

function normalizeChemMarkdown(raw: string): string {
  // Normalize \[...\] and \(...\) to $$...$$ / $...$, and wrap bare \ce{...} outside math delimiters
  const s = raw
    .replace(/\\\[([\s\S]*?)\\\]/g, (_, inner) => `$$${inner}$$`)
    .replace(/\\\((.*?)\\\)/g, (_, inner) => `$${inner}$`);
  return s
    .split(/(\$\$[\s\S]*?\$\$|\$[^$\n]+?\$)/g)
    .map((part, idx) => {
      if (idx % 2 === 1) return part; // already inside $...$ or $$...$$
      return part.replace(/\\ce\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}/g, (m) => `$${m}$`);
    })
    .join("");
}

export const RichMarkdown = dynamic(
  async () => {
    await import("katex");
    await import("katex/contrib/mhchem");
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
      const normalized = normalizeChemMarkdown(text);
      return (
        <div className="max-w-none text-ink-secondary [&_p]:my-1 [&_ul]:my-1 [&_ul]:list-disc [&_ul]:pl-4 [&_ol]:my-1 [&_ol]:list-decimal [&_ol]:pl-4 [&_li]:my-0.5 [&_li]:pl-0.5 [&_li]:marker:text-ink-faint [&_code]:text-[11px]">
          <ReactMarkdown
            remarkPlugins={[remarkGfm, remarkMath]}
            rehypePlugins={[rehypeKatex]}
            components={{
              code: ({ className, children, ...props }) => {
                const match = /language-(smiles|chem-reaction)/.exec(className || "");
                if (match) {
                  return (
                    <ChemStructureBlock
                      code={String(children)}
                      mode={match[1] as "smiles" | "chem-reaction"}
                    />
                  );
                }
                return (
                  <code className={className} {...props}>
                    {children}
                  </code>
                );
              },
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
            {normalized}
          </ReactMarkdown>
        </div>
      );
    };
  },
  { ssr: false }
);
