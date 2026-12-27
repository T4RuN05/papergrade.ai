export type RoleId = "student" | "parent" | "faculty" | "director";

export type TrackIconName = "GraduationCap" | "UserCheck" | "Users" | "Building2";

export interface ScreenshotPin {
  number: number;
  label: string;
}

export interface ScreenshotSlot {
  suggestedPath: string;
  caption: string;
  pins?: ScreenshotPin[];
}

export interface DocPrerequisite {
  who: string;
  where: string;
  rules: string;
}

export interface LabelWalkthroughRow {
  element: string;
  meaning: string;
}

export interface DocVideoChapter {
  label: string;
  startSec: number;
}

export interface DocVideoRef {
  youtubeId: string;
  startSec: number;
  label: string;
  chapters?: DocVideoChapter[];
}

const STUDENT_YT_ID = "uV27zo1gz9A";
const BM_YT_ID = "icJxGoCAiH4";

export interface DocStep {
  title: string;
  description: string;
  uiPills?: Array<{
    label: string;
    variant?:
      | "primary"
      | "utility"
      | "danger"
      | "status-green"
      | "status-amber"
      | "status-orange"
      | "field";
  }>;
  note?: string;
  noteType?: "tip" | "important" | "warning";
  screenshot?: ScreenshotSlot;
  walkthroughTable?: LabelWalkthroughRow[];
}

export interface DocArticle {
  id: string;
  slug: string;
  role: RoleId;
  guideCode: string;
  title: string;
  summary: string;
  readTimeMinutes: number;
  lastUpdated: string;
  prerequisites: DocPrerequisite;
  video?: DocVideoRef;
  screenshotSlot?: ScreenshotSlot;
  walkthroughTable?: LabelWalkthroughRow[];
  overview: string;
  steps: DocStep[];
  faq?: Array<{ question: string; answer: string }>;
}

export interface RoleTrack {
  id: RoleId;
  label: string;
  badge: string;
  description: string;
  iconName: TrackIconName;
  articles: DocArticle[];
}

export const HELP_ROLE_TRACKS: RoleTrack[] = [
  // =========================================================================
  // TRACK 1: STUDENT GUIDE (S-01 to S-08)
  // =========================================================================
  {
    id: "student",
    label: "Student Guide",
    badge: "Student Guide",
    description:
      "Install the app, claim your ID, submit live exams via camera, review graded papers and topics, request revaluations, manage 360-day retention, and use Mark AI.",
    iconName: "GraduationCap",
    articles: [
      {
        id: "s-01",
        slug: "pwa-and-account-claim",
        role: "student",
        guideCode: "S-01",
        title: "Installing the App, Claiming Your ID & Signing In",
        summary:
          "Add PaperGrade AI to your phone home screen, activate your Roll Number for the first time, and manage notifications and active devices.",
        readTimeMinutes: 4,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Enrolled students setting up their account on mobile or desktop.",
          where: "Sign-In screen (/auth/login), QR / Roll link (/auth/claim?roll=...), and Settings (/settings).",
          rules: "Sessions stay signed in for 7 days. Sign in before entering the exam classroom.",
        },
        video: {
          youtubeId: STUDENT_YT_ID,
          startSec: 10,
          label: "Install the Web App, Claim Your Roll ID, Link Parents & Enable Alerts",
          chapters: [
            { label: "Install Web App (Android & iOS)", startSec: 10 },
            { label: "Claim ID, Parent Link & Alerts", startSec: 56 },
          ],
        },
        screenshotSlot: {
          suggestedPath: "/manual/student/auth-login.png",
          caption:
            "Student Sign-In screen with password login, Google Sign-In, and the Claim Account tab.",
          pins: [
            { number: 1, label: "Student Sign-In & Claim Account tabs" },
            { number: 2, label: "Roll Number or Email and Password fields" },
            { number: 3, label: "Continue with Google option" },
          ],
        },
        overview:
          "Installing PaperGrade AI as a home-screen app gives you full-screen camera capture during live tests, instant exam alerts, and a 7-day persistent login so you never have to scramble for passwords inside the exam hall.",
        steps: [
          {
            title: "1. Install the App on iPhone, iPad, or Android",
            description:
              "On iPhone or iPad, open PaperGrade AI in Safari, tap the Share button, choose 'Add to Home Screen', and tap 'Add'. On Android, open PaperGrade AI in Chrome and accept the 'Install App' prompt—or tap 'Install Student App on this Device' below the student sign-in card.",
            uiPills: [{ label: "Install Student App on this Device", variant: "utility" }],
            screenshot: {
              suggestedPath: "/manual/student/ios-install-safari.png",
              caption: "iPhone Safari installation prompt — Safari is required to add PaperGrade AI to your iOS Home Screen.",
            },
            note: "Always use Safari on iPhone/iPad (other iOS browsers do not support Home Screen app install) and Chrome on Android so camera capture and device alerts work smoothly.",
            noteType: "tip",
          },
          {
            title: "2. Claim Your Account for the First Time",
            description:
              "If your institute gave you a Roll Number QR code or onboarding link, opening it pre-fills your Roll Number automatically. Otherwise, open the 'Claim Account' tab on the sign-in page, enter your Roll Number or Student ID, tap 'Verify & Check Status', choose an 8+ character password, and tap 'Claim Account & Sign In'.",
            uiPills: [
              { label: "Claim Account", variant: "utility" },
              { label: "Verify & Check Status", variant: "primary" },
              { label: "Claim Account & Sign In", variant: "primary" },
            ],
            screenshot: {
              suggestedPath: "/manual/student/auth-claim.png",
              caption: "First-time student activation screen for verifying your Roll Number.",
            },
            note: "Account claiming is a one-time step. On future visits, sign in directly on the Student tab.",
            noteType: "important",
          },
          {
            title: "3. Sign In with Password or Google",
            description:
              "On the Student tab, enter your Roll Number or Email and password and tap 'Sign In to Student Portal'. You can also tap 'Continue with Google' if your email matches your student profile or after linking your Google account in Settings.",
            uiPills: [
              { label: "Sign In to Student Portal", variant: "primary" },
              { label: "Continue with Google", variant: "utility" },
            ],
          },
          {
            title: "4. Link Parent Mobile & Enable Exam Alerts",
            description:
              "Right after claiming your account, if no parent phone is on file yet, tap 'Edit number' on the parent banner so your guardian can access the read-only Parent Portal. Then tap 'Enable Alerts' (or the Bell icon in the top bar) and tap 'Allow' so your phone notifies you the moment an exam opens or marks are released.",
            uiPills: [
              { label: "Edit number", variant: "utility" },
              { label: "Enable Alerts", variant: "primary" },
            ],
            screenshot: {
              suggestedPath: "/manual/student/parent-link-banner.png",
              caption: "Student Portal showing the Add your parent's number banner and Turn on device notifications prompt.",
            },
          },
          {
            title: "5. Check Notifications Anytime",
            description:
              "Tap the Bell icon in the top navigation bar anytime to review exam window alerts, published results, and revaluation decisions.",
            screenshot: {
              suggestedPath: "/manual/student/notification-bell.png",
              caption: "Notification bell and alert drawer showing exam and result updates.",
            },
          },
        ],
        faq: [
          {
            question: "Do I have to sign in again before every exam?",
            answer:
              "No. Your signed-in session stays active for 7 days on your device. Sign in from home before exam day so you are ready as soon as the submission window opens.",
          },
          {
            question: "What if I see an unfamiliar device signed into my account?",
            answer:
              "Open your Profile Avatar -> Settings -> Active Sessions & Devices and tap 'Revoke' on any session you do not recognize, or tap 'Sign Out Other Devices'.",
          },
        ],
      },
      {
        id: "s-02",
        slug: "taking-exams-and-scanning",
        role: "student",
        guideCode: "S-02",
        title: "Taking Live Exams with Camera Scan & Exam Rules",
        summary:
          "How to photograph your handwritten pages live with your device camera, reorder or retake pages, and submit safely before the window and grace period close.",
        readTimeMinutes: 5,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Students submitting handwritten answer sheets during a scheduled test.",
          where: "Student Portal (/student/portal) -> Active Exam Submission Card.",
          rules: "Camera-only capture (no gallery/device PDF uploads). Max 25 pages / 12 MB. Mark AI pauses automatically while the window is open.",
        },
        video: {
          youtubeId: STUDENT_YT_ID,
          startSec: 167,
          label: "Live Exam Scanning, Cropping, Reordering & Replacing Submissions",
        },
        screenshotSlot: {
          suggestedPath: "/manual/student/student-portal-dashboard.png",
          caption:
            "Student Portal home showing an active live exam submission card and countdown timer.",
        },
        overview:
          "To keep every assessment fair and tamper-free, live student submissions require direct camera capture through the PaperGrade scanner. You can snap pages one by one, verify clarity, reorder or delete pages, and replace your submission anytime before the window closes.",
        steps: [
          {
            title: "1. Watch the Live Window & Countdown",
            description:
              "When your Branch Manager opens an exam submission window, the active exam card appears at the top of your Student Portal with a live countdown timer. If multiple tests are open at once, use the exam selector pills to pick the right exam.",
            uiPills: [{ label: "Student Portal", variant: "utility" }],
            walkthroughTable: [
              {
                element: "Live Countdown Timer",
                meaning: "Exact minutes and seconds left before the regular submission window ends.",
              },
              {
                element: "Grace Period Banner",
                meaning: "Short extra buffer after the main timer ends so students already scanning can finish uploading.",
              },
              {
                element: "Submission Received Badge",
                meaning: "Confirms your answer sheet PDF was safely stored for your Roll Number.",
              },
            ],
          },
          {
            title: "2. Capture Pages Live with Your Camera",
            description:
              "Tap 'Scan Page (Camera)' to open your device camera and photograph Page 1 in bright, even lighting. Tap 'Scan Next Page' for each additional sheet (up to 25 pages, 12 MB total). Gallery uploads and pre-saved device PDFs are disabled during live exams.",
            uiPills: [
              { label: "Scan Page (Camera)", variant: "primary" },
              { label: "Scan Next Page", variant: "utility" },
            ],
            screenshot: {
              suggestedPath: "/manual/student/live-exam-camera-capture.png",
              caption:
                "Camera scan queue showing captured page thumbnails, page numbering, and reorder controls.",
            },
            note: "Hold your phone flat above the sheet so all four corners and page margins are visible and sharp.",
            noteType: "tip",
          },
          {
            title: "3. Crop, Reorder, Retake Blurry Pages & Submit",
            description:
              "Trim away desk edges using the responsive crop grid, check every thumbnail in the Scanned Pages list, drag cards to fix page order, and tap the Trash icon to delete and retake any blurry page. Tap 'Submit Answer Sheet' and wait for 'Submission Received'.",
            uiPills: [
              { label: "Submit Answer Sheet", variant: "primary" },
              { label: "Replace Answer Sheet", variant: "utility" },
              { label: "Keep Current", variant: "utility" },
            ],
            screenshot: {
              suggestedPath: "/manual/student/crop-and-reorder.gif",
              caption: "Dragging scanned answer sheet cards to reorder pages cleanly before submission.",
            },
            note: "If you spot a missing page before the timer ends, tap 'Replace Answer Sheet' — you can either upload a fresh scan or choose 'Keep Current' if you change your mind.",
            noteType: "important",
          },
          {
            title: "4. Academic Integrity & Exam-Window Rules",
            description:
              "Only photograph and submit your own original handwritten paper. Submitting or photographing another student's pages—or sharing the same sheet across accounts—is automatically flagged to your Branch Manager for review. While your exam window and grace period are active, Mark AI pauses automatically and reopens once the window ends.",
            note: "Never take photos of another student's answer book or share scanned pages with classmates.",
            noteType: "warning",
          },
        ],
        faq: [
          {
            question: "Why can't I upload a PDF or image from my phone gallery?",
            answer:
              "Gallery and device file uploads are disabled during live exams to prevent pre-edited, delayed, or shared scripts. Always capture pages directly with the in-portal camera button.",
          },
          {
            question: "What happens if my phone reloads while I am scanning pages?",
            answer:
              "Pages already scanned in the current browser session are temporarily preserved on your device so you can resume quickly before submitting, as long as the window or grace period is still open.",
          },
          {
            question: "Why is Mark AI paused during my exam?",
            answer:
              "To uphold exam integrity, Mark AI locks automatically while you have an active submission window or grace period open. It unlocks automatically as soon as the window closes.",
          },
        ],
      },
      {
        id: "s-03",
        slug: "results-rankings-and-keys",
        role: "student",
        guideCode: "S-03",
        title: "Viewing Graded Papers, Score Trends & Class Standings",
        summary:
          "Open your published papers in the Past Exams tab, read question-by-question feedback, view official question papers and answer keys, and check your batch rank.",
        readTimeMinutes: 4,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Students inspecting published exam results.",
          where: "Student Portal (/student/portal) -> Past Exams tab, and Paper Viewer (/student/submissions/[id]).",
          rules: "Checked answer sheet PDFs remain available online for 360 days after result publication; marks and question records stay permanent.",
        },
        video: {
          youtubeId: STUDENT_YT_ID,
          startSec: 251,
          label: "Viewing Past Exams, Class Standings, Answer Keys & Checked Sheets",
          chapters: [
            { label: "Dashboard & Score Graph", startSec: 127 },
            { label: "Past Exams, Standings & Keys", startSec: 251 },
          ],
        },
        screenshotSlot: {
          suggestedPath: "/manual/student/past-exams-list.png",
          caption:
            "Past Exams view showing subject filters, awarded marks, class averages, and paper actions.",
        },
        overview:
          "Once your Branch Manager publishes results, every checked answer sheet appears in Past Exams. You can inspect page-by-page annotations, read criterion-level feedback, compare against the official Answer Key, and view your standing within your batch.",
        steps: [
          {
            title: "1. Browse & Filter Past Exams",
            description:
              "Open the 'Past Exams' tab on your Student Portal. Filter by Subject or Status, or search by exam title. Each card shows your total marks, percentage, publication status, and quick buttons for your checked script, official files, and batch standings.",
            uiPills: [
              { label: "Past Exams", variant: "utility" },
              { label: "View Checked Paper", variant: "primary" },
            ],
          },
          {
            title: "2. Inspect Annotations on Your Checked Paper",
            description:
              "Tap 'View Checked Paper' to open your handwritten pages alongside highlighted answer regions and page score badges. Tap any highlighted question box to jump straight to its marks, your transcribed answer, and the evaluator's note.",
            screenshot: {
              suggestedPath: "/manual/student/checked-paper-viewer.png",
              caption:
                "Checked Paper Viewer showing highlighted answer regions and page score markers.",
            },
            walkthroughTable: [
              {
                element: "Highlighted Region Box",
                meaning: "Marks the exact area on your page where a question was located and graded.",
              },
              {
                element: "Page Score Pill",
                meaning: "Shows total marks awarded on that page at a glance.",
              },
              {
                element: "Official QP & Key",
                meaning: "Opens the official Question Paper and Model Answer Key side by side.",
              },
            ],
          },
          {
            title: "3. Read Criterion Breakdown & Official Answer Key",
            description:
              "Open the Question Breakdown drawer to see each marking step—what you got right, where marks were deducted, and how your answer compares against the official Question Paper and Answer Key.",
            uiPills: [
              { label: "Question Breakdown", variant: "utility" },
              { label: "Question Paper & Answer Key", variant: "utility" },
            ],
            screenshot: {
              suggestedPath: "/manual/student/question-breakdown-drawer.png",
              caption:
                "Question Breakdown drawer showing step-marking criteria and evaluator comments.",
            },
          },
          {
            title: "4. View Your Batch Class Standings",
            description:
              "Tap 'Class Standings' on a published exam card to view the top podium and your rank within your batch. For student privacy, you only see your own rank and batch-level standings—never private marks of individual classmates beyond published toppers.",
            uiPills: [{ label: "Class Standings", variant: "utility" }],
            screenshot: {
              suggestedPath: "/manual/student/class-standings-modal.png",
              caption: "Class Standings drawer showing the top podium and your batch rank.",
            },
          },
        ],
      },
      {
        id: "s-04",
        slug: "student-analytics-and-topics",
        role: "student",
        guideCode: "S-04",
        title: "Student Analytics, Topics to Revise & Solid Mastery",
        summary:
          "Understand your AI Action Plan, Score Trajectory, Lost-Marks Breakdown drawer, and chapter-level revision priorities linked to your textbooks.",
        readTimeMinutes: 5,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Students reviewing strengths, weak chapters, and mark-recovery opportunities across published exams.",
          where: "Academic Analytics (/student/analytics) and Topics Mastery & Attention (/student/analytics/topics).",
          rules: "Updates automatically as new exam results are published. Class benchmark lines only appear when at least 10 students took the test.",
        },
        video: {
          youtubeId: STUDENT_YT_ID,
          startSec: 356,
          label: "Academic Analytics, Lost-Marks Autopsy & Topic Intelligence",
        },
        screenshotSlot: {
          suggestedPath: "/manual/student/analytics-overview.png",
          caption:
            "Student Academic Analytics dashboard with KPI cards, AI Action Plan, trajectory, and topic snapshot.",
        },
        overview:
          "Academic Analytics turns your graded tests into a personalized study roadmap. Instead of guessing which chapter cost you the most marks, you can inspect exact mistake patterns and jump directly to the checked paper pages that caused them.",
        steps: [
          {
            title: "1. Read Your AI Action Plan Briefing",
            description:
              "At the top of Academic Analytics, tap the 'AI Action Plan' card to expand a concise summary of your recent performance, strongest subject areas, and highest-impact revision targets for your next test.",
            uiPills: [{ label: "AI Action Plan", variant: "utility" }],
            screenshot: {
              suggestedPath: "/manual/student/analytics-ai-briefing.png",
              caption: "Expandable AI Action Plan card summarizing key revision priorities.",
            },
          },
          {
            title: "2. Track Your Score Trajectory",
            description:
              "The Score Trajectory chart plots your percentage across published exams over time alongside the anonymized batch average (displayed whenever class size is 10 or more students) so you can spot upward trends or sudden dips early.",
            screenshot: {
              suggestedPath: "/manual/student/analytics-trajectory.png",
              caption: "Score Trajectory chart comparing your exam scores against the batch trend.",
            },
          },
          {
            title: "3. Inspect the Lost-Marks Breakdown Drawer",
            description:
              "Under 'Lost-Marks Autopsy', tap any category bar—such as conceptual gaps, careless or calculation slips, skipped questions, or presentation—to open the detail drawer. Tap 'View Paper' on any item to jump straight to that exact page and question in your checked paper.",
            uiPills: [{ label: "View Paper", variant: "primary" }],
            screenshot: {
              suggestedPath: "/manual/student/analytics-lost-marks-drawer.png",
              caption:
                "Lost-Marks Breakdown drawer listing lost marks by question with direct View Paper links.",
            },
            walkthroughTable: [
              {
                element: "Concept Gap",
                meaning: "Marks lost because a core concept, formula, or definition was missing or incorrect.",
              },
              {
                element: "Silly Slip",
                meaning: "Marks lost to arithmetic slips, sign errors, or missed units despite knowing the concept.",
              },
              {
                element: "Skipped",
                meaning: "Questions left unattempted or incomplete during the exam.",
              },
              {
                element: "View Paper",
                meaning: "Opens your checked PDF directly on the exact page and question.",
              },
            ],
          },
          {
            title: "4. Focus on Topics Needing Attention",
            description:
              "Open 'Topics Mastery & Attention' (/student/analytics/topics) on the 'Needs Attention' tab to see chapters ranked by marks lost, priority tags ('Revise Concept First' or 'Quick Win · Silly Slip'), and exact textbook title and page numbers for revision.",
            uiPills: [
              { label: "Needs Attention", variant: "status-amber" },
              { label: "Revise Concept First", variant: "danger" },
              { label: "Quick Win · Silly Slip", variant: "status-orange" },
            ],
            screenshot: {
              suggestedPath: "/manual/student/topics-needs-attention.png",
              caption:
                "Needs Attention topic cards showing mastery percentage, textbook page pointers, and priority tags.",
            },
          },
          {
            title: "5. Verify Your Solid Mastery Chapters",
            description:
              "Switch to the 'Solid Mastery' tab to review chapters where you consistently scored 75% or higher ('Full Mastery' and 'Solid Grasp'), helping you balance confidence with targeted revision.",
            uiPills: [
              { label: "Solid Mastery", variant: "status-green" },
              { label: "Full Mastery", variant: "status-green" },
            ],
            screenshot: {
              suggestedPath: "/manual/student/topics-solid-mastery.png",
              caption: "Solid Mastery tab highlighting chapters with strong, consistent accuracy.",
            },
          },
        ],
      },
      {
        id: "s-05",
        slug: "revaluations-and-bug-reports",
        role: "student",
        guideCode: "S-05",
        title: "Requesting Revaluations & Reporting Issues",
        summary:
          "Appeal specific questions within 7 days of result publication, track review decisions, and report technical or grading glitches to support.",
        readTimeMinutes: 3,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Students challenging a graded question or reporting a technical glitch.",
          where: "Student Portal -> Past Exams -> Request Revaluation, and Revaluations (/student/revaluation).",
          rules: "Revaluation requests must be submitted within 7 days of result publication.",
        },
        video: {
          youtubeId: STUDENT_YT_ID,
          startSec: 251,
          label: "Submitting Revaluation Appeals & Reporting Technical Issues",
          chapters: [
            { label: "Revaluation Appeals & Outcomes", startSec: 251 },
            { label: "Report Technical Issue", startSec: 127 },
          ],
        },
        overview:
          "If you believe a step in your answer deserves more marks after checking the official Answer Key, submit a question-level revaluation appeal within 7 days. For technical issues or display problems, use the built-in issue reporter.",
        steps: [
          {
            title: "1. Submit a Question-Level Revaluation Appeal",
            description:
              "On a published exam card (or inside your checked paper viewer), tap 'Request Revaluation'. Select only the specific question(s) you want reviewed, write a clear note explaining which step or alternative method should be checked, and submit.",
            uiPills: [{ label: "Request Revaluation", variant: "primary" }],
            screenshot: {
              suggestedPath: "/manual/student/revaluation-request.png",
              caption:
                "Revaluation appeal modal showing selectable questions and explanation field.",
            },
            note: "The revaluation button locks automatically after the 7-day post-publication window closes.",
            noteType: "important",
          },
          {
            title: "2. Track Appeal Status & Outcomes",
            description:
              "Visit 'Revaluation Appeals' (/student/revaluation) to monitor whether your appeal is 'Submitted', 'Under Review', or 'Resolved'. Once your Branch Manager completes the review, you receive a notification with the updated marks or reason.",
            uiPills: [
              { label: "Submitted", variant: "status-amber" },
              { label: "Under Review", variant: "status-orange" },
              { label: "Resolved", variant: "status-green" },
            ],
          },
          {
            title: "3. Report a Technical Issue",
            description:
              "If a page fails to load, a camera scan behaves unexpectedly, or you notice a portal bug, tap 'Report Issue' on the Support card (or in the menu). Pick a category, describe what happened, attach a screenshot if helpful, and send it directly to support.",
            uiPills: [{ label: "Report Issue", variant: "utility" }],
            screenshot: {
              suggestedPath: "/manual/student/report-issue-modal.png",
              caption: "Report Technical Issue modal for attaching screenshots and problem details.",
            },
          },
        ],
      },
      {
        id: "s-06",
        slug: "student-password-recovery",
        role: "student",
        guideCode: "S-06",
        title: "Resetting a Forgotten Password",
        summary:
          "Recover access quickly using a 6-digit Email OTP or request instant Branch Manager approval if no email is registered.",
        readTimeMinutes: 3,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Students who forgot their password.",
          where: "Sign-In page (/auth/login) -> Forgot Password.",
          rules: "Email OTP resets work immediately; Roll Number requests require Branch Manager approval.",
        },
        video: {
          youtubeId: STUDENT_YT_ID,
          startSec: 452,
          label: "Forgot Password: Email 6-Digit OTP & Branch Manager Approval",
        },
        screenshotSlot: {
          suggestedPath: "/manual/student/auth-login.png",
          caption: "Use 'Forgot Password?' on the Student Sign-In card to begin recovery.",
        },
        overview:
          "PaperGrade AI supports two ways to reset a forgotten password depending on whether your account has a verified email address on file.",
        steps: [
          {
            title: "1. Reset Immediately with Email 6-Digit OTP",
            description:
              "Tap 'Forgot Password?' on the Student Sign-In tab and enter your registered email address. Check your inbox for the 6-digit verification code, enter it on screen, set your new password, and sign in right away.",
            uiPills: [
              { label: "Forgot Password?", variant: "utility" },
              { label: "Send Verification Code", variant: "primary" },
            ],
          },
          {
            title: "2. Request Branch Manager Approval (No Email on File)",
            description:
              "If your student profile does not have an email address, enter your Roll Number on the Forgot Password screen and tap 'Request Manager Approval'. Stay on that waiting screen while your Branch Manager approves your request in person — navigating away cancels the live request.",
            uiPills: [{ label: "Request Manager Approval", variant: "primary" }],
            screenshot: {
              suggestedPath: "/manual/student/forgot-password-approval.png",
              caption: "Live waiting screen while your Branch Manager approves your password reset request.",
            },
            note: "If you already linked a Google account in Settings, you can also sign back in immediately using 'Continue with Google'.",
            noteType: "tip",
          },
        ],
      },
      {
        id: "s-07",
        slug: "account-settings-and-drive-backup",
        role: "student",
        guideCode: "S-07",
        title: "Account Settings, 360-Day Paper Retention & Optional Google Drive",
        summary:
          "Understand the 360-day cloud retention policy, optionally link Google Drive for permanent archival, check Drive storage, and manage signed-in devices.",
        readTimeMinutes: 4,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Students managing cloud storage, Google Sign-In, and active devices.",
          where: "Profile Avatar -> Settings (/settings).",
          rules: "Papers stay on PaperGrade AI for 360 days after publication. Google Drive linking is completely optional.",
        },
        video: {
          youtubeId: STUDENT_YT_ID,
          startSec: 415,
          label: "Profile Settings, 1-Click Google Sign-In & Google Drive Auto-Sync",
        },
        overview:
          "PaperGrade AI keeps your graded answer sheet PDFs accessible online for 360 days after results are published, while your marks, question scores, and topic analytics stay permanently in your academic ledger. Linking Google Drive is optional if you want to keep personal copies beyond 360 days.",
        steps: [
          {
            title: "1. Understand 360-Day Retention & Optional Google Drive",
            description:
              "Your checked answer sheet PDFs remain viewable and downloadable in PaperGrade AI for 360 days from the date results are published. After 360 days, raw paper PDFs are automatically purged while all marks and topic analytics remain intact. If you want permanent copies beyond 360 days, optionally connect your personal Google Drive so future graded papers copy into your 'My Drive/PaperGrade AI' folder.",
            uiPills: [
              { label: "Connect Personal Google Drive", variant: "primary" },
              { label: "Pause Drive Auto-Sync", variant: "utility" },
            ],
            screenshot: {
              suggestedPath: "/manual/student/settings-drive-optional.png",
              caption:
                "Settings page showing 360-day cloud retention, optional Google Drive connection, and storage meter.",
            },
            walkthroughTable: [
              {
                element: "360-Day Cloud Retention",
                meaning: "PaperGrade stores your graded script PDFs for 360 days after result publication.",
              },
              {
                element: "Optional Google Drive",
                meaning: "Not required for using PaperGrade—only needed if you want personal copies kept permanently past 360 days.",
              },
              {
                element: "Personal Google Drive Storage",
                meaning: "Shows how much of your Google Drive space is used by PaperGrade backups versus other files.",
              },
            ],
          },
          {
            title: "2. Monitor Your Drive Storage Meter",
            description:
              "When Google Drive is connected, Settings displays a storage bar separating 'PaperGrade' backups from 'Other' files in your Drive, along with free space remaining. You can pause auto-sync anytime without losing already saved Drive copies.",
          },
          {
            title: "3. Review Active Sessions & Revoke Devices",
            description:
              "Scroll to 'Active Sessions & Devices' to see every phone browser or installed app currently signed in to your account (valid up to 7 days). Tap 'Revoke' on any single device or 'Sign Out Other Devices' if you used a shared computer.",
            uiPills: [
              { label: "Active Sessions & Devices", variant: "status-green" },
              { label: "Sign Out Other Devices", variant: "danger" },
            ],
            screenshot: {
              suggestedPath: "/manual/student/settings-active-sessions.png",
              caption:
                "Active Sessions & Devices list showing current device badge and sign-out controls.",
            },
          },
        ],
      },
      {
        id: "s-08",
        slug: "mark-ai-study-mentor",
        role: "student",
        guideCode: "S-08",
        title: "Mark AI Study Mentor: Guide & Terms of Use",
        summary:
          "Learn how to ask Mark AI about your graded papers and textbooks in English, Hinglish, or Minglish, plus daily limits, exam-window lockouts, and responsible-use rules.",
        readTimeMinutes: 5,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Students using the floating Mark AI Study Mentor inside the Student Portal.",
          where: "Floating Mark AI button (bottom-right) across Student Portal & Analytics pages.",
          rules: "20 turns/chat, 40 turns/24h, 45-day chat history, max 10 saved sessions, 1,500 chars/message. Locked during active exam windows.",
        },
        screenshotSlot: {
          suggestedPath: "/manual/student/mark-ai-response.png",
          caption:
            "Mark AI Study Mentor answering a student question with structured insights and source citations.",
        },
        overview:
          "Mark AI is your personal study mentor grounded in your own evaluated papers and institute textbooks. Ask questions by typing or using the voice microphone in English, Hinglish, or Minglish—and jump directly from Mark's citations to the exact checked paper page.",
        steps: [
          {
            title: "1. Ask Questions by Text or Voice in EN / Hinglish / Minglish",
            description:
              "Open Mark from the floating button and ask natural questions such as 'Why did I lose marks in Electrostatics?', 'Mera score trend dikhao', or 'Explain Kirchhoff's law from my textbook'. Tap the Microphone button to dictate hands-free. Mark automatically responds with helpful charts, tables, or study briefs when relevant.",
            uiPills: [
              { label: "Ask Mark…", variant: "field" },
              { label: "New Chat", variant: "utility" },
              { label: "Past Chats", variant: "utility" },
            ],
          },
          {
            title: "2. Click Source Chips to Jump to Your Paper or Textbook",
            description:
              "Below Mark's answers, check the 'Sources:' strip. Textbook chips show the book title and page number, while Paper chips link directly to your checked answer script at the exact question and page so you can verify every detail.",
            screenshot: {
              suggestedPath: "/manual/student/mark-ai-citation-chip.png",
              caption:
                "Mark AI Sources strip showing clickable paper and textbook page citation chips.",
            },
          },
          {
            title: "3. Student Usage Limits & Chat History",
            description:
              "To keep Mark fast and fair for every student, student accounts have clear fair-use caps. When a chat reaches its per-chat cap, tap 'New Chat' to keep studying until your 24-hour allowance refreshes.",
            walkthroughTable: [
              { element: "Messages per Chat", meaning: "Up to 20 messages (turns) per conversation." },
              { element: "24-Hour Limit", meaning: "Up to 40 messages across any rolling 24-hour period." },
              { element: "Message Length", meaning: "Up to 1,500 characters per message." },
              { element: "Chat History", meaning: "Saved for 45 days, up to 10 most recent chat sessions." },
            ],
          },
          {
            title: "4. Strict Boundaries, Exam Lockout & Support",
            description:
              "Mark is strictly scoped to your own academic progress and textbooks. It will never reveal classmates' marks, toppers, or other Roll Numbers; it will not output official Answer Keys or solve homework for you; and it automatically locks during any active exam submission window plus grace period. If you ever feel overwhelmed or in distress, Mark immediately connects you to Tele-MANAS (14416), a free 24/7 confidential helpline.",
            note: "Use the Flag / 'Report this answer' icon below any Mark reply to send inaccurate or unhelpful answers to the support team.",
            noteType: "important",
          },
          {
            title: "5. Verification Disclaimer",
            description:
              "Mark builds answers from your evaluated scripts and textbook sections, but AI can occasionally make mistakes. Always verify your final marks, deductions, and formulas directly against your official checked answer sheet and Answer Key.",
            note: "Mark cannot change grades or submit revaluations—use 'Request Revaluation' on your exam card for official mark reviews.",
            noteType: "warning",
          },
        ],
      },
    ],
  },

  // =========================================================================
  // TRACK 2: PARENT GUIDE (P-01 to P-05)
  // =========================================================================
  {
    id: "parent",
    label: "Parent Guide",
    badge: "Parent Guide",
    description:
      "Read-only guardian access to sign in, switch between children, inspect checked papers and revaluation progress, track topic mastery, and ask Mark AI.",
    iconName: "UserCheck",
    articles: [
      {
        id: "p-01",
        slug: "parent-sign-in-and-linking",
        role: "parent",
        guideCode: "P-01",
        title: "Signing In & Linking Your Children",
        summary:
          "How parents sign in using their child's Roll Number and registered mobile number—or Google Sign-In—and switch between linked siblings.",
        readTimeMinutes: 3,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Parents and guardians registered by their child's coaching branch.",
          where: "Parent Sign-In (/parent/login) and Parent Portal (/parent/portal).",
          rules: "Read-only guardian access. Mobile number must match the number recorded by your coaching branch.",
        },
        screenshotSlot: {
          suggestedPath: "/manual/parent/parent-login.png",
          caption:
            "Parent Portal Sign-In screen accepting your child's Roll Number and registered 10-digit mobile number.",
        },
        overview:
          "The Parent Portal gives guardians a dedicated, read-only view of exam attendance, checked answer sheets, scores, and revision insights without needing your child's password.",
        steps: [
          {
            title: "1. Sign In with Roll Number & Registered Mobile",
            description:
              "Visit /parent/login (or scan the parent invite QR/link shared by your branch). Enter your child's Roll Number and your 10-digit mobile number registered with the institute, then tap 'View My Child's Results'. Confirm your child's name and batch on the verification screen to enter the Parent Portal.",
            uiPills: [
              { label: "Child's Roll Number", variant: "field" },
              { label: "Registered Mobile Number", variant: "field" },
              { label: "View My Child's Results", variant: "primary" },
            ],
            note: "If your mobile number is not recognized, ask your Branch Manager to update the guardian mobile number on your child's student profile.",
            noteType: "important",
          },
          {
            title: "2. Optional 1-Click Google Sign-In",
            description:
              "Once signed in, you can link your Google account inside Parent Settings (/parent/settings) so future visits take just one tap via 'Continue with Google'.",
            uiPills: [{ label: "Continue with Google", variant: "utility" }],
          },
          {
            title: "3. Switch Between Linked Siblings",
            description:
              "If more than one child at the institute is registered under your mobile number, use the child switcher pills at the top of the Parent Portal to switch dashboards, past exams, and analytics instantly.",
            screenshot: {
              suggestedPath: "/manual/parent/parent-child-switcher.png",
              caption:
                "Multi-child switcher on the Parent Portal header for toggling between linked siblings.",
            },
          },
        ],
      },
      {
        id: "p-02",
        slug: "parent-papers-and-revaluations",
        role: "parent",
        guideCode: "P-02",
        title: "Checking Graded Papers, Attendance & Revaluation Status",
        summary:
          "Review your child's Past Exams, inspect checked answer sheets read-only, spot missed tests, and follow 7-day revaluation outcomes.",
        readTimeMinutes: 4,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Parents checking recent exam participation, scores, and checked scripts.",
          where: "Parent Portal (/parent/portal) -> Past Exams and Paper Viewer (/parent/submissions/[id]).",
          rules: "Strictly read-only: uploading scripts and filing revaluation appeals stay with the student account.",
        },
        screenshotSlot: {
          suggestedPath: "/manual/parent/parent-dashboard.png",
          caption:
            "Parent Portal overview displaying summary counters, recent exam cards, and child details.",
        },
        overview:
          "Stay informed after every test without waiting for paper report cards. The Parent Portal mirrors your child's published results, checked script pages, and revaluation status in a read-only view.",
        steps: [
          {
            title: "1. Review Summary Counters & Past Exams",
            description:
              "Check the summary cards at the top of the Parent Portal for total graded tests, average percentage, and latest result. Scroll to 'Past Exams' and filter by Subject or Status to inspect any published test.",
            screenshot: {
              suggestedPath: "/manual/parent/parent-past-exams.png",
              caption:
                "Parent Past Exams list with subject filters, scores, and View Checked Paper actions.",
            },
          },
          {
            title: "2. Open Checked Papers & Question Criteria",
            description:
              "Tap 'View Checked Paper' on any published exam to view your child's handwritten script with highlighted answer boxes and step-by-step evaluator remarks. You can also open the official Question Paper and Answer Key to understand expected answers.",
            uiPills: [{ label: "View Checked Paper", variant: "primary" }],
            note: "If an exam shows no uploaded submission after publication, it indicates your child did not submit a script for that test.",
            noteType: "tip",
          },
          {
            title: "3. Monitor Revaluation Progress",
            description:
              "When your child submits a 7-day revaluation appeal from their Student Portal, you can follow its progress ('Submitted', 'Under Review', or 'Resolved') and view the final mark decision under Revaluation Status.",
            screenshot: {
              suggestedPath: "/manual/parent/parent-revaluation-tracking.png",
              caption:
                "Read-only revaluation status view showing appealed questions and faculty resolution.",
            },
          },
        ],
      },
      {
        id: "p-03",
        slug: "parent-analytics-and-topics",
        role: "parent",
        guideCode: "P-03",
        title: "Parent Analytics & Topics Needing Attention",
        summary:
          "Interpret your child's AI Action Plan, Score Trajectory with anonymous class benchmarks, Lost-Marks Breakdown, and chapter revision guides.",
        readTimeMinutes: 4,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Parents preparing for PTMs or supporting home study.",
          where: "Parent Academic Analytics (/parent/analytics) and Topic Intelligence (/parent/analytics/topics).",
          rules: "Anonymous class averages appear only when class size is 10 or more students to protect peer privacy.",
        },
        screenshotSlot: {
          suggestedPath: "/manual/parent/parent-analytics-overview.png",
          caption:
            "Parent Academic Analytics showing AI Action Plan, KPIs, Score Trajectory, and Lost-Marks Breakdown.",
        },
        overview:
          "Parent Analytics translates test scores into clear, everyday guidance—showing whether marks were lost to conceptual gaps or avoidable calculation slips, and highlighting exact textbook chapters to revise at home.",
        steps: [
          {
            title: "1. Read the AI Action Plan & Score Trajectory",
            description:
              "Expand 'AI Action Plan' for a plain-language summary of your child's recent progress. Below it, the Score Trajectory chart plots your child's scores over time against the anonymized class average (shown only when 10 or more students took the test).",
          },
          {
            title: "2. Inspect the Lost-Marks Breakdown",
            description:
              "Tap any bar under 'Lost-Marks Autopsy' to see exact questions where marks were lost, categorized into clear buckets (Concept Gap, Careless / Calculation Slip, Skipped, or Presentation). Tap 'View Paper' to jump straight to that answer on your child's checked script.",
            uiPills: [{ label: "View Paper", variant: "primary" }],
          },
          {
            title: "3. Review Topics Needing Attention & Solid Mastery",
            description:
              "Open 'Topic Intelligence' (/parent/analytics/topics) to see chapters labeled 'Needs Concept Revision' or 'Careless / Calculation Slip' alongside textbook titles and page numbers for home revision. Switch to 'Solid Mastery' to celebrate chapters your child has mastered.",
            uiPills: [
              { label: "Needs Concept Revision", variant: "danger" },
              { label: "Careless / Calculation Slip", variant: "status-orange" },
              { label: "Solid Mastery", variant: "status-green" },
            ],
            screenshot: {
              suggestedPath: "/manual/parent/parent-topics-attention.png",
              caption:
                "Parent Topics Intelligence showing chapters needing revision and textbook page references.",
            },
          },
        ],
      },
      {
        id: "p-04",
        slug: "parent-notifications-retention-and-support",
        role: "parent",
        guideCode: "P-04",
        title: "Notifications, Settings, 360-Day Retention & Support",
        summary:
          "Manage your 90-day parent sessions, optional Google Drive backups, 360-day paper availability, and issue reporting.",
        readTimeMinutes: 3,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Parents managing account access, device sessions, and support requests.",
          where: "Parent Settings (/parent/settings) and Support / Report Issue.",
          rules: "Parent sessions remain active up to 90 days. Checked paper PDFs stay online for 360 days after publication.",
        },
        screenshotSlot: {
          suggestedPath: "/manual/parent/parent-settings-sessions.png",
          caption:
            "Parent Account & Settings page with Linked Children, Google Drive option, and Active Sessions.",
        },
        overview:
          "Keep your Parent Portal secure and customize how you stay updated when new exam marks are published.",
        steps: [
          {
            title: "1. Understand 360-Day Paper Access & Optional Google Drive",
            description:
              "Your child's graded answer sheet PDFs remain accessible in the Parent Portal for 360 days after results are published, while marks and analytics remain available permanently. Connecting Google Drive in Parent Settings is completely optional—useful only if you want personal copies saved permanently beyond 360 days.",
            uiPills: [{ label: "Connect Google Account", variant: "primary" }],
          },
          {
            title: "2. Manage Active Sessions & Devices",
            description:
              "Parent sign-in sessions last up to 90 days. Under 'Active Sessions & Devices' in Parent Settings, you can review every signed-in browser or phone and tap 'Revoke' or 'Sign Out Other Devices' anytime.",
            uiPills: [{ label: "Sign Out Other Devices", variant: "danger" }],
          },
          {
            title: "3. Report a Technical Issue",
            description:
              "If something does not display properly or a linked child is missing, tap 'Report Technical Issue' in the footer or support card to send a screenshot and message to support, or contact your coaching branch directly to update phone numbers.",
          },
        ],
      },
      {
        id: "p-05",
        slug: "mark-ai-parent-counselor",
        role: "parent",
        guideCode: "P-05",
        title: "Mark AI Parent Counselor: Guide & Terms of Use",
        summary:
          "Use Mark AI in English or Hinglish to understand your child's scores, prepare for PTMs, and review fair-use limits and privacy safeguards.",
        readTimeMinutes: 4,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Parents using Mark AI inside the Parent Portal.",
          where: "Floating Mark AI button inside Parent Portal & Analytics pages.",
          rules: "25 turns/chat, 50 turns/24h, 45-day chat history, max 10 saved sessions, 1,500 chars/message. Strictly scoped to your linked child(ren).",
        },
        screenshotSlot: {
          suggestedPath: "/manual/parent/parent-mark-ai-response.png",
          caption:
            "Mark AI Parent Counselor explaining a child's performance with visual breakdowns and paper links.",
        },
        overview:
          "Mark AI acts as a calm, plain-language academic counselor for parents. Ask questions in English or Hinglish—like how your child performed on recent tests, why marks were deducted, or what to ask at the next Parent-Teacher Meeting.",
        steps: [
          {
            title: "1. Ask Plain-Language or Hinglish Questions",
            description:
              "Tap the Mark AI button and ask questions such as 'Summarize my child's last Physics test', 'PTM ke liye key points batao', or 'Which chapters need revision this week?'. Mark can generate score trend charts, topic tables, and clickable links directly to your child's checked answer sheet pages.",
            uiPills: [
              { label: "Ask Mark…", variant: "field" },
              { label: "Sources:", variant: "utility" },
            ],
          },
          {
            title: "2. Child-Only Privacy & Parent Usage Limits",
            description:
              "Mark strictly protects peer privacy—it only discusses your linked child(ren) and anonymized class averages (when class size is 10+). It will never disclose other students' names, ranks, or official Answer Keys.",
            walkthroughTable: [
              { element: "Messages per Chat", meaning: "Up to 25 messages (turns) per conversation." },
              { element: "24-Hour Limit", meaning: "Up to 50 messages across any rolling 24-hour period." },
              { element: "Message Length", meaning: "Up to 1,500 characters per message." },
              { element: "Chat History", meaning: "Saved for 45 days, up to 10 most recent chat sessions." },
            ],
          },
          {
            title: "3. Reporting Answers & Verification Notice",
            description:
              "If an answer ever looks unclear or inaccurate, click the Flag ('Report this answer') button below the message. Mark AI is a helpful guide, not an official grading record—please verify final marks directly on your child's checked answer sheet.",
            note: "If a message mentions severe student distress, Mark automatically surfaces the free 24/7 Tele-MANAS (14416) support helpline.",
            noteType: "important",
          },
        ],
      },
    ],
  },

  // =========================================================================
  // TRACK 3: BRANCH MANAGER GUIDE (slug id: "faculty", B-01 to B-09)
  // =========================================================================
  {
    id: "faculty",
    label: "Branch Manager Guide",
    badge: "Branch Manager Guide",
    description:
      "Install the app, enable alerts, manage batches & rosters, run live exam windows, inspect sheets & overrides, resolve appeals, and track branch analytics.",
    iconName: "Users",
    articles: [
      {
        id: "b-00",
        slug: "staff-app-setup-and-alerts",
        role: "faculty",
        guideCode: "B-01",
        title: "Installing the App, First Sign-In, Alerts & Google Link",
        summary:
          "Add PaperGrade AI to your phone home screen, sign in to the Faculty console, turn on push alerts, link your Google account for 1-tap login, and customize theme or password settings.",
        readTimeMinutes: 4,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Branch Managers, Operations Staff, and Faculty setting up their device for the first time.",
          where: "Sign-In (/auth/login), Notification Bell, Account Settings (/settings), and Left Menu.",
          rules: "Use Google Chrome on Android and Safari on iPhone (other iOS browsers do not support Home Screen install).",
        },
        video: {
          youtubeId: BM_YT_ID,
          startSec: 0,
          label: "Install the Web App, Sign In, Enable Alerts & Link Google Account",
          chapters: [
            { label: "Install Web App (Android & iOS)", startSec: 0 },
            { label: "Sign-In, Alerts & Google Link", startSec: 67 },
          ],
        },
        screenshotSlot: {
          suggestedPath: "/manual/faculty/staff-sign-in.png",
          caption: "Faculty & Staff Sign-In screen with email/password login and Continue with Google.",
        },
        overview:
          "Setting up PaperGrade AI as a home-screen app takes under two minutes and gives you instant push notifications for student password reset requests and revaluation appeals, plus one-tap Google sign-in.",
        steps: [
          {
            title: "1. Install the Web App on Android or iPhone",
            description:
              "On Android Chrome, visit papergradeai.in, tap the three-dot menu in the top corner, choose 'Install app' or 'Add to Home screen', and tap 'Install'. On iPhone, open papergradeai.in in Safari specifically, tap the Share icon at the bottom, choose 'Add to Home Screen', and tap 'Add'.",
            uiPills: [
              { label: "Install app", variant: "primary" },
              { label: "Add to Home Screen", variant: "utility" },
            ],
            note: "On iPhone, Safari is required to install the web app — Chrome or other browsers on iOS cannot add standalone web apps to the Home Screen.",
            noteType: "important",
          },
          {
            title: "2. Sign In to the Faculty Console & Save Password",
            description:
              "Open your installed PaperGrade AI app, tap 'Sign In', switch to the 'Faculty' tab, enter the email and password provided by your administrator, and tap 'Sign In to Console'. When your browser offers to save your password, tap 'Save' for faster access.",
            uiPills: [
              { label: "Faculty", variant: "utility" },
              { label: "Sign In to Console", variant: "primary" },
            ],
          },
          {
            title: "3. Enable Push Alerts via the Bell Icon",
            description:
              "Tap the Bell icon in the top bar, tap 'Allow Notifications', and tap 'Allow' on your phone's permission prompt. You will immediately receive a confirmation alert — ensuring you never miss a live student password request or incoming revaluation appeal.",
            uiPills: [{ label: "Allow Notifications", variant: "primary" }],
          },
          {
            title: "4. Link Google Account, Set Password or Switch Theme",
            description:
              "Tap your profile avatar in the top right to open Account Settings, verify your assigned institute and branch, and tap 'Link Google Account'. Once linked, you can enter your console in one tap using Google next time. If you prefer email and password instead, use 'One-Time Password Setup' in the top-left menu, where you can also toggle Light and Dark themes.",
            uiPills: [
              { label: "Link Google Account", variant: "primary" },
              { label: "One-Time Password Setup", variant: "utility" },
            ],
            screenshot: {
              suggestedPath: "/manual/faculty/staff-settings-google.png",
              caption: "Account Settings page showing assigned branch scope and Google Account Integration.",
            },
          },
        ],
      },
      {
        id: "b-01",
        slug: "batches-roster-and-resets",
        role: "faculty",
        guideCode: "B-02",
        title: "Batches, Student Roster, Parent Linking & Password Resets",
        summary:
          "Create and edit batches, manage student and guardian mobile numbers in one drawer, bulk-import from Excel, download parent invites, and approve password resets.",
        readTimeMinutes: 5,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Branch Managers managing student enrollment and parent access.",
          where: "Academic Operations -> Batches & Roster (/branch/batches and /batches/[id]).",
          rules: "Editing a student's name, email, or phone updates linked exams and submissions automatically.",
        },
        video: {
          youtubeId: BM_YT_ID,
          startSec: 152,
          label: "Creating Batches, Enrolling Students, Linking Parents & Password Resets",
          chapters: [
            { label: "Batches, Students & Parents", startSec: 152 },
            { label: "Approve Password Resets", startSec: 209 },
          ],
        },
        screenshotSlot: {
          suggestedPath: "/manual/faculty/batches-overview.png",
          caption:
            "Batches & Roster workspace showing batch list, claimed student counts, and parent-linked status.",
        },
        overview:
          "Your Batches & Roster workspace is the source of truth for students and guardians in your branch. From here, you create cohorts, keep student and parent contact details synced, share Parent Portal invite links, and approve student password reset requests.",
        steps: [
          {
            title: "1. Sign In & Manage Batches",
            description:
              "Sign in on the Staff tab at /auth/login. Open 'Batches & Roster' to create a new batch (name and academic year) or click Edit on any batch to update its name or academic year.",
            uiPills: [
              { label: "New Batch", variant: "primary" },
              { label: "Edit Batch", variant: "utility" },
            ],
          },
          {
            title: "2. Edit Student & Parent Details in One Drawer",
            description:
              "Click any student row to open the unified Student & Parent drawer. Here you can update the student's Full Name, Email, Student Phone, and Guardian Mobile Number in one place—changes cascade cleanly across existing exams and submissions.",
            screenshot: {
              suggestedPath: "/manual/faculty/student-drawer.png",
              caption:
                "Unified Student & Parent drawer for editing student details and linking guardian mobile numbers.",
            },
          },
          {
            title: "3. Bulk Import Students & Parent Phones via Excel",
            description:
              "Tap 'Import Excel' to upload a spreadsheet of new students (including optional Parent Phone columns) or use 'Bulk Parent Phones' to match and update guardian mobile numbers by Roll Number. You can also download a printable Parent Invites PDF or copy a ready-to-send WhatsApp parent message.",
            uiPills: [
              { label: "Import Excel", variant: "utility" },
              { label: "Download Parent Invites", variant: "utility" },
            ],
            screenshot: {
              suggestedPath: "/manual/faculty/excel-import-modal.png",
              caption:
                "Excel import modal for onboarding students and parent mobile numbers in bulk.",
            },
          },
          {
            title: "4. Approve Live Student Password Resets",
            description:
              "Ask the student (physically present in class) to tap 'Forgot Password' -> enter their Roll Number -> tap 'Request Manager Approval' and stay on that waiting screen. Open 'Password Resets' at the top of Batches & Roster and tap 'Approve' — their phone unlocks immediately to set a new password.",
            uiPills: [
              { label: "Password Resets", variant: "utility" },
              { label: "Approve", variant: "primary" },
            ],
            screenshot: {
              suggestedPath: "/manual/faculty/approve-student-reset-modal.png",
              caption: "Pending student password reset approval drawer inside Batches & Roster.",
            },
            note: "Only approve requests when the student is physically verified in class, and remind them not to navigate away from the waiting screen while you approve.",
            noteType: "important",
          },
        ],
      },
      {
        id: "b-02",
        slug: "exam-setup-and-materials",
        role: "faculty",
        guideCode: "B-03",
        title: "Creating Exams, Multi-File Uploads & Archiving",
        summary:
          "Set up an exam with canonical dates and batch scoping, drag-and-drop multiple Question Paper or Answer Key pages, filter the ledger, and archive old exams.",
        readTimeMinutes: 4,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Branch Managers creating tests and managing exam materials.",
          where: "Academic Operations -> Exams & Rubrics (/exams and /exams/new).",
          rules: "You can upload a PDF or multiple page images and reorder pages before saving.",
        },
        video: {
          youtubeId: BM_YT_ID,
          startSec: 241,
          label: "Creating an Exam, Batch Scope & Uploading the Question Paper",
        },
        screenshotSlot: {
          suggestedPath: "/manual/faculty/exam-create.png",
          caption:
            "New Exam Setup screen with Subject, Exam Date, Batch Scoping, and Question Paper / Answer Key upload zones.",
        },
        overview:
          "Creating an exam sets up the Question Paper, Official Answer Key, target batches, and canonical Exam Date so every report, student portal card, and analytics chart stays accurately sorted.",
        steps: [
          {
            title: "1. Enter Metadata, Exam Date & Batch Scope",
            description:
              "Click 'New Exam' from Exams & Rubrics. Enter the Exam Title, pick the Subject, set the canonical Exam Date, and select whether the exam applies to 'All Batches' in your branch or specific selected batches.",
            uiPills: [
              { label: "New Exam", variant: "primary" },
              { label: "Exam Date", variant: "field" },
              { label: "All Batches", variant: "utility" },
            ],
          },
          {
            title: "2. Drag-and-Drop & Reorder Question Paper / Answer Key Pages",
            description:
              "In the Question Paper and Official Answer Key upload areas, drop a single PDF or multiple photo/image files. Use the reorder controls to put multi-page images in exact sequence before clicking 'Create Exam & Generate Rubric'.",
            screenshot: {
              suggestedPath: "/manual/faculty/exam-multifile-upload.png",
              caption:
                "Multi-file upload modal allowing drag-and-drop and page reordering for Question Papers and Answer Keys.",
            },
            note: "You can also replace or re-upload the Question Paper or Answer Key later from the Exam detail page before publishing.",
            noteType: "tip",
          },
          {
            title: "3. Filter the Examination Ledger & Archive Old Exams",
            description:
              "On the main Exams & Rubrics page, filter exams by Batch to focus on a single cohort. Use 'Archive' to tidy completed tests from active lists without deleting records—archived exams can be restored anytime.",
          },
        ],
      },
      {
        id: "b-03",
        slug: "ai-rubrics-and-best-of-n",
        role: "faculty",
        guideCode: "B-04",
        title: "AI Rubrics & Best-of-N Optional Question Rules",
        summary:
          "Review the AI-drafted marking scheme, configure Best-of-N optional sections, fine-tune criteria and accepted alternatives, and lock the rubric before grading.",
        readTimeMinutes: 4,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Branch Managers verifying question weights and marking schemes.",
          where: "Exams & Rubrics -> [Exam] -> Rubric Studio (/exams/[id]/rubric).",
          rules: "The rubric must be 'Approved & Locked' before evaluation can start.",
        },
        screenshotSlot: {
          suggestedPath: "/manual/faculty/rubric-best-of-n.png",
          caption:
            "Rubric Studio showing section attempt rules (Best-of-N), question criteria, and Approve & Lock Rubric button.",
        },
        overview:
          "PaperGrade AI automatically drafts a structured rubric from your Question Paper and Official Answer Key. Reviewing and locking this rubric ensures consistent, transparent step-marking across every student script.",
        steps: [
          {
            title: "1. Review Draft Questions & Step-Marking Criteria",
            description:
              "Open Rubric Studio from the exam page. Verify each question's maximum marks, step-by-step criteria breakdown, accepted alternative methods, and numerical tolerances.",
          },
          {
            title: "2. Configure Best-of-N Optional Sections",
            description:
              "If your paper includes optional sections (for example, 'Attempt any 4 out of 6 questions'), verify the section's attempt limit in the Sections panel. PaperGrade automatically credits the student's highest-scoring attempts up to that limit.",
            uiPills: [{ label: "Attempt Limit (Best-of-N)", variant: "utility" }],
          },
          {
            title: "3. Approve & Lock Rubric",
            description:
              "Once verified, click 'Approve & Lock Rubric'. If you discover a correction is needed before grading finishes, click 'Unlock Rubric to Edit', adjust the criteria, and re-lock.",
            uiPills: [
              { label: "Approve & Lock Rubric", variant: "primary" },
              { label: "Unlock Rubric to Edit", variant: "utility" },
            ],
            note: "Locking the rubric prevents accidental changes while papers are being evaluated.",
            noteType: "important",
          },
        ],
      },
      {
        id: "b-04",
        slug: "submission-windows-and-extensions",
        role: "faculty",
        guideCode: "B-05",
        title: "Live Submission Windows, Unsubmitted Only & Integrity Alerts",
        summary:
          "Open live camera upload windows for students, extend time by +15 minutes, handle grace periods, and spot duplicate-submission integrity alerts.",
        readTimeMinutes: 4,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Branch Managers running live classroom or online submission windows.",
          where: "Exams & Rubrics -> [Exam] -> Submission Window Control Bar (/exams/[id]).",
          rules: "Remember our two-phase schedule: live exam windows run during daytime hours, and batch evaluation runs after hours (>= 8:00 PM IST).",
        },
        video: {
          youtubeId: BM_YT_ID,
          startSec: 307,
          label: "Opening Live Windows, Student Upload Flow & Unsubmitted Only Reopen",
        },
        screenshotSlot: {
          suggestedPath: "/manual/faculty/live-window-controls.png",
          caption:
            "Live Submission Window Control Bar showing active countdown, +15 Min extension, and Close Window button.",
        },
        overview:
          "During a live submission window, server resources stay dedicated to fast student camera uploads. You control exactly when students can scan and submit, and PaperGrade passively flags any suspicious duplicate pages for your review.",
        steps: [
          {
            title: "1. Open a Live Submission Window",
            description:
              "On the Exam detail page, click 'Open Window', choose the duration (for example 30 or 60 minutes) and target scope, and start the session. Students immediately see the active upload card on their portal and receive push alerts if enabled.",
            uiPills: [{ label: "Open Window", variant: "primary" }],
          },
          {
            title: "2. Extend by +15 Minutes, Close & Reopen for Unsubmitted Only",
            description:
              "Click '+15 Min' if students need extra scanning time, or click 'Close Window' to end submissions. If a few students missed the deadline (e.g., network drop), reopen the window using 'Unsubmitted Only' — only students who have not yet uploaded will see the submission card, preventing already-submitted students from replacing their papers.",
            uiPills: [
              { label: "+15 Min", variant: "utility" },
              { label: "Close Window", variant: "danger" },
              { label: "Unsubmitted Only", variant: "primary" },
            ],
            note: "Always choose 'Unsubmitted Only' when reopening a closed window so already-submitted students cannot re-upload or alter their sheets.",
            noteType: "important",
          },
          {
            title: "3. Review Passive Integrity Flags on Submissions",
            description:
              "If two student submissions contain identical or shared answer sheet pages, PaperGrade marks those rows with an amber integrity badge in the exam ledger. Click 'Inspect Sheet' on flagged submissions to compare them visually before publishing results.",
            uiPills: [{ label: "Integrity Flag", variant: "status-amber" }],
            screenshot: {
              suggestedPath: "/manual/faculty/anti-cheat-flag.png",
              caption:
                "Submission ledger row highlighting an integrity alert badge for duplicate or shared pages.",
            },
            note: "Integrity alerts never auto-zero a student's paper—faculty always make the final decision after inspecting the sheets.",
            noteType: "important",
          },
        ],
      },
      {
        id: "b-05",
        slug: "batch-evaluation-and-overrides",
        role: "faculty",
        guideCode: "B-06",
        title: "Graded Papers, Manual Overrides & Adding Missed Boxes",
        summary:
          "Choose Realtime or Overnight Batch Evaluation, filter papers needing review, adjust question bounding boxes, request an AI Second Opinion, and override marks.",
        readTimeMinutes: 5,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Branch Managers evaluating submissions and verifying flagged answers.",
          where: "Exams & Rubrics -> [Exam] (/exams/[id]) and Paper Inspection (/grading/[id]).",
          rules: "Batch evaluation runs during the evening/overnight evaluation window (>= 8:00 PM IST) with next-day result delivery.",
        },
        video: {
          youtubeId: BM_YT_ID,
          startSec: 402,
          label: "Inspecting Graded Papers, Score Overrides & Adding Missed Answer Boxes",
        },
        screenshotSlot: {
          suggestedPath: "/manual/faculty/grading-canvas.png",
          caption:
            "Paper Inspection workspace showing the scanned sheet, question bounding boxes, and marks panel.",
        },
        overview:
          "Once the submission window closes and the rubric is locked, start evaluation to grade every answer sheet against your rubric. Afterwards, inspect any flagged papers, adjust answer regions, or override marks directly.",
        steps: [
          {
            title: "1. Choose Evaluation Mode & Start Evaluation",
            description:
              "Select between 'Realtime' (for smaller urgent checks after window close) or 'Overnight Batch Evaluation' (recommended for full classes, delivering verified results next day). Ensure the Official Answer Key and Locked Rubric are ready, then click 'Start Evaluation'.",
            uiPills: [
              { label: "Realtime", variant: "utility" },
              { label: "Batch Evaluation", variant: "utility" },
              { label: "Start Evaluation", variant: "primary" },
            ],
          },
          {
            title: "2. Filter 'Needs Review' Papers in Marks & Inspection",
            description:
              "Open 'Marks & Inspection' (/marks) or the exam's Submissions Grid to spot papers marked 'Needs Review' or 'Failed' (for example, blurry handwriting or skipped region detection) and open them with 'Inspect Sheet'.",
            uiPills: [
              { label: "Needs Review", variant: "status-amber" },
              { label: "Inspect Sheet", variant: "primary" },
            ],
          },
          {
            title: "3. Add a Missed Answer Box or Resize Bounding Boxes",
            description:
              "If a written answer was not auto-detected, scroll to 'Unattempted / Missing', tap 'Add Box' on that question, drag the frame over the student's handwritten answer, and tap 'Save Box'. You can also resize existing boxes on the canvas. The paper updates immediately with a 'Teacher Overridden' badge and recalculated total.",
            uiPills: [
              { label: "Add Box", variant: "primary" },
              { label: "Save Box", variant: "primary" },
              { label: "Teacher Overridden", variant: "status-amber" },
            ],
            screenshot: {
              suggestedPath: "/manual/faculty/add-missed-box.png",
              caption:
                "Inspected sheet displaying the Teacher Overridden badge and updated total after adding a missed answer box.",
            },
          },
          {
            title: "4. Use AI Second Opinion or Manual Mark Override",
            description:
              "Click any question to open the Grading Modal. Enter optional teacher guidance (e.g., 'Check alternative derivation on page 2') and click 'Run AI Second Opinion' for a fresh AI check—or manually edit awarded marks, criteria checkboxes, and remarks, then save.",
            uiPills: [
              { label: "Run AI Second Opinion", variant: "utility" },
              { label: "Save Marks", variant: "primary" },
            ],
            screenshot: {
              suggestedPath: "/manual/faculty/second-opinion.png",
              caption:
                "Grading Modal showing criterion checklist, teacher guidance prompt, and AI Second Opinion comparison.",
            },
          },
        ],
      },
      {
        id: "b-06",
        slug: "publishing-and-marks-matrix",
        role: "faculty",
        guideCode: "B-07",
        title: "Ranked Standings, Rubric Matrix, Exports (CSV & JPEG) & Publishing",
        summary:
          "Switch between Roster and Ranked Standings views, export CSV spreadsheets or shareable JPEG standings cards, and publish results to students and parents.",
        readTimeMinutes: 3,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Branch Managers finalizing grades and releasing results.",
          where: "Exams & Rubrics -> [Exam] (/exams/[id]) -> Ranked Standings & Action Header.",
          rules: "Publishing results locks the submission window permanently, sends notifications, and starts the 360-day paper retention period.",
        },
        video: {
          youtubeId: BM_YT_ID,
          startSec: 465,
          label: "Ranked Standings, Printable JPEG Export & Marks Rubric Matrix CSV",
        },
        screenshotSlot: {
          suggestedPath: "/manual/faculty/ranked-standings-export.png",
          caption:
            "Ranked Standings tab with rank brackets, CSV export, and shareable JPEG standings export buttons.",
        },
        overview:
          "After verifying flagged papers, review the Ranked Standings table, export clean reports for staff or WhatsApp groups, and publish results so students and parents can inspect their checked scripts.",
        steps: [
          {
            title: "1. Review Roster vs. Ranked Standings",
            description:
              "Toggle between 'Roster' and 'Ranked' tabs on the Exam page. Filter by score bracket (Top 10, Distinction, Pass) or search by student name or Roll Number.",
            uiPills: [
              { label: "Roster", variant: "utility" },
              { label: "Ranked", variant: "utility" },
            ],
          },
          {
            title: "2. Open Marks & Inspection Rubric Matrix & Export CSV / JPEG",
            description:
              "Tap 'Export JPEG' on Ranked Standings to download a clean, high-resolution standings sheet ready to share. For a full question-by-question class ledger (Q1–Q17), open 'Marks & Inspection' from the menu, select your exam, review the Rubric Matrix, and tap 'Export Marks (CSV)' anytime.",
            uiPills: [
              { label: "Export JPEG", variant: "utility" },
              { label: "Rubric Matrix", variant: "utility" },
              { label: "Export Marks (CSV)", variant: "primary" },
            ],
            screenshot: {
              suggestedPath: "/manual/faculty/marks-matrix.png",
              caption: "Marks & Inspection Rubric Matrix comparing question-by-question scores with one-tap CSV export.",
            },
          },
          {
            title: "3. Publish Results",
            description:
              "When ready, click 'Publish Results' in the exam header. Students and linked parents receive instant notifications, Class Standings unlock, the 7-day revaluation window opens, and the 360-day cloud retention clock starts.",
            uiPills: [{ label: "Publish Results", variant: "primary" }],
          },
        ],
      },
      {
        id: "b-07",
        slug: "resolving-revaluations",
        role: "faculty",
        guideCode: "B-08",
        title: "Resolving Student Revaluation Appeals",
        summary:
          "Review incoming 7-day revaluation requests side by side with the student's highlighted script and publish mark revisions or uphold original scores.",
        readTimeMinutes: 3,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Branch Managers handling post-publication student appeals.",
          where: "Academic Operations -> Revaluation Desk (/revaluation).",
          rules: "Students can submit appeals within 7 days of result publication; parents can view appeal status read-only.",
        },
        video: {
          youtubeId: BM_YT_ID,
          startSec: 495,
          label: "Real-Time Revaluation Alerts, Evidence Review & Publishing Decisions",
        },
        screenshotSlot: {
          suggestedPath: "/manual/faculty/revaluation-resolution.png",
          caption:
            "Revaluation Desk showing pending student appeals alongside the checked paper viewer and mark update controls.",
        },
        overview:
          "The Revaluation Desk groups pending student appeals at the top of the queue and automatically jumps to the exact challenged question and PDF page so reviews take seconds.",
        steps: [
          {
            title: "1. Select a Pending Student Appeal",
            description:
              "Open 'Revaluation Desk' from the left sidebar. Pending requests appear first in the queue. Select any student paper to see their challenged question numbers and written explanation.",
          },
          {
            title: "2. Inspect the Highlighted Answer, Decide & Publish",
            description:
              "The sheet viewer jumps directly to the appealed question's handwriting crop, extracted text, and rubric breakdown. Choose 'Revise Marks' to update the score, or 'Uphold Original Score' if the grading is accurate. Add a short audit note and tap 'Finalize and Publish'.",
            uiPills: [
              { label: "Revise Marks", variant: "utility" },
              { label: "Uphold Original Score", variant: "utility" },
              { label: "Finalize and Publish", variant: "primary" },
            ],
            note: "Finalizing an appeal updates the student's total score, batch standings, and analytics immediately, and notifies both the student and linked parent automatically.",
            noteType: "important",
          },
        ],
      },
      {
        id: "b-08",
        slug: "branch-analytics-and-mark-ai",
        role: "faculty",
        guideCode: "B-09",
        title: "Branch Analytics, Topic Intelligence, Mark AI & Support",
        summary:
          "Use Branch Analytics, Cohort Topic Radar, Student Drill-Down Drawers, and Mark AI (with exact staff rate limits and terms) to guide teaching interventions.",
        readTimeMinutes: 5,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Branch Managers analyzing cohort performance and using Mark AI.",
          where: "Academic Analytics (/academic-analytics) and Cohort Topic Intelligence (/academic-analytics/topics).",
          rules: "Mark AI staff limits: 40 turns/chat, 100 turns/24h, 14-day history, max 10 sessions, 1,500 chars/message.",
        },
        video: {
          youtubeId: BM_YT_ID,
          startSec: 540,
          label: "Academic Analytics, Topic Intelligence (Needs Attention & Mastery) & Support",
        },
        screenshotSlot: {
          suggestedPath: "/manual/faculty/academic-analytics-overview.png",
          caption:
            "Branch Academic Analytics dashboard with Branch Briefing, KPIs, Score-Band Distribution, and At-Risk Student Radar.",
        },
        overview:
          "Branch Analytics brings together exam trends, at-risk student alerts, question-level difficulty analysis, and chapter-level mastery—paired with Mark AI to draft PTM briefs or inspect individual Roll Numbers in seconds.",
        steps: [
          {
            title: "1. Review Branch Briefing, Score Bands & At-Risk Radar",
            description:
              "Open 'Academic Analytics' to view the expandable Branch Briefing card, Published Exams count, Latest Mean %, Latest Pass %, Parent Adoption %, Score-Band Distribution bar chart, At-Risk Student Radar, and Exam Item Analysis (Difficulty & Skip Rate).",
          },
          {
            title: "2. Inspect Cohort Topic Attention Radar & Solid Mastery",
            description:
              "Open 'Cohort Topic Intelligence' (/academic-analytics/topics). Filter by Batch, Subject, Published Exam, or Mistake Mode (Concept Gaps, Silly Slips, Skipped) to see which chapters need re-teaching ('Re-teach Concept') or timed numerical practice ('Timed Numerical Drill'), or switch to 'Solid Mastery' to view strong chapters.",
            uiPills: [
              { label: "Re-teach Concept", variant: "danger" },
              { label: "Timed Numerical Drill", variant: "status-orange" },
              { label: "Solid Mastery", variant: "status-green" },
            ],
            screenshot: {
              suggestedPath: "/manual/faculty/cohort-topic-radar.png",
              caption:
                "Cohort Topic Radar with batch/exam/mistake filters and action recommendations.",
            },
          },
          {
            title: "3. Open the Student Drill-Down Drawer",
            description:
              "Tap any topic card to open the Student Drill-Down Drawer showing affected students, expandable mistake remarks, 'Copy Brief' (ready for faculty notes or PTM prep), CSV export, and direct 'Inspect Paper' links to open any student's checked script.",
            uiPills: [
              { label: "Copy Brief", variant: "utility" },
              { label: "Export CSV", variant: "utility" },
              { label: "Inspect Paper", variant: "primary" },
            ],
            screenshot: {
              suggestedPath: "/manual/faculty/student-drilldown-drawer.png",
              caption:
                "Student Drill-Down Drawer showing per-student mistake remarks, Copy Brief, CSV export, and Inspect Paper links.",
            },
          },
          {
            title: "4. Verify Mastered Chapters in Solid Mastery",
            description:
              "Switch to the 'Solid Mastery' tab inside Cohort Topic Intelligence to confirm chapters where your class already shows strong grasp (75%+ mastery), so faculty revision hours stay focused on the highest-impact gaps.",
            uiPills: [{ label: "Solid Mastery", variant: "status-green" }],
            screenshot: {
              suggestedPath: "/manual/faculty/solid-mastery-cohort.png",
              caption: "Cohort Solid Mastery tab highlighting strongly mastered chapters across the batch.",
            },
          },
          {
            title: "5. Report a Technical Issue Directly from the Menu",
            description:
              "If you ever encounter a portal glitch or upload issue, open the left menu and tap 'Report Technical Issue'. Choose a category, describe what happened, attach up to 3 screenshots, and submit directly to the PaperGrade support team.",
            uiPills: [
              { label: "Report Technical Issue", variant: "utility" },
              { label: "Submit Technical Report", variant: "primary" },
            ],
            screenshot: {
              suggestedPath: "/manual/faculty/report-issue-form.png",
              caption: "In-app Technical Support & Issue Report form with category selector and screenshot attachments.",
            },
          },
          {
            title: "6. Use Mark AI for Branch Operations (Guide & Terms)",
            description:
              "Tap the floating Mark AI button to look up any student by name or Roll Number, generate PTM briefs, view at-risk tables, or jump directly to a paper in Grading/Inspection via clickable source chips. Staff limits and terms apply across all Branch Manager sessions.",
            screenshot: {
              suggestedPath: "/manual/faculty/staff-mark-ai-response.png",
              caption:
                "Mark AI answering a Branch Manager query with a structured student table and clickable inspection links.",
            },
            walkthroughTable: [
              { element: "Messages per Chat", meaning: "Up to 40 messages (turns) per conversation." },
              { element: "24-Hour Limit", meaning: "Up to 100 messages across any rolling 24-hour period." },
              { element: "Message Length", meaning: "Up to 1,500 characters per message." },
              { element: "Chat History", meaning: "Saved for 14 days, up to 10 most recent chat sessions." },
              { element: "Scope & Verification", meaning: "Scoped to your assigned branch. Always verify marks directly on checked sheets before publishing or modifying grades." },
            ],
          },
        ],
      },
    ],
  },

  // =========================================================================
  // TRACK 4: INSTITUTE DIRECTOR GUIDE (D-01 to D-04)
  // =========================================================================
  {
    id: "director",
    label: "Institute Director Guide",
    badge: "Institute Director Guide",
    description:
      "Oversee multiple branches with the Branch Switcher, monitor Cross-Branch Analytics & Topic Matrices, enforce 360-day retention, and use Mark AI Executive Assistant.",
    iconName: "Building2",
    articles: [
      {
        id: "d-01",
        slug: "multi-branch-oversight",
        role: "director",
        guideCode: "D-01",
        title: "Multi-Branch Oversight, Branch Switcher & Alerts",
        summary:
          "Switch seamlessly between branches using the top operational selector, oversee batches and exams across campuses, and receive Director push notifications.",
        readTimeMinutes: 3,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Institute Directors overseeing multiple branches and campuses.",
          where: "Top Header Branch Switcher and Academic Operations sidebar.",
          rules: "Directors can switch across all branches in their institute without signing out.",
        },
        screenshotSlot: {
          suggestedPath: "/manual/director/institute-overview.png",
          caption:
            "Institute Director view showing multi-branch academic operations and executive status.",
        },
        overview:
          "As an Institute Director, you have full visibility across every branch in your institute. Switch active branches from the top header anytime to inspect rosters, exams, evaluations, or revaluation queues—and receive instant alerts whenever major branch milestones happen.",
        steps: [
          {
            title: "1. Switch Branches Using the Top Operational Selector",
            description:
              "Use the Branch Switcher dropdown in the top header bar to jump between any campus or branch in your institute. Every operational screen—Batches & Roster, Exams & Rubrics, Marks & Inspection, and Revaluation Desk—updates immediately to reflect the selected branch.",
            uiPills: [{ label: "Branch Switcher", variant: "utility" }],
            screenshot: {
              suggestedPath: "/manual/director/branch-switcher.png",
              caption:
                "Top header Branch Switcher popover listing all branches under your institute.",
            },
          },
          {
            title: "2. Monitor Director Push & In-App Alerts",
            description:
              "Enable notifications in Settings or when prompted in the notification drawer to receive institute-wide WebPush alerts whenever any branch finishes batch evaluation, publishes exam results, or receives student revaluation appeals.",
          },
        ],
      },
      {
        id: "d-02",
        slug: "executive-analytics-and-topic-matrix",
        role: "director",
        guideCode: "D-02",
        title: "Executive Analytics & Cross-Branch Topic Matrix",
        summary:
          "Compare score tiers across campuses, read the Executive AI Briefing, and use the Cross-Branch Topic Matrix to spot institute-wide vs. branch-localized syllabus gaps.",
        readTimeMinutes: 4,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Institute Directors reviewing academic health across all branches.",
          where: "Academic Analytics (/academic-analytics?tab=executive) and Topics (/academic-analytics/topics?tab=executive).",
          rules: "Use the 'Branch View' vs 'All Branches' toggle to switch between single-campus and institute-wide rollups.",
        },
        screenshotSlot: {
          suggestedPath: "/manual/director/executive-analytics.png",
          caption:
            "Executive Analytics ('All Branches' tab) displaying Cross-Branch Score Comparison, Executive Briefing, and turnaround metrics.",
        },
        overview:
          "The 'All Branches' executive view aggregates performance across every campus so academic heads can see whether a difficult chapter is an institute-wide syllabus challenge or localized to a single branch.",
        steps: [
          {
            title: "1. Switch to the 'All Branches' Executive View",
            description:
              "Open 'Academic Analytics' and toggle 'All Branches' in the top-right switcher. Inspect the Executive Briefing card, total exams and submissions, cross-branch mean scores, and branch turnaround metrics.",
            uiPills: [
              { label: "Branch View", variant: "utility" },
              { label: "All Branches", variant: "primary" },
            ],
          },
          {
            title: "2. Analyze the Cross-Branch Topic Attention & Mastery Matrix",
            description:
              "Open 'Cross-Branch Topic Intelligence' (/academic-analytics/topics?tab=executive). Filter by Subject or toggle between 'Needs Attention' and 'Solid Mastery'. Tap any chapter cell to open the student drill-down drawer for that campus.",
            screenshot: {
              suggestedPath: "/manual/director/cross-branch-topic-matrix.png",
              caption:
                "Cross-Branch Topic Matrix comparing chapter mastery across every branch side by side.",
            },
            walkthroughTable: [
              {
                element: "Institute-Wide Scope",
                meaning: "Indicates multiple branches struggled on the same chapter—ideal for central curriculum review.",
              },
              {
                element: "Branch-Localized Scope",
                meaning: "Indicates a gap concentrated in one specific branch—ideal for targeted faculty support.",
              },
              {
                element: "Solid Mastery Tab",
                meaning: "Highlights chapters where branches average 75%+ mastery with fewer than 25% struggling.",
              },
            ],
          },
        ],
      },
      {
        id: "d-03",
        slug: "paper-retention-and-records",
        role: "director",
        guideCode: "D-03",
        title: "360-Day Retention Policy, Permanent Ledger & Optional Google Drive",
        summary:
          "Understand PaperGrade AI's 360-day cloud retention window for evaluated PDFs, permanent academic marks records, and optional student/parent Google Drive archiving.",
        readTimeMinutes: 3,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Institute Directors communicating data retention and archival policies to staff, students, and parents.",
          where: "Settings (/settings), Privacy Policy (/privacy), and Terms (/terms).",
          rules: "Evaluated paper PDFs stay online for 360 days after publication; marks and topic records never expire.",
        },
        screenshotSlot: {
          suggestedPath: "/manual/student/settings-drive-optional.png",
          caption:
            "360-day retention policy and optional Google Drive backup controls in Settings.",
        },
        overview:
          "PaperGrade AI stores evaluated answer sheet PDFs securely in the cloud for a full 360-day academic cycle after result publication, while keeping every student's marks ledger, rubric breakdown, and topic analytics permanently.",
        steps: [
          {
            title: "1. 360-Day Evaluated Paper Retention",
            description:
              "From the day an exam's results are published, the Question Paper, Official Answer Key, and checked student answer sheet PDFs remain viewable and downloadable across Student, Parent, and Staff portals for 360 days. After 360 days, raw paper PDFs are automatically purged.",
            note: "Numeric marks, question-level breakdowns, standings, and topic mastery history are never deleted—they stay in your institute's permanent academic ledger.",
            noteType: "important",
          },
          {
            title: "2. Optional Google Drive Archival Beyond 360 Days",
            description:
              "Connecting Google Drive is completely optional for students and parents. Those who want to keep personal PDF copies permanently beyond the 360-day window can link their Google account in Settings so evaluated sheets sync automatically into 'My Drive/PaperGrade AI'.",
          },
        ],
      },
      {
        id: "d-04",
        slug: "mark-ai-executive-assistant",
        role: "director",
        guideCode: "D-04",
        title: "Mark AI Executive Assistant: Guide & Terms of Use",
        summary:
          "Query cross-branch performance, compare campuses, and review Director-level usage limits, confidentiality safeguards, and verification rules.",
        readTimeMinutes: 4,
        lastUpdated: "December 2026",
        prerequisites: {
          who: "Institute Directors using Mark AI for cross-branch executive intelligence.",
          where: "Floating Mark AI button across Director screens.",
          rules: "40 turns/chat, 100 turns/24h, 14-day history, max 10 sessions, 1,500 chars/message.",
        },
        screenshotSlot: {
          suggestedPath: "/manual/director/director-mark-ai-response.png",
          caption:
            "Mark AI Executive Assistant comparing branch performance with structured tables and action links.",
        },
        overview:
          "Mark AI gives Institute Directors instant cross-branch visibility—answering natural questions comparing branches, identifying institute-wide syllabus bottlenecks, and surfacing printable executive summaries without digging through spreadsheets.",
        steps: [
          {
            title: "1. Ask Cross-Branch & Executive Questions",
            description:
              "Open Mark AI and ask questions such as 'Compare Physics averages across all branches', 'Which branch has the highest pending revaluations?', or 'Show top institute-wide weak chapters'. Mark generates comparison charts, CSV-exportable tables, and direct links to branch analytics or exam pages.",
            uiPills: [
              { label: "Ask Mark…", variant: "field" },
              { label: "Past Chats", variant: "utility" },
            ],
          },
          {
            title: "2. Director Usage Limits & Data Confidentiality",
            description:
              "Director Mark AI sessions are strictly scoped to your own institute's branches and students—never across external institutes. Staff fair-use limits apply, and chat history is retained for 14 days.",
            walkthroughTable: [
              { element: "Messages per Chat", meaning: "Up to 40 messages (turns) per conversation." },
              { element: "24-Hour Limit", meaning: "Up to 100 messages across any rolling 24-hour period." },
              { element: "Message Length", meaning: "Up to 1,500 characters per message." },
              { element: "Chat History", meaning: "Saved for 14 days, up to 10 most recent chat sessions." },
            ],
          },
          {
            title: "3. Reporting & Official Verification Responsibility",
            description:
              "Use the Flag ('Report this answer') button below any reply if a figure or citation seems off. Mark AI is an analytical assistant and can occasionally make mistakes—always verify official figures against the Academic Analytics dashboard or checked exam ledgers before making administrative decisions.",
            note: "Mark AI never modifies student grades, exam windows, or institute records on its own.",
            noteType: "important",
          },
        ],
      },
    ],
  },
];

/** Map URL or query role aliases cleanly to canonical RoleId values. */
export function normalizeHelpRoleParam(raw?: string | null): RoleId | null {
  const clean = (raw || "").trim().toLowerCase();
  if (clean === "student") return "student";
  if (clean === "parent") return "parent";
  if (clean === "faculty" || clean === "branch_manager") return "faculty";
  if (clean === "director" || clean === "institute_director") return "director";
  return null;
}

/** Return the ordered list of manual tracks accessible to the viewer's auth role. */
export function getPermittedHelpRoles(userRole?: string | null): RoleId[] {
  const role = (userRole || "").trim().toUpperCase();
  if (!role) return ["student", "parent"];
  if (role === "STUDENT") return ["student", "parent"];
  if (role === "PARENT") return ["student", "parent"];
  if (role === "BRANCH_MANAGER" || role === "TEACHER" || role === "EVALUATOR") {
    return ["student", "parent", "faculty"];
  }
  if (role === "INSTITUTE_DIRECTOR" || role === "ROOT_ADMIN") {
    return ["student", "parent", "faculty", "director"];
  }
  return ["student", "parent"];
}

/** Return true when the viewer is permitted to read the requested manual track. */
export function canAccessHelpRole(
  role: string | null | undefined,
  userRole?: string | null
): boolean {
  const normalized = normalizeHelpRoleParam(role);
  if (!normalized) return false;
  return getPermittedHelpRoles(userRole).includes(normalized);
}

/** Return only the RoleTrack objects visible to the current viewer. */
export function getVisibleHelpTracks(userRole?: string | null): RoleTrack[] {
  const permitted = getPermittedHelpRoles(userRole);
  return HELP_ROLE_TRACKS.filter((t) => permitted.includes(t.id));
}

export function getArticleBySlug(
  role: RoleId,
  slug: string
): DocArticle | undefined {
  const track = HELP_ROLE_TRACKS.find((t) => t.id === role);
  if (!track) return undefined;
  return track.articles.find((a) => a.slug === slug);
}

export function getAllArticles(userRole?: string | null): DocArticle[] {
  return getVisibleHelpTracks(userRole).flatMap((t) => t.articles);
}

export function getAdjacentArticles(
  role: RoleId,
  slug: string
): { prev?: DocArticle; next?: DocArticle } {
  const track = HELP_ROLE_TRACKS.find((t) => t.id === role);
  if (!track) return {};
  const idx = track.articles.findIndex((a) => a.slug === slug);
  if (idx === -1) return {};
  return {
    prev: idx > 0 ? track.articles[idx - 1] : undefined,
    next:
      idx < track.articles.length - 1 ? track.articles[idx + 1] : undefined,
  };
}

export function searchHelpDocs(
  query: string,
  userRole?: string | null
): DocArticle[] {
  if (!query.trim()) return [];
  const clean = query.toLowerCase().trim();
  return getAllArticles(userRole).filter(
    (a) =>
      a.title.toLowerCase().includes(clean) ||
      a.guideCode.toLowerCase().includes(clean) ||
      a.summary.toLowerCase().includes(clean) ||
      a.overview.toLowerCase().includes(clean) ||
      a.prerequisites.who.toLowerCase().includes(clean) ||
      a.prerequisites.where.toLowerCase().includes(clean) ||
      a.prerequisites.rules.toLowerCase().includes(clean) ||
      a.steps.some(
        (s) =>
          s.title.toLowerCase().includes(clean) ||
          s.description.toLowerCase().includes(clean)
      ) ||
      Boolean(
        a.faq?.some(
          (f) =>
            f.question.toLowerCase().includes(clean) ||
            f.answer.toLowerCase().includes(clean)
        )
      )
  );
}
