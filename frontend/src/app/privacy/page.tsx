import React from "react";
import Link from "next/link";
import {
  Shield,
  Lock,
  FileCheck,
  Database,
  CheckCircle2,
  XCircle,
  Users,
  Camera,
  Sparkles,
} from "lucide-react";

export const metadata = {
  title: "Privacy Policy",
  description:
    "PaperGrade AI Privacy Policy covering 360-day document retention, optional Google Drive BYOS, Parent Portal privacy, live camera capture, and Mark AI data handling.",
  alternates: {
    canonical: "/privacy",
  },
};

export default function PrivacyPolicyPage() {
  return (
    <div className="min-h-screen bg-canvas-soft text-ink flex flex-col selection:bg-primary/20 selection:text-ink overflow-x-hidden">
      {/* Main Content */}
      <main className="flex-1 w-full max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-12 sm:py-16 space-y-6">
        <div className="pb-5 border-b border-hairline space-y-2.5">
          <div className="animate-landing-mount-blur inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-surface border border-hairline text-xs font-medium text-ink-secondary">
            <span className="h-1.5 w-1.5 rounded-full bg-primary shrink-0" />
            <Shield className="w-3.5 h-3.5 text-ink-muted shrink-0" />
            <span>Compliance &amp; Transparency</span>
          </div>
          <h1
            className="animate-landing-mount-blur notion-heading-2 sm:text-[32px] text-ink"
            style={{ animationDelay: "100ms" }}
          >
            Privacy Policy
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
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink flex items-center gap-2">
              <Lock className="w-4 h-4 text-ink-muted shrink-0" />
              <span>1. Overview &amp; Commitment</span>
            </h2>
            <p>
              PaperGrade AI (&quot;we,&quot; &quot;our,&quot; or &quot;us&quot;) provides an AI-assisted handwritten exam evaluation, academic analytics, and parent communication platform for educational institutions. We are committed to protecting the privacy of educational institutes, directors, branch managers, faculty, parents/guardians, and students.
            </p>
            <p>
              This Privacy Policy explains what information we collect, how it is processed and retained, and how students, guardians, and staff retain control over their educational records and examination documents.
            </p>
          </section>

          <section className="pt-5 border-t border-hairline space-y-2.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink flex items-center gap-2">
              <Database className="w-4 h-4 text-ink-muted shrink-0" />
              <span>2. Information We Collect</span>
            </h2>
            <ul className="list-disc pl-5 space-y-1.5">
              <li>
                <strong className="font-semibold text-ink">Account Credentials &amp; Roster Details:</strong> Full name, institutional or personal email address, assigned roll number, phone numbers (including verified parent/guardian mobile numbers provided by your institute), and salted cryptographic password hashes.
              </li>
              <li>
                <strong className="font-semibold text-ink">Academic &amp; Submission Data:</strong> Live camera-captured answer scripts (PDFs), official question papers, teacher-locked rubrics, criterion marks, topic mastery analytics, revaluation requests, and faculty feedback annotations.
              </li>
              <li>
                <strong className="font-semibold text-ink">Mark AI Chat Data:</strong> Written queries and assistant responses stored per user within role-based retention limits. Optional voice notes sent to Mark AI are transcribed in memory only and discarded immediately—raw audio is never stored on disk or retained.
              </li>
              <li>
                <strong className="font-semibold text-ink">Security &amp; Active Session Telemetry:</strong> IP addresses, browser/device identifiers, and session tokens used strictly for rate-limiting, active device management in Settings, and security auditing.
              </li>
            </ul>
          </section>

          <section className="p-4 sm:p-5 rounded-md border border-hairline bg-canvas-soft space-y-3.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink flex items-center gap-2">
              <FileCheck className="w-4 h-4 text-primary shrink-0" />
              <span>3. Optional Google OAuth 2.0 &amp; Google Drive (BYOS) Integration</span>
            </h2>
            <p>
              PaperGrade AI offers an <strong className="font-semibold text-ink">optional</strong> <em>Bring Your Own Storage</em> (BYOS) feature. Because PaperGrade AI already preserves your graded exam PDFs in cloud storage for <strong className="font-semibold text-ink">360 days</strong> after result publication, linking a Google Drive account is <strong className="font-semibold text-ink">not required</strong> to take exams or view graded scripts. Connecting Google Drive is only recommended if you want to keep permanent personal copies beyond the 360-day retention period.
            </p>

            <div className="space-y-1.5">
              <h3 className="text-xs font-semibold text-ink">Scope Usage</h3>
              <p className="text-[13px]">
                When you choose to connect your Google Account, PaperGrade AI requests only the minimal non-sensitive scope:
              </p>
              <code className="inline-block max-w-full break-all px-2.5 py-1 rounded-xs border border-hairline bg-surface font-mono text-xs text-primary">
                https://www.googleapis.com/auth/drive.file
              </code>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div className="p-3.5 rounded-md border border-hairline bg-surface space-y-1.5">
                <span className="font-semibold text-ink flex items-center gap-1.5">
                  <CheckCircle2 className="w-3.5 h-3.5 text-accent-green shrink-0" />
                  <span>What PaperGrade AI CAN do</span>
                </span>
                <p className="text-ink-muted leading-relaxed">
                  Create a dedicated folder titled{" "}
                  <code className="font-mono text-ink bg-canvas-soft px-1 py-0.5 rounded-xs border border-hairline">
                    My Drive/PaperGrade AI
                  </code>{" "}
                  and save your published, graded exam PDFs into it when Drive linking is enabled.
                </p>
              </div>

              <div className="p-3.5 rounded-md border border-hairline bg-surface space-y-1.5">
                <span className="font-semibold text-ink flex items-center gap-1.5">
                  <XCircle className="w-3.5 h-3.5 text-ink-muted shrink-0" />
                  <span>What PaperGrade AI CANNOT do</span>
                </span>
                <p className="text-ink-muted leading-relaxed">
                  PaperGrade AI <strong className="font-semibold text-ink">cannot</strong> view, search, read, modify, or delete any of your personal files, photos, Google Docs, or other folders in your Google Drive.
                </p>
              </div>
            </div>

            <p className="text-xs text-ink-muted leading-relaxed">
              Google user data received via OAuth (such as your Google account ID, email, and display avatar) is used solely to authenticate your sign-in and optionally link your Google Drive folder. We <strong className="font-semibold text-ink">never</strong> transfer, sell, or disclose Google user data to third parties, external advertising networks, or unauthorized AI training pipelines.
            </p>
          </section>

          <section className="pt-5 border-t border-hairline space-y-2.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink">
              4. 360-Day Cloud Document Retention &amp; Permanent Ledger
            </h2>
            <p>
              Student answer submissions and graded PDF scripts are stored securely in encrypted Cloudflare R2 object storage located in the Asia-Pacific region.
            </p>
            <p>
              Under our <strong className="font-semibold text-ink">360-day cloud document retention policy</strong>, submitted scripts and annotated paper PDFs remain accessible in the PaperGrade portal for <strong className="font-semibold text-ink">360 days</strong> following final result publication. After 360 days, cloud PDF files may be automatically removed from server storage.
            </p>
            <p>
              Numerical scores, question-level rubric marks, topic mastery analytics, and revaluation records remain preserved in the institutional academic ledger. Any copies optionally archived to your connected <code className="font-mono text-xs text-ink bg-canvas-soft px-1 py-0.5 rounded-xs border border-hairline">My Drive/PaperGrade AI</code> folder remain permanently in your personal Google Drive indefinitely.
            </p>
          </section>

          <section className="pt-5 border-t border-hairline space-y-2.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink flex items-center gap-2">
              <Users className="w-4 h-4 text-ink-muted shrink-0" />
              <span>5. Parent Portal Privacy &amp; Anonymized Benchmarks</span>
            </h2>
            <p>
              PaperGrade AI provides a strictly <strong className="font-semibold text-ink">read-only Parent Portal</strong> so verified guardians can monitor their child&apos;s academic progress without exposing peer data:
            </p>
            <ul className="list-disc pl-5 space-y-1.5">
              <li>
                <strong className="font-semibold text-ink">Verified Child Linking:</strong> Parent accounts are linked strictly to verified student records managed by the institute&apos;s Branch Manager and authenticated via registered guardian mobile login. Parents with multiple enrolled children can switch seamlessly between linked child profiles.
              </li>
              <li>
                <strong className="font-semibold text-ink">Read-Only Access:</strong> Guardians can inspect published marks, graded answer sheets, missed-test status, topic analytics, and revaluation decisions for their own linked child(ren) only, and cannot submit exams, alter grades, or file appeals directly.
              </li>
              <li>
                <strong className="font-semibold text-ink">Anonymized Class Benchmark Gate (n &ge; 10):</strong> To protect classroom privacy, anonymized batch/class average comparison lines on Parent Analytics are displayed <strong className="font-semibold text-ink">only when at least 10 students</strong> have been evaluated in that exam (<code className="font-mono text-xs text-ink bg-canvas-soft px-1 py-0.5 rounded-xs border border-hairline">n &ge; 10</code>). Individual peer names, toppers, or other students&apos; scores are never shown to parents or students.
              </li>
            </ul>
          </section>

          <section className="pt-5 border-t border-hairline space-y-2.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink flex items-center gap-2">
              <Camera className="w-4 h-4 text-ink-muted shrink-0" />
              <span>6. Live Camera Exam Capture &amp; Integrity Checks</span>
            </h2>
            <p>
              To protect assessment fairness during live exam windows, PaperGrade AI requires students to capture and upload handwritten answer pages directly using their device&apos;s live camera—uploading pre-saved gallery images or device PDFs is disabled for live student submissions.
            </p>
            <p>
              Submitted answer sheets undergo automated integrity verification to help faculty identify duplicate or copied paper submissions. Any flagged scripts are surfaced exclusively to authorized branch staff for human review.
            </p>
          </section>

          <section className="pt-5 border-t border-hairline space-y-2.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-primary shrink-0" />
              <span>7. Mark AI Assistant Data Handling &amp; Privacy</span>
            </h2>
            <p>
              Mark AI is a role-scoped academic assistant designed to help students revise, help parents understand score breakdowns, and assist faculty and directors with branch and institute insights.
            </p>
            <ul className="list-disc pl-5 space-y-1.5">
              <li>
                <strong className="font-semibold text-ink">Strict Role Isolation:</strong> Mark AI only accesses records belonging to your authenticated role scope (own papers for Students; linked child(ren) for Parents; assigned branch for Branch Managers; own institute for Directors).
              </li>
              <li>
                <strong className="font-semibold text-ink">Private Conversations:</strong> Your chat sessions with Mark are private to your account, are never visible to peers or other students, and are never used to re-grade or alter official examination marks.
              </li>
              <li>
                <strong className="font-semibold text-ink">Chat History Retention &amp; Session Caps:</strong> Up to <strong className="font-semibold text-ink">10 chat sessions</strong> are stored per user (older sessions are automatically removed). Student and Parent chat histories are retained for <strong className="font-semibold text-ink">45 days</strong>; Branch Manager and Institute Director chat histories are retained for <strong className="font-semibold text-ink">14 days</strong>.
              </li>
              <li>
                <strong className="font-semibold text-ink">Exam-Window Pause &amp; Student Well-Being:</strong> Mark AI automatically locks for students while an active exam submission window (and its grace period) is open. If a user expresses severe emotional distress or self-harm, Mark immediately provides the free, confidential 24/7 <strong className="font-semibold text-ink">Tele-MANAS (14416)</strong> helpline.
              </li>
            </ul>
          </section>

          <section className="pt-5 border-t border-hairline space-y-2.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink">
              8. Data Sharing &amp; Third-Party Processors
            </h2>
            <p>
              We do not sell student, parent, or institutional data. Data is processed exclusively by our verified operational sub-processors:
            </p>
            <ul className="list-disc pl-5 space-y-1.5">
              <li>
                <strong className="font-semibold text-ink">Cloudflare Inc.:</strong> Edge DNS, DDoS mitigation, and encrypted object storage (R2).
              </li>
              <li>
                <strong className="font-semibold text-ink">GigaNodes VPS:</strong> Dedicated private application runtime server.
              </li>
              <li>
                <strong className="font-semibold text-ink">Brevo (Sendinblue):</strong> Transactional email verification OTPs and administrative security alerts.
              </li>
              <li>
                <strong className="font-semibold text-ink">Google Gemini API:</strong> Academic rubric evaluation, topic tagging, and Mark AI responses under strict zero-data-retention enterprise terms.
              </li>
            </ul>
          </section>

          <section className="pt-5 border-t border-hairline space-y-2.5">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink">
              9. User Rights, Active Sessions &amp; Revocation
            </h2>
            <p>
              You have the right to access, correct, or request the deletion of your personal data at any time. You can review and sign out of active devices directly from your portal <strong className="font-semibold text-ink">Settings</strong> page, and you can disconnect your Google account and revoke PaperGrade AI&apos;s Drive access immediately via:
            </p>
            <p>
              Your Google Account Security Settings at{" "}
              <a
                href="https://myaccount.google.com/permissions"
                target="_blank"
                rel="noreferrer"
                className="text-primary underline hover:text-primary-active break-all"
              >
                https://myaccount.google.com/permissions
              </a>
              , or directly from the Settings page inside your PaperGrade portal.
            </p>
          </section>

          <section className="pt-5 border-t border-hairline space-y-3">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink">
              10. Contact &amp; Privacy Inquiries
            </h2>
            <p>
              If you have any questions regarding this Privacy Policy or wish to report a privacy or security inquiry, please contact our administrative data team:
            </p>
            <div className="p-4 rounded-md border border-hairline bg-canvas-soft font-mono text-xs space-y-1.5 text-ink-secondary">
              <div className="break-all">
                Email:{" "}
                <a href="mailto:support@papergradeai.in" className="text-primary hover:underline">
                  support@papergradeai.in
                </a>
              </div>
              <div className="break-all">
                Domain:{" "}
                <a href="https://www.papergradeai.in" className="text-primary hover:underline">
                  https://www.papergradeai.in
                </a>
              </div>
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
            <Link href="/terms" className="hover:text-ink transition-colors">
              Terms of Service
            </Link>
            <Link href="/privacy" className="text-ink font-medium underline underline-offset-4">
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
