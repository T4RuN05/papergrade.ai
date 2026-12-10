"use client";

import dynamic from "next/dynamic";
import "katex/dist/katex.min.css";

export const RichMarkdown = dynamic(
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
        <div className="max-w-none text-ink-secondary [&_p]:my-1 [&_ul]:my-1 [&_ul]:list-disc [&_ul]:pl-4 [&_ol]:my-1 [&_ol]:list-decimal [&_ol]:pl-4 [&_li]:my-0.5 [&_li]:pl-0.5 [&_li]:marker:text-ink-faint [&_code]:text-[11px]">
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
