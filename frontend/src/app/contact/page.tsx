import Link from "next/link";
import { ArrowRight, BookOpen, Check, Mail, ScanLine, ShieldCheck } from "lucide-react";
import { PilotInquiryForm } from "@/components/landing/PilotInquiryForm";
import { ScrollReveal, WordRevealText } from "@/components/landing/ScrollReveal";

const conversationTopics = [
  {
    icon: ScanLine,
    title: "See a paper go through the workflow",
    description: "Walk through scanned answer sheets, rubric-aligned marks, and visual evidence together.",
  },
  {
    icon: ShieldCheck,
    title: "Map it to your institute",
    description: "Discuss batches, faculty review, student onboarding, and your test cadence.",
  },
  {
    icon: BookOpen,
    title: "Plan a practical pilot",
    description: "Choose a suitable upcoming paper and agree on a pilot scope with your team.",
  },
];

export default function ContactPage() {
  return (
    <div className="relative w-full overflow-hidden bg-canvas-soft">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-[440px] opacity-70"
        style={{
          backgroundImage:
            "linear-gradient(to right, var(--grid-line) 1px, transparent 1px), linear-gradient(to bottom, var(--grid-line) 1px, transparent 1px)",
          backgroundSize: "28px 28px",
          maskImage: "linear-gradient(to bottom, rgba(0,0,0,0.7), transparent)",
        }}
      />

      <main className="relative z-10 max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 pt-10 sm:pt-16 pb-16 sm:pb-24">
        <header className="max-w-3xl mx-auto text-center space-y-5 sm:space-y-6 mb-10 sm:mb-14">
          <div className="animate-landing-mount-blur inline-flex items-center gap-2 px-3 py-1 rounded-full border border-hairline bg-surface text-[11px] sm:text-xs font-medium text-ink-secondary">
            <span className="h-1.5 w-1.5 rounded-full bg-accent-green" />
            Institute pilots &amp; product conversations
          </div>
          <h1 className="text-3xl sm:text-5xl md:text-[56px] font-bold tracking-[-0.03em] text-ink leading-[1.12] sm:leading-[1.06]">
            <WordRevealText text="Let’s put one of your papers through PaperGrade." baseDelayMs={100} stepMs={58} />
          </h1>
          <p className="animate-landing-mount-blur text-sm sm:text-base md:text-lg text-ink-secondary leading-relaxed max-w-2xl mx-auto" style={{ animationDelay: "420ms" }}>
            Tell us how your institute runs descriptive tests. We’ll use that context to shape a useful walkthrough and discuss whether a pilot fits your next test cycle.
          </p>
        </header>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 lg:gap-8 items-start">
          <section className="lg:col-span-5 space-y-5">
            <ScrollReveal>
              <div className="rounded-xl border border-hairline bg-surface p-5 sm:p-6 shadow-notion-card space-y-5">
                <div className="space-y-1.5">
                  <div className="text-[11px] font-mono uppercase tracking-wider text-primary font-semibold">A focused first conversation</div>
                  <h2 className="notion-heading-2 text-xl sm:text-2xl text-ink">Bring your real workflow.</h2>
                  <p className="text-sm text-ink-muted leading-relaxed">We can focus the discussion on the papers, people, and review steps your team already uses.</p>
                </div>
                <div className="space-y-4">
                  {conversationTopics.map(({ icon: Icon, title, description }, index) => (
                    <div key={title} className="flex gap-3 border-t border-hairline pt-4">
                      <span className="h-8 w-8 rounded-md bg-canvas-soft border border-hairline flex items-center justify-center shrink-0">
                        <Icon className="h-4 w-4 text-primary" />
                      </span>
                      <div className="space-y-0.5">
                        <h3 className="text-sm font-semibold text-ink">{title}</h3>
                        <p className="text-xs text-ink-muted leading-relaxed">{description}</p>
                      </div>
                      <span className="sr-only">Step {index + 1}</span>
                    </div>
                  ))}
                </div>
                <div className="rounded-lg bg-canvas-soft border border-hairline p-3.5 flex gap-2.5">
                  <Check className="h-4 w-4 text-accent-green shrink-0 mt-0.5" />
                  <p className="text-xs text-ink-muted leading-relaxed">No student answer sheets or sensitive exam material are needed to start the conversation.</p>
                </div>
              </div>
            </ScrollReveal>

            <ScrollReveal delayMs={100}>
              <div className="rounded-xl border border-hairline bg-surface p-4 sm:p-5 flex items-center justify-between gap-4">
                <div className="min-w-0">
                  <div className="text-[11px] font-mono uppercase tracking-wider text-ink-muted font-semibold mb-1">Prefer email?</div>
                  <a href="mailto:support@papergradeai.in" className="inline-flex items-center gap-2 text-sm font-medium text-ink hover:text-primary transition-colors break-all">
                    <Mail className="h-4 w-4 shrink-0" /> support@papergradeai.in
                  </a>
                </div>
                <Link href="/help" className="text-xs text-ink-muted hover:text-primary transition-colors inline-flex items-center gap-1 shrink-0">
                  Help Center <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            </ScrollReveal>
          </section>

          <ScrollReveal className="lg:col-span-7" delayMs={80}>
            <section className="rounded-xl border border-hairline bg-surface p-5 sm:p-7 shadow-notion-card">
              <header className="mb-5 pb-4 border-b border-hairline">
                <div className="text-[11px] font-mono uppercase tracking-wider text-ink-muted font-semibold mb-1">Pilot inquiry</div>
                <h2 className="notion-heading-2 text-xl sm:text-2xl text-ink">Tell us a little about your institute.</h2>
                <p className="text-xs sm:text-sm text-ink-muted mt-1.5 leading-relaxed">Share a way to reach you and the approximate size of the first batch. We’ll follow up to coordinate next steps.</p>
              </header>
              <PilotInquiryForm />
            </section>
          </ScrollReveal>
        </div>
      </main>
    </div>
  );
}
