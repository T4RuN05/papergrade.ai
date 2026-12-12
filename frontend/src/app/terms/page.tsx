import React from "react";
import Link from "next/link";
import { FileText } from "lucide-react";

export const metadata = {
  title: "Terms of Service",
  description:
    "PaperGrade AI Terms of Service for educational institutes, directors, branch managers, parents, and students, including 360-day retention, camera-only exam rules, and Mark AI Terms.",
  alternates: {
    canonical: "/terms",
  },
};

export default function TermsOfServicePage() {
  return (
    <div className="min-h-screen bg-canvas-soft text-ink flex flex-col selection:bg-primary/20 selection:text-ink overflow-x-hidden">
      {/* Main Content */}
      <main className="flex-1 w-full max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-12 sm:py-16 space-y-6">
        <div className="pb-5 border-b border-hairline space-y-2.5">
          <div className="animate-landing-mount-blur inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-surface border border-hairline text-xs font-medium text-ink-secondary">
            <span className="h-1.5 w-1.5 rounded-full bg-primary shrink-0" />
            <FileText className="w-3.5 h-3.5 text-ink-muted shrink-0" />
            <span>Platform Agreement</span>
          </div>
          <h1
            className="animate-landing-mount-blur notion-heading-2 sm:text-[32px] text-ink"
            style={{ animationDelay: "100ms" }}
          >
            Terms of Service
          </h1>
          <p
            className="animate-landing-mount-blur text-xs sm:text-[13px] text-ink-muted"
            style={{ animationDelay: "180ms" }}
          >
            Effective Date: November 25, 2026 &middot; Last Updated: December 12, 2026
          </p>
        </div>

        <article
          className="notion-card animate-landing-mount-blur p-5 sm:p-8 space-y-7 text-[14px] leading-relaxed text-ink-secondary"
          style={{ animationDelay: "240ms" }}
        >
          <section className="space-y-2.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink">
              1. Acceptance of Terms
            </h2>
            <p>
              By accessing or using the PaperGrade AI platform located at{" "}
              <a
                href="https://www.papergradeai.in"
                className="text-primary underline hover:text-primary-active break-all"
              >
                https://www.papergradeai.in
              </a>{" "}
              (including associated subdomains, mobile web apps, and APIs), you agree to be bound by these Terms of Service. If you do not agree to these terms, do not access or use our services.
            </p>
          </section>

          <section className="pt-5 border-t border-hairline space-y-2.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink">
              2. Description of Platform
            </h2>
            <p>
              PaperGrade AI provides educational institutions, directors, branch managers, faculty, parents/guardians, and students with software workflows for exam creation, live camera-based answer script submission, handwriting evaluation against teacher-locked rubrics, topic mastery analytics, 7-day revaluation workflows, cloud document retention, and the Mark AI academic assistant.
            </p>
          </section>

          <section className="pt-5 border-t border-hairline space-y-2.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink">
              3. Account Integrity, Security &amp; Parent Portal Access
            </h2>
            <ul className="list-disc pl-5 space-y-1.5">
              <li>
                <strong className="font-semibold text-ink">Student Accounts:</strong> Students must claim and access accounts using their verified institutional roll number or linked email/Google account. Sharing account credentials or submitting on behalf of another student is strictly prohibited.
              </li>
              <li>
                <strong className="font-semibold text-ink">Parent &amp; Guardian Accounts (Read-Only):</strong> Parent Portal access is granted exclusively to guardians verified and linked to enrolled students by the institute&apos;s Branch Manager. Parent accounts are strictly read-only—guardians may view their linked child&apos;s published results, checked scripts, revaluation statuses, and analytics (including anonymized class benchmarks only when at least 10 students are evaluated in an exam), and may not submit papers, alter marks, or access other students&apos; individual scores.
              </li>
              <li>
                <strong className="font-semibold text-ink">Staff &amp; Director Accounts:</strong> Institute Directors and Branch Managers are responsible for safeguarding their credentials, active device sessions, and branch roster permissions.
              </li>
              <li>
                <strong className="font-semibold text-ink">OTP &amp; Session Controls:</strong> Password resets and mobile/email verifications use time-limited numeric OTPs. Users can inspect and revoke active login sessions from their Settings page at any time.
              </li>
            </ul>
          </section>

          <section className="pt-5 border-t border-hairline space-y-2.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink">
              4. 360-Day Cloud Retention &amp; Optional Google Drive (BYOS)
            </h2>
            <p>
              PaperGrade AI retains submitted answer sheets and graded PDF scripts in encrypted cloud storage for <strong className="font-semibold text-ink">360 days</strong> following final result publication, while keeping final marks, rubric breakdowns, and topic analytics preserved in the institutional ledger.
            </p>
            <ul className="list-disc pl-5 space-y-1.5">
              <li>
                <strong className="font-semibold text-ink">Optional Personal Archival:</strong> Linking a personal Google Drive account is completely optional and is only needed if a student or staff member wishes to preserve permanent personal copies of graded PDFs beyond the 360-day cloud retention window.
              </li>
              <li>
                When enabled, PaperGrade AI accesses Google Drive solely under the restrictive{" "}
                <code className="font-mono text-xs text-primary bg-canvas-soft px-1.5 py-0.5 rounded-xs border border-hairline">
                  drive.file
                </code>{" "}
                scope to save published PDFs inside <code className="font-mono text-xs text-ink bg-canvas-soft px-1 py-0.5 rounded-xs border border-hairline">My Drive/PaperGrade AI</code>.
              </li>
              <li>
                Users retain full ownership over files saved to their Google Drive. PaperGrade AI claims no intellectual property rights over student answer sheets or institutional exam content.
              </li>
            </ul>
          </section>

          <section className="pt-5 border-t border-hairline space-y-2.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink">
              5. Camera-Only Live Exam Capture &amp; Academic Integrity Policy
            </h2>
            <p>
              All students and staff agree to uphold strict academic honesty across live and post-exam workflows:
            </p>
            <ul className="list-disc pl-5 space-y-1.5">
              <li>
                <strong className="font-semibold text-ink">Camera-Only Live Submissions:</strong> During active exam submission windows, students must photograph and submit their handwritten pages live through the PaperGrade camera scanner within the active window and any applicable grace period. Pre-saved gallery photos and device PDF uploads are disabled for live student submissions to prevent tampering or pre-written file sharing.
              </li>
              <li>
                <strong className="font-semibold text-ink">Anti-Cheat &amp; Duplicate Sheet Policy:</strong> Students must submit only their own handwritten answer script. Photographing, copying, or uploading another student&apos;s paper—or sharing scripts across devices—is strictly prohibited. Automated integrity screening flags suspected duplicate submissions for faculty inspection and institutional disciplinary review.
              </li>
              <li>
                <strong className="font-semibold text-ink">Platform Security:</strong> Users must not submit malicious files, attempt to reverse-engineer or overload platform services, bypass rate limits, or attempt unauthorized access across branches or educational institutes.
              </li>
            </ul>
          </section>

          <section className="p-4 sm:p-5 rounded-md border border-hairline bg-canvas-soft space-y-3.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink">
              6. Mark AI Terms &amp; Conditions
            </h2>
            <p>
              Mark AI is PaperGrade&apos;s role-scoped academic assistant supporting English, Hinglish, and Minglish via text or optional in-memory voice input. By using Mark AI, you agree to the following terms:
            </p>
            <ul className="list-disc pl-5 space-y-2">
              <li>
                <strong className="font-semibold text-ink">Role-Scoped Purpose &amp; Balanced Accuracy Notice:</strong> Mark helps students revise weak topics from checked sheets and textbooks, helps parents understand their child&apos;s progress in plain language, and helps Branch Managers and Directors analyze cohort performance. AI responses may occasionally contain inaccuracies or omissions—Mark is an assistive tool and <strong className="font-semibold text-ink">never substitutes for checking your official graded answer sheet</strong> or filing a 7-day revaluation request for formal mark reviews.
              </li>
              <li>
                <strong className="font-semibold text-ink">Fair-Use Limits &amp; Retention by Role:</strong> To ensure reliable service for every user, Mark enforces strict per-role usage limits (up to <strong className="font-semibold text-ink">1,500 characters</strong> per message, up to <strong className="font-semibold text-ink">10 saved chat sessions</strong> per user, and per-minute fair-use throttling):
                <ul className="list-disc pl-5 mt-1.5 space-y-1 text-[13px]">
                  <li>
                    <strong className="font-semibold text-ink">Student:</strong> 20 messages per chat &middot; 40 messages per 24 hours &middot; 45-day chat history retention.
                  </li>
                  <li>
                    <strong className="font-semibold text-ink">Parent:</strong> 25 messages per chat &middot; 50 messages per 24 hours &middot; 45-day chat history retention.
                  </li>
                  <li>
                    <strong className="font-semibold text-ink">Branch Manager &amp; Institute Director:</strong> 40 messages per chat &middot; 100 messages per 24 hours &middot; 14-day chat history retention.
                  </li>
                </ul>
              </li>
              <li>
                <strong className="font-semibold text-ink">Anti-Abuse Rules &amp; Automatic Exam-Window Lockout:</strong> Students and parents may not use Mark to obtain peer scores, toppers, roll-number lookups, or institute-wide rankings. Users of any role may not request official Answer Keys, complete model solutions for unpublished or unattempted papers, or direct homework solving. For academic integrity, <strong className="font-semibold text-ink">Mark AI locks automatically for students during active exam submission windows</strong> (including grace periods) and unlocks once the submission window closes.
              </li>
              <li>
                <strong className="font-semibold text-ink">Reporting &amp; Feedback:</strong> If Mark provides an inaccurate, confusing, or inappropriate answer, users should use the <strong className="font-semibold text-ink">Report</strong> button directly below that response so our team can review and improve accuracy.
              </li>
            </ul>
          </section>

          <section className="pt-5 border-t border-hairline space-y-2.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink">
              7. Service Level &amp; Operational Windows
            </h2>
            <p>
              PaperGrade AI operates a time-decoupled architecture so live exam conduction and batch AI evaluation run in separate operational windows, preserving responsive performance during critical student submission periods. Overnight batch evaluations follow institutional next-day publication schedules, and results are delivered via in-portal alerts and optional push notifications.
            </p>
          </section>

          <section className="pt-5 border-t border-hairline space-y-3">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink">
              8. Contact Information
            </h2>
            <p>
              For legal inquiries, institutional licensing, or support requests:
            </p>
            <div className="p-4 rounded-md border border-hairline bg-canvas-soft font-mono text-xs space-y-1.5 text-ink-secondary">
              <div className="break-all">
                Email:{" "}
                <a href="mailto:support@papergradeai.in" className="text-primary hover:underline">
                  support@papergradeai.in
                </a>
              </div>
              <div>PaperGrade AI Operations &mdash; C-25 Tech Hub</div>
            </div>
          </section>
        </article>
      </main>

      {/* Footer */}
      <footer className="border-t border-hairline bg-canvas-soft py-6 text-xs text-ink-muted">
        <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-3 text-center sm:text-left">
          <span>&copy; {new Date().getFullYear()} PaperGrade AI. All rights reserved.</span>
          <div className="flex flex-wrap items-center justify-center gap-3">
            <span className="font-mono text-[10px] uppercase tracking-wider text-ink-faint">Legal &amp; Help</span>
            <Link href="/terms" className="text-ink font-medium underline underline-offset-4">
              Terms of Service
            </Link>
            <Link href="/privacy" className="hover:text-ink transition-colors">
              Privacy Policy
            </Link>
            <Link href="/faq" className="hover:text-ink transition-colors">
              FAQ
            </Link>
            <Link href="/help" className="hover:text-ink transition-colors">
              User Manual
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
