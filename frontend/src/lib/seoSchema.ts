export const SITE_URL = "https://www.papergradeai.in";
export const SITE_NAME = "PaperGrade AI";
export const SITE_EMAIL = "support@papergradeai.in";

export interface FaqEntry {
  question: string;
  answer: string;
}

export const PUBLIC_FAQ_ENTRIES: FaqEntry[] = [
  {
    question: "What is PaperGrade AI?",
    answer:
      "PaperGrade AI is a handwritten answer sheet evaluation, academic analytics, and parent communication platform built for coaching institutes and schools. Students write subjective tests on paper and submit live camera scans, while AI evaluates answers strictly against teacher-locked rubrics with bounding-box citations for fast faculty verification.",
  },
  {
    question: "How does AI grade handwritten subjective exams accurately?",
    answer:
      "Every evaluation follows an approved rubric locked by faculty before grading starts. Each criterion specifies exact point weights, model answers, accepted alternatives, and step-marking rules, and every awarded or deducted mark is mapped back to a visual bounding box on the student's scanned sheet.",
  },
  {
    question: "Do teachers keep final authority over scores and appeals?",
    answer:
      "Yes. Evaluated papers remain unpublished until faculty reviews flagged items, adjusts bounding boxes or criterion scores if needed, and clicks Publish Results. After publication, students can request question-level revaluation within 7 days directly with cropped handwriting and audit trails.",
  },
  {
    question: "How do students submit answer sheets during live exams?",
    answer:
      "Students sign in to the PaperGrade Student Portal on their phone or mobile browser and use the built-in live camera scanner during the timed submission window (plus grace period). Pre-saved gallery photos and device PDF uploads are disabled for live student submissions to uphold exam integrity, and automated checks flag suspected duplicate sheets for faculty review.",
  },
  {
    question: "How long are graded papers retained, and is Google Drive required?",
    answer:
      "PaperGrade AI retains submitted answer sheets and graded PDFs in encrypted cloud storage for 360 days after result publication, while keeping final marks, rubric scores, and topic analytics permanently in the academic ledger. Connecting a personal Google Drive (My Drive/PaperGrade AI) is completely optional and only needed if you want permanent personal copies beyond 360 days.",
  },
  {
    question: "How does the Parent Portal protect student and peer privacy?",
    answer:
      "Parents receive a strictly read-only Guardian login linked by the Branch Manager to their verified child(ren) with sibling switching. Parents can view published papers, missed tests, revaluation status, and analytics—while anonymized class benchmark comparisons appear only when at least 10 students (n >= 10) have been evaluated in that exam, and individual peer scores are never disclosed.",
  },
  {
    question: "What are Topic Intelligence, Needs Attention, and Solid Mastery insights?",
    answer:
      "PaperGrade maps exam questions to textbook chapters and subtopics so students, parents, and faculty can inspect lost-marks breakdowns, jump straight from an insight to the exact graded PDF page via 'View Paper', and distinguish topics needing revision from areas of solid mastery.",
  },
  {
    question: "What is Mark AI, and what are its usage limits and rules?",
    answer:
      "Mark AI is a role-scoped academic assistant supporting English, Hinglish, and Minglish queries (plus voice input and clickable paper links). Fair-use limits apply per role: Students get 20 messages/chat and 40/24h (45-day history); Parents get 25/chat and 50/24h (45-day history); Branch Managers and Institute Directors get 40/chat and 100/24h (14-day history), with up to 10 saved chats and 1,500 characters per message. Mark locks automatically for students during active exam windows, never discloses peer marks or unpublished answer keys, includes a Report button on every answer, and should always be verified against your official graded sheet.",
  },
  {
    question: "Can PaperGrade AI manage multiple coaching branches and batches?",
    answer:
      "Yes. PaperGrade supports multi-institute and multi-branch isolation with Role-Based Access for Institute Directors, Branch Managers, Parents, and Students, unified Excel student and guardian roster imports, real-time or overnight batch evaluation modes, cross-branch topic matrices, and CSV and JPEG standings exports.",
  },
];

export function buildRootJsonLdGraph() {
  return {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": "Organization",
        "@id": `${SITE_URL}/#organization`,
        name: SITE_NAME,
        alternateName: ["PaperGradeAI", "papergradeai.in"],
        url: SITE_URL,
        email: SITE_EMAIL,
        logo: {
          "@type": "ImageObject",
          url: `${SITE_URL}/icon-512.png`,
          width: 512,
          height: 512,
        },
        description:
          "AI-assisted handwritten subjective answer sheet grading and academic examination workflow platform for coaching institutes.",
      },
      {
        "@type": "WebSite",
        "@id": `${SITE_URL}/#website`,
        url: SITE_URL,
        name: SITE_NAME,
        alternateName: "PaperGradeAI",
        publisher: { "@id": `${SITE_URL}/#organization` },
        inLanguage: "en-IN",
      },
      {
        "@type": "SoftwareApplication",
        "@id": `${SITE_URL}/#software`,
        name: SITE_NAME,
        alternateName: ["PaperGradeAI", "PaperGrade"],
        url: SITE_URL,
        applicationCategory: "EducationalApplication",
        operatingSystem: "Web, iOS PWA, Android PWA",
        publisher: { "@id": `${SITE_URL}/#organization` },
        description:
          "Handwritten subjective answer sheet grading platform with teacher-locked rubrics, visual bounding-box citations, timed exam submission windows, multi-branch batch management, and audited student revaluation.",
        featureList: [
          "Handwritten subjective answer sheet evaluation",
          "Teacher-locked step-marking rubrics with best-of-N section rules",
          "Visual bounding-box score annotations per question on scanned PDFs",
          "Timed student mobile PWA scan-to-PDF submission windows",
          "Teacher-controlled revaluation and mark override audit trails",
          "Multi-branch coaching institute & batch roster management",
        ],
      },
    ],
  };
}

export function buildFaqJsonLd() {
  return {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    "@id": `${SITE_URL}/faq#faq`,
    mainEntity: PUBLIC_FAQ_ENTRIES.map((item) => ({
      "@type": "Question",
      name: item.question,
      acceptedAnswer: {
        "@type": "Answer",
        text: item.answer,
      },
    })),
  };
}
