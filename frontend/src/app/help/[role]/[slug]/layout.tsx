import type { Metadata } from "next";
import React from "react";
import { getArticleBySlug, HELP_ROLE_TRACKS, normalizeHelpRoleParam } from "@/lib/helpDocsData";

interface HelpArticleLayoutProps {
  children: React.ReactNode;
  params: { role: string; slug: string };
}

export async function generateMetadata({
  params,
}: {
  params: { role: string; slug: string };
}): Promise<Metadata> {
  const role = normalizeHelpRoleParam(params.role);
  const article = role ? getArticleBySlug(role, params.slug) : undefined;
  const track = role ? HELP_ROLE_TRACKS.find((t) => t.id === role) : undefined;

  if (!article || !track) {
    return {
      title: "Guide Not Found",
      robots: { index: false, follow: false },
    };
  }

  return {
    title: `${article.title} (${article.guideCode})`,
    description: article.summary,
    robots: {
      index: false,
      follow: false,
    },
  };
}

export default function HelpArticleLayout({ children }: HelpArticleLayoutProps) {
  return <>{children}</>;
}
