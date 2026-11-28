import type { Metadata } from "next";
import { SITE_NAME, SITE_URL } from "@/lib/seoSchema";

export const metadata: Metadata = {
  title: "Contact & Pilot Inquiries",
  description:
    "Talk with PaperGrade AI about a coaching institute pilot, a product walkthrough, or your examination workflow.",
  alternates: { canonical: "/contact" },
  openGraph: {
    title: `Contact PaperGrade AI | ${SITE_NAME}`,
    description:
      "Share your institute's examination workflow and coordinate a PaperGrade AI pilot or product walkthrough.",
    url: `${SITE_URL}/contact`,
  },
};

export default function ContactLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
