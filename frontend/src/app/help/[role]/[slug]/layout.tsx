import type { Metadata } from "next";
import React from "react";
import { getArticleBySlug, HELP_ROLE_TRACKS, RoleId } from "@/lib/helpDocsData";

interface HelpArticleLayoutProps {
  children: React.ReactNode;
  params: { role: string; slug: string };
}

export async function generateMetadata({
  params,
}: {
  params: { role: string; slug: string };
}): Promise<Metadata> {
  const role = params.role as RoleId;
  const article = getArticleBySlug(role, params.slug);
  const track = HELP_ROLE_TRACKS.find((t) => t.id === role);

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

export default function HelpArticleLayout({ children, params }: HelpArticleLayoutProps) {
  const role = params.role as RoleId;
  const article = getArticleBySlug(role, params.slug);
  const track = HELP_ROLE_TRACKS.find((t) => t.id === role);

  if (!article || !track) {
    return <>{children}</>;
  }

  return <>{children}</>;
}
