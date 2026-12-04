#!/usr/bin/env python3
"""
Generate the generalized, branded Notion-design-system PDF onboarding guide:
- Running Header & Footer on every page via Playwright
- PaperGrade AI logo & Notion Warm Paper palette (no underlined links)
- Part 1: Mobile App Installation (Android Chrome Preferred + iPhone Safari)
- Part 2: First-Time Account Activation (Claim ID) & Sign-In
- Part 3: Google Account & Drive Auto-Sync (/settings) + Storage & 1-Click Google Sign-In Note
- Part 4: Unclaimed Student Rosters for 11th CET, 12th CET-1, and 12th CET-2
  with per-student pre-filled ?roll= Claim ID links
"""

import sys
import base64
import html
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.sync_api import sync_playwright
from backend.app.db.session import SessionLocal
from backend.app.db.models import Student

ROOT = Path(__file__).resolve().parent.parent
USER_UPLOADED = Path(
    r"C:\Users\tarun\.gemini\antigravity\brain\86d6a65d-9e2b-49e9-9c59-1b5a7e9ad7d9\.user_uploaded"
)
DRIVE_STEPS = Path(
    r"C:\Users\tarun\.gemini\antigravity\brain\fe085e57-3c95-4bfa-bef2-d1633af7d960\.system_generated\steps"
)
REDACTED = ROOT / "scratch/redacted"

LOGIN_URL = "https://www.papergradeai.in/auth/login"
CLAIM_URL = "https://www.papergradeai.in/auth/claim"
SETTINGS_URL = "https://www.papergradeai.in/settings"


def b64_img(path: Path) -> str:
    data = path.read_bytes()
    ext = path.suffix.lower().lstrip(".")
    mime = "image/jpeg" if ext in ("jpg", "jpeg") else "image/png"
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def is_real_student(st: Student) -> bool:
    name = (st.full_name or "").strip()
    if not name or name.isdigit():
        return False
    if name.upper().startswith("DATE:") or name.upper() in ("RANK", "STUDENT"):
        return False
    return True


def build_roster_table(students: list[Student]) -> str:
    rows = []
    for idx, st in enumerate(students, 1):
        student_claim_url = f"{CLAIM_URL}?roll={html.escape(st.roll_number)}"
        rows.append(
            f"""
            <tr>
              <td class="col-no">{idx}</td>
              <td class="col-name">{html.escape(st.full_name)}</td>
              <td class="col-roll"><code>{html.escape(st.roll_number)}</code></td>
              <td class="col-status"><span class="pill badge-ready">Ready to claim</span></td>
              <td class="col-link"><a href="{student_claim_url}" class="row-link">Claim ID &rarr;</a></td>
            </tr>
            """
        )
    return f"""
    <table class="roster">
      <thead>
        <tr>
          <th class="col-no">No.</th>
          <th class="col-name">Student Name</th>
          <th class="col-roll">Roll Number</th>
          <th class="col-status">Status</th>
          <th class="col-link" style="text-align: right;">Direct Activation</th>
        </tr>
      </thead>
      <tbody>
        {"".join(rows)}
      </tbody>
    </table>
    """


def main():
    with SessionLocal() as s:
        cet11 = [
            st
            for st in s.query(Student)
            .filter_by(batch_id="batch_5899fa035758")
            .order_by(Student.roll_number)
            .all()
            if not st.account_claimed and is_real_student(st)
        ]
        cet12_1 = [
            st
            for st in s.query(Student)
            .filter_by(batch_id="batch_c25_12cet1")
            .order_by(Student.roll_number)
            .all()
            if not st.account_claimed and is_real_student(st)
        ]
        cet12_2 = [
            st
            for st in s.query(Student)
            .filter_by(batch_id="batch_c25_12cet2")
            .order_by(Student.roll_number)
            .all()
            if not st.account_claimed and is_real_student(st)
        ]

    total_unclaimed = len(cet11) + len(cet12_1) + len(cet12_2)
    print(f"Unclaimed counts -> 11th CET: {len(cet11)}, 12th CET-1: {len(cet12_1)}, 12th CET-2: {len(cet12_2)} (Total: {total_unclaimed})")

    logo_uri = b64_img(ROOT / "frontend/public/logo-icon.png")

    # Android (Chrome) screenshots (redacted)
    and_1 = b64_img(USER_UPLOADED / "media_1796128581022_c4cbb2f8.jpg")
    and_2 = b64_img(REDACTED / "and_2.jpg")
    and_3 = b64_img(REDACTED / "and_3.jpg")

    # iPhone (Safari) screenshots split from screen recording
    ios_1 = b64_img(ROOT / "scratch/ios_frames/frame_008.png")
    ios_2 = b64_img(ROOT / "scratch/ios_frames/frame_017.png")
    ios_3 = b64_img(ROOT / "scratch/ios_frames/frame_023.png")

    # Claim & Sign-In UI screenshots
    claim_ui = b64_img(ROOT / "frontend/public/docs/student/account-claim.png")
    signin_ui = b64_img(ROOT / "frontend/public/docs/student/student-sign-in.png")

    # Google Drive BYOS screenshots (redacted)
    drive_1 = b64_img(DRIVE_STEPS / "93/media_0.png")
    drive_2 = b64_img(REDACTED / "drive_2.png")
    drive_3 = b64_img(REDACTED / "drive_3.png")

    table_11 = build_roster_table(cet11)
    table_12_1 = build_roster_table(cet12_1)
    table_12_2 = build_roster_table(cet12_2)

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>PaperGrade AI — Student Onboarding &amp; Google Drive Setup Guide</title>
<style>
  * {{
    box-sizing: border-box;
  }}

  body {{
    margin: 0;
    padding: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, Arial, sans-serif;
    background: #ffffff;
    color: #000000;
    font-size: 10pt;
    line-height: 1.45;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }}

  a, a:visited, a:hover, a:active {{
    color: #0075de;
    text-decoration: none !important;
  }}

  .page-break {{
    page-break-before: always;
    break-before: page;
  }}

  /* Top Hero Banner */
  .brand-header {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 13px 16px;
    background: #f6f5f4;
    border: 1px solid #e6e6e6;
    border-top: 4px solid #0075de;
    border-radius: 10px;
    margin-bottom: 12px;
  }}

  .brand-left {{
    display: flex;
    align-items: center;
    gap: 12px;
  }}

  .brand-logo {{
    width: 36px;
    height: 36px;
    border-radius: 8px;
    object-fit: contain;
  }}

  .brand-title {{
    font-size: 15pt;
    font-weight: 700;
    letter-spacing: -0.02em;
    color: #000000;
    margin: 0;
  }}

  .brand-title span {{
    color: #0075de;
  }}

  .brand-sub {{
    font-size: 9pt;
    color: #615d59;
    margin: 2px 0 0 0;
    font-weight: 500;
  }}

  .batch-badge {{
    background: #ffffff;
    border: 1px solid #e6e6e6;
    border-radius: 999px;
    padding: 5px 12px;
    font-size: 8.2pt;
    font-weight: 600;
    color: #213183;
    white-space: nowrap;
  }}

  /* Quick Links Strip */
  .quick-links {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 9px;
    margin-bottom: 12px;
  }}

  .link-card {{
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 9px 11px;
    background: #ffffff;
    border: 1px solid #e6e6e6;
    border-radius: 8px;
  }}

  .link-card-label {{
    font-size: 7.3pt;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #615d59;
  }}

  .link-card-title {{
    font-size: 9.5pt;
    font-weight: 700;
    color: #000000;
    margin: 2px 0;
  }}

  .link-card-url {{
    font-family: Consolas, "Courier New", monospace;
    font-size: 7.8pt;
    color: #0075de;
    word-break: break-all;
  }}

  .btn-pill {{
    display: inline-block;
    background: #0075de;
    color: #ffffff !important;
    padding: 5px 10px;
    border-radius: 6px;
    font-size: 8.2pt;
    font-weight: 600;
    white-space: nowrap;
  }}

  /* Section Headings */
  .section-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    border-bottom: 1px solid #e6e6e6;
    padding-bottom: 5px;
    margin: 10px 0 9px 0;
  }}

  .section-head h2 {{
    font-size: 11.5pt;
    font-weight: 700;
    color: #000000;
    margin: 0;
    letter-spacing: -0.01em;
  }}

  .section-tag {{
    font-size: 7.8pt;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 999px;
    background: #f6f5f4;
    border: 1px solid #e6e6e6;
    color: #31302e;
  }}

  .section-tag.chrome {{
    background: #eff6ff;
    border-color: #bfdbfe;
    color: #1d4ed8;
  }}

  .section-tag.safari {{
    background: #f0f9ff;
    border-color: #bae6fd;
    color: #0369a1;
  }}

  .section-tag.drive {{
    background: #ecfdf5;
    border-color: #a7f3d0;
    color: #047857;
  }}

  /* 3-Step Screenshot Grid */
  .steps-grid-3 {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 10px;
    margin-bottom: 10px;
  }}

  .step-card {{
    background: #f6f5f4;
    border: 1px solid #e6e6e6;
    border-radius: 8px;
    padding: 8px;
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
  }}

  .step-num {{
    display: inline-block;
    background: #0075de;
    color: #ffffff;
    font-size: 7.4pt;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 999px;
    margin-bottom: 6px;
  }}

  .phone-shot {{
    height: 196px;
    width: auto;
    max-width: 100%;
    border-radius: 10px;
    border: 1px solid #d4d4d4;
    object-fit: contain;
    background: #111;
    margin-bottom: 6px;
  }}

  .phone-shot.light {{
    background: #ffffff;
  }}

  .phone-shot.tall {{
    height: 255px;
  }}

  .step-title {{
    font-size: 9pt;
    font-weight: 700;
    color: #000000;
    margin: 0 0 2px 0;
  }}

  .step-desc {{
    font-size: 8pt;
    color: #4b5563;
    margin: 0;
    line-height: 1.35;
  }}

  /* 2-Column Verification Guide (Page 2) */
  .steps-grid-2 {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 14px;
    margin-bottom: 12px;
  }}

  .verify-card {{
    background: #f6f5f4;
    border: 1px solid #e6e6e6;
    border-radius: 10px;
    padding: 12px;
    display: flex;
    flex-direction: column;
    align-items: center;
  }}

  .verify-shot {{
    height: 290px;
    width: auto;
    border-radius: 10px;
    border: 1px solid #d4d4d4;
    margin-bottom: 10px;
  }}

  .verify-list {{
    text-align: left;
    margin: 6px 0 0 0;
    padding-left: 16px;
    font-size: 8.6pt;
    color: #31302e;
    width: 100%;
  }}

  .verify-list li {{
    margin-bottom: 4px;
  }}

  /* Callout Boxes */
  .callout {{
    background: #f6f5f4;
    border: 1px solid #e6e6e6;
    border-left: 4px solid #0075de;
    border-radius: 8px;
    padding: 9px 13px;
    font-size: 8.6pt;
    color: #31302e;
    margin-bottom: 10px;
  }}

  .callout.green {{
    border-left-color: #047857;
    background: #ecfdf5;
    border-color: #a7f3d0;
  }}

  .callout.indigo {{
    border-left-color: #213183;
    background: #eff6ff;
    border-color: #bfdbfe;
  }}

  .callout strong {{
    color: #000000;
  }}

  .drive-info-grid {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px;
    margin-bottom: 10px;
  }}

  .info-box {{
    background: #f6f5f4;
    border: 1px solid #e6e6e6;
    border-radius: 8px;
    padding: 10px 12px;
    font-size: 8.4pt;
    color: #31302e;
  }}

  .info-box-title {{
    font-size: 9pt;
    font-weight: 700;
    color: #000000;
    margin: 0 0 4px 0;
  }}

  .folder-path {{
    display: inline-block;
    font-family: Consolas, "Courier New", monospace;
    font-size: 8.2pt;
    background: #ffffff;
    border: 1px solid #d4d4d4;
    padding: 2px 7px;
    border-radius: 5px;
    color: #213183;
    font-weight: 600;
    margin: 3px 0;
  }}

  /* Roster Table */
  table.roster {{
    width: 100%;
    border-collapse: collapse;
    border: 1px solid #e6e6e6;
    border-radius: 8px;
    font-size: 8.2pt;
    margin-bottom: 6px;
  }}

  table.roster thead {{
    display: table-header-group;
  }}

  table.roster th {{
    background: #213183;
    color: #ffffff;
    text-align: left;
    padding: 4.5px 10px;
    font-size: 7.6pt;
    font-weight: 600;
    letter-spacing: 0.02em;
  }}

  table.roster td {{
    padding: 2.7px 10px;
    border-bottom: 1px solid #eceae7;
    vertical-align: middle;
    font-size: 8.1pt;
  }}

  table.roster tbody tr:nth-child(even) {{
    background: #faf9f8;
  }}

  table.roster tr {{
    break-inside: avoid;
    page-break-inside: avoid;
  }}

  .col-no {{ width: 40px; color: #615d59; }}
  .col-name {{ font-weight: 500; color: #000000; }}
  .col-roll code {{
    font-family: Consolas, "Courier New", monospace;
    font-size: 8.4pt;
    background: #f6f5f4;
    border: 1px solid #e6e6e6;
    padding: 1px 6px;
    border-radius: 4px;
    color: #000000;
  }}
  .col-status {{ width: 118px; }}
  .col-link {{ width: 92px; text-align: right; }}

  .pill {{
    display: inline-block;
    padding: 1.5px 8px;
    border-radius: 999px;
    font-size: 7.4pt;
    font-weight: 600;
  }}
  .badge-ready {{
    background: #ecfdf5;
    border: 1px solid #a7f3d0;
    color: #047857;
  }}

  .row-link {{
    font-size: 8pt;
    font-weight: 600;
    color: #0075de;
  }}
</style>
</head>
<body>

  <!-- PAGE 1: BRANDING, QUICK LINKS, MOBILE APP INSTALLATION -->
  <div class="brand-header">
    <div class="brand-left">
      <img src="{logo_uri}" class="brand-logo" alt="PaperGrade AI Logo" />
      <div>
        <h1 class="brand-title">PaperGrade <span>AI</span> &mdash; Student Onboarding Guide</h1>
        <p class="brand-sub">CATCH 25 &bull; Borivali Branch &bull; 11th CET, 12th CET-1 &amp; 12th CET-2 &bull; Academic Year 2026</p>
      </div>
    </div>
    <div class="batch-badge">{total_unclaimed} Unclaimed Accounts</div>
  </div>

  <div class="quick-links">
    <div class="link-card">
      <div>
        <div class="link-card-label">Step 1 &bull; Install App &amp; Sign In</div>
        <div class="link-card-title">Student Portal</div>
      </div>
      <a href="{LOGIN_URL}" class="link-card-url">papergradeai.in/auth/login &rarr;</a>
    </div>
    <div class="link-card">
      <div>
        <div class="link-card-label">Step 2 &bull; First-Time Activation</div>
        <div class="link-card-title">Claim Student ID</div>
      </div>
      <a href="{CLAIM_URL}" class="link-card-url">papergradeai.in/auth/claim &rarr;</a>
    </div>
    <div class="link-card">
      <div>
        <div class="link-card-label">Step 3 &bull; Google Drive Backup</div>
        <div class="link-card-title">Portal Settings</div>
      </div>
      <a href="{SETTINGS_URL}" class="link-card-url">papergradeai.in/settings &rarr;</a>
    </div>
  </div>

  <!-- ANDROID CHROME -->
  <div class="section-head">
    <h2>Part 1A: Install the Mobile App on Android</h2>
    <span class="section-tag chrome">Google Chrome Recommended</span>
  </div>

  <div class="steps-grid-3">
    <div class="step-card">
      <span class="step-num">Step 1</span>
      <img src="{and_1}" class="phone-shot" alt="Android Step 1" />
      <p class="step-title">Open Portal in Chrome</p>
      <p class="step-desc">Visit <a href="{LOGIN_URL}">papergradeai.in/auth/login</a> in <strong>Chrome</strong> and tap <strong>Install Student App on this Device</strong>.</p>
    </div>
    <div class="step-card">
      <span class="step-num">Step 2</span>
      <img src="{and_2}" class="phone-shot" alt="Android Step 2" />
      <p class="step-title">Confirm Install Prompt</p>
      <p class="step-desc">When the <strong>Install app</strong> dialog appears, tap <strong>Install</strong> to add PaperGrade AI to your phone.</p>
    </div>
    <div class="step-card">
      <span class="step-num">Step 3</span>
      <img src="{and_3}" class="phone-shot" alt="Android Step 3" />
      <p class="step-title">App Installed</p>
      <p class="step-desc">Wait for <em>&ldquo;PaperGrade Student PWA installed successfully!&rdquo;</em> &mdash; launch it from your home screen.</p>
    </div>
  </div>

  <!-- IPHONE SAFARI -->
  <div class="section-head">
    <h2>Part 1B: Install the Mobile App on iPhone (iOS)</h2>
    <span class="section-tag safari">Safari Browser Required</span>
  </div>

  <div class="steps-grid-3">
    <div class="step-card">
      <span class="step-num">Step 1</span>
      <img src="{ios_1}" class="phone-shot light" alt="iOS Step 1" />
      <p class="step-title">Open in Safari &amp; Tap Share</p>
      <p class="step-desc">Open <a href="{LOGIN_URL}">papergradeai.in/auth/login</a> in <strong>Safari</strong> and tap the <strong>Share (&uarr;)</strong> icon in the bottom bar.</p>
    </div>
    <div class="step-card">
      <span class="step-num">Step 2</span>
      <img src="{ios_2}" class="phone-shot light" alt="iOS Step 2" />
      <p class="step-title">Tap &ldquo;Add to Home Screen&rdquo;</p>
      <p class="step-desc">Scroll down in the Safari share menu and tap <strong>Add to Home Screen</strong>.</p>
    </div>
    <div class="step-card">
      <span class="step-num">Step 3</span>
      <img src="{ios_3}" class="phone-shot light" alt="iOS Step 3" />
      <p class="step-title">Tap &ldquo;Add&rdquo; to Finish</p>
      <p class="step-desc">Tap <strong>Add</strong> in the top-right corner. The PaperGrade AI app icon is now on your Home Screen.</p>
    </div>
  </div>

  <!-- PAGE 2: STEP-BY-STEP ACCOUNT CLAIM & SIGN-IN -->
  <div class="page-break"></div>

  <div class="brand-header" style="padding: 10px 16px; margin-bottom: 12px;">
    <div class="brand-left">
      <img src="{logo_uri}" class="brand-logo" style="width: 30px; height: 30px;" alt="PaperGrade AI Logo" />
      <div>
        <h1 class="brand-title" style="font-size: 13pt;">Part 2: Activate Your Student Account &amp; Sign In</h1>
        <p class="brand-sub" style="font-size: 8.5pt;">One-time verification using your assigned Roll Number</p>
      </div>
    </div>
    <a href="{CLAIM_URL}" class="btn-pill">Go to Claim Page &rarr;</a>
  </div>

  <div class="callout">
    <strong>Tip:</strong> Find your name in the <strong>Unclaimed Student Rosters</strong> (Part 4) and tap <strong>Claim ID &rarr;</strong> next to your name &mdash; your Roll Number will be <strong>pre-filled automatically</strong> in the activation form.
  </div>

  <div class="steps-grid-2">
    <div class="verify-card">
      <span class="step-num">Step A &bull; First-Time Activation</span>
      <img src="{claim_ui}" class="verify-shot" alt="Claim Student Account UI" />
      <p class="step-title" style="font-size: 10pt;">Claim Your Student ID</p>
      <ol class="verify-list">
        <li>Open the installed <strong>PaperGrade AI</strong> app (or tap <a href="{CLAIM_URL}">papergradeai.in/auth/claim</a>).</li>
        <li>Select the <strong>Claim Account / Claim ID</strong> tab.</li>
        <li>Enter your <strong>Institute Roll Number</strong> (e.g., <code>C25-BVI-079</code>).</li>
        <li>Create and confirm a personal password (minimum <strong>8 characters</strong>).</li>
        <li>Tap <strong>Claim Account &amp; Sign In</strong> to activate your portal.</li>
      </ol>
    </div>

    <div class="verify-card">
      <span class="step-num">Step B &bull; Regular Sign-In</span>
      <img src="{signin_ui}" class="verify-shot" alt="Student Portal Sign-In UI" />
      <p class="step-title" style="font-size: 10pt;">Sign In to Student Portal</p>
      <ol class="verify-list">
        <li>After claiming, open the app (or visit <a href="{LOGIN_URL}">papergradeai.in/auth/login</a>).</li>
        <li>Ensure the <strong>Student</strong> tab is selected.</li>
        <li>Enter your <strong>Roll Number</strong> and your newly created password (or use <strong>Continue with Google</strong> once linked).</li>
        <li>Tap <strong>Sign In to Student Portal</strong> to view exams, upload answer sheets, and check marks.</li>
        <li>Your login stays active for <strong>7 days</strong> &mdash; stay signed in before exam days!</li>
      </ol>
    </div>
  </div>

  <div class="callout green">
    <strong>Exam-Day Tip:</strong> Always open the installed <strong>PaperGrade AI</strong> app from your phone&rsquo;s Home Screen at least 15 minutes before your exam begins so you are pre-authenticated and ready to scan &amp; upload your answer script.
  </div>

  <!-- PAGE 3: GOOGLE ACCOUNT & DRIVE AUTO-SYNC -->
  <div class="page-break"></div>

  <div class="brand-header" style="padding: 10px 16px; margin-bottom: 10px;">
    <div class="brand-left">
      <img src="{logo_uri}" class="brand-logo" style="width: 30px; height: 30px;" alt="PaperGrade AI Logo" />
      <div>
        <h1 class="brand-title" style="font-size: 13pt;">Part 3: Connect Google Account &amp; Auto-Sync Graded PDFs</h1>
        <p class="brand-sub" style="font-size: 8.5pt;">Automatic backup of evaluated answer scripts + 1-Click Google Sign-In</p>
      </div>
    </div>
    <a href="{SETTINGS_URL}" class="btn-pill">Open Settings &rarr;</a>
  </div>

  <div class="section-head" style="margin-top: 4px;">
    <h2>Link Google Drive in Settings</h2>
    <span class="section-tag drive">Recommended Setup</span>
  </div>

  <div class="steps-grid-3">
    <div class="step-card">
      <span class="step-num">Step 1</span>
      <img src="{drive_1}" class="phone-shot tall" alt="Settings Google Drive Not Linked" />
      <p class="step-title">Open Portal Settings</p>
      <p class="step-desc">Go to <a href="{SETTINGS_URL}">papergradeai.in/settings</a>, scroll to <strong>Google Account &amp; Drive Sync</strong>, and tap <strong>Link Google Account &amp; Connect Drive</strong>.</p>
    </div>
    <div class="step-card">
      <span class="step-num">Step 2</span>
      <img src="{drive_2}" class="phone-shot tall" alt="Google OAuth Drive Consent" />
      <p class="step-title">Allow Drive Permission</p>
      <p class="step-desc">Choose your Google account, <strong>tick the Google Drive permission box</strong>, and tap <strong>Continue</strong> to grant access only to PaperGrade files.</p>
    </div>
    <div class="step-card">
      <span class="step-num">Step 3</span>
      <img src="{drive_3}" class="phone-shot tall" alt="Settings Google Drive Connected" />
      <p class="step-title">Drive Active &amp; Syncing</p>
      <p class="step-desc">Once redirected back, verify <strong>Drive Active</strong> is green and review your available Google Drive storage.</p>
    </div>
  </div>

  <div class="drive-info-grid">
    <div class="info-box">
      <p class="info-box-title">Where to Find Your Graded PDFs in Google Drive</p>
      <p style="margin: 0 0 4px 0;">Whenever your exam results are published, PaperGrade AI automatically saves your graded &amp; annotated PDF scripts inside your Drive under:</p>
      <span class="folder-path">My Drive / PaperGrade AI / &lt;Subject&gt;</span>
      <p style="margin: 4px 0 0 0; font-size: 7.9pt; color: #615d59;">
        Example: <code>PaperGrade AI / Maths</code>, <code>PaperGrade AI / Chemistry</code>. PaperGrade AI uses scoped <em>drive.file</em> access &mdash; it <strong>never</strong> reads your personal Drive files.
      </p>
    </div>

    <div class="info-box">
      <p class="info-box-title">Storage Requirement (Est. 1 GB Free)</p>
      <p style="margin: 0 0 4px 0;">Please ensure your Google Drive has at least <strong>1 GB of free storage space</strong> for a comfortable, uninterrupted auto-sync experience across all tests and subjects.</p>
      <p style="margin: 4px 0 0 0; font-size: 7.9pt; color: #615d59;">
        You can check your remaining free space anytime in the <strong>Personal Google Drive Storage</strong> meter right inside <a href="{SETTINGS_URL}">Settings</a>.
      </p>
    </div>
  </div>

  <div class="callout indigo">
    <strong>1-Click Google Sign-In Note:</strong> Once you connect your Google account to your PaperGrade AI account, you will be able to log in directly using <strong>Continue with Google</strong> on <a href="{LOGIN_URL}">papergradeai.in/auth/login</a> &mdash; <strong>no need to enter your Roll Number or password!</strong>
  </div>

  <!-- PAGE 4+: UNCLAIMED STUDENT ROSTERS -->
  <div class="page-break"></div>

  <div class="brand-header" style="padding: 10px 16px; margin-bottom: 10px;">
    <div class="brand-left">
      <img src="{logo_uri}" class="brand-logo" style="width: 30px; height: 30px;" alt="PaperGrade AI Logo" />
      <div>
        <h1 class="brand-title" style="font-size: 13pt;">Part 4A: 11th CET Unclaimed Student Roster</h1>
        <p class="brand-sub" style="font-size: 8.5pt;">CATCH 25 &bull; Borivali &bull; {len(cet11)} Unclaimed Accounts &bull; Tap <strong>Claim ID &rarr;</strong> to auto-fill your Roll Number</p>
      </div>
    </div>
    <div class="batch-badge">C25-BVI-079 &ndash; C25-BVI-123</div>
  </div>
  {table_11}

  <div class="page-break"></div>

  <div class="brand-header" style="padding: 10px 16px; margin-bottom: 10px;">
    <div class="brand-left">
      <img src="{logo_uri}" class="brand-logo" style="width: 30px; height: 30px;" alt="PaperGrade AI Logo" />
      <div>
        <h1 class="brand-title" style="font-size: 13pt;">Part 4B: 12th CET-1 &amp; 12th CET-2 Unclaimed Student Rosters</h1>
        <p class="brand-sub" style="font-size: 8.5pt;">CATCH 25 &bull; Borivali &bull; Tap <strong>Claim ID &rarr;</strong> next to your name to activate your account</p>
      </div>
    </div>
    <div class="batch-badge">{len(cet12_1) + len(cet12_2)} Unclaimed Accounts</div>
  </div>

  <div class="section-head" style="margin-top: 2px;">
    <h2>12th CET-1 &mdash; Unclaimed Accounts ({len(cet12_1)} Students)</h2>
    <span class="section-tag">Already-claimed students can go straight to Settings &rarr; Drive Sync</span>
  </div>
  {table_12_1}

  <div class="section-head" style="margin-top: 12px;">
    <h2>12th CET-2 &mdash; Unclaimed Accounts ({len(cet12_2)} Students)</h2>
    <span class="section-tag">Already-claimed students can go straight to Settings &rarr; Drive Sync</span>
  </div>
  {table_12_2}

</body>
</html>
"""

    scratch_html = ROOT / "scratch/onboarding_guide.html"
    scratch_html.write_text(html_doc, encoding="utf-8")

    header_template = """
    <div style="width: 100%; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; font-size: 8px; color: #615d59; padding: 0 12mm; display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #eceae7; padding-bottom: 4px;">
      <span style="font-weight: 600; color: #000000;">PaperGrade <span style="color: #0075de;">AI</span> &bull; Student Onboarding &amp; Google Drive Guide</span>
      <span>CATCH 25 &bull; Borivali &bull; 11th CET &bull; 12th CET-1 &amp; CET-2</span>
    </div>
    """

    footer_template = """
    <div style="width: 100%; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; font-size: 8px; color: #615d59; padding: 0 12mm; display: flex; justify-content: space-between; align-items: center; border-top: 1px solid #eceae7; padding-top: 4px;">
      <span>Portal: papergradeai.in/auth/login &bull; Claim: papergradeai.in/auth/claim &bull; Drive Setup: papergradeai.in/settings</span>
      <span>Page <span class="pageNumber"></span> of <span class="totalPages"></span></span>
    </div>
    """

    out_pdf_downloads = Path(r"C:\Users\tarun\Downloads\PaperGrade_AI_Student_Onboarding_Guide.pdf")
    out_pdf_artifact = Path(
        r"C:\Users\tarun\.gemini\antigravity\brain\86d6a65d-9e2b-49e9-9c59-1b5a7e9ad7d9\PaperGrade_AI_Student_Onboarding_Guide.pdf"
    )

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.set_content(html_doc, wait_until="load")
        page.pdf(
            path=str(out_pdf_downloads),
            format="A4",
            print_background=True,
            display_header_footer=True,
            header_template=header_template,
            footer_template=footer_template,
            margin={"top": "18mm", "bottom": "16mm", "left": "12mm", "right": "12mm"},
        )
        browser.close()

    out_pdf_artifact.write_bytes(out_pdf_downloads.read_bytes())

    # Remove old 11th-only PDF name if present (ignore if open in viewer)
    for old_path in (
        Path(r"C:\Users\tarun\Downloads\11th_CET_Onboarding_Guide.pdf"),
        Path(r"C:\Users\tarun\.gemini\antigravity\brain\86d6a65d-9e2b-49e9-9c59-1b5a7e9ad7d9\11th_CET_Onboarding_Guide.pdf"),
    ):
        try:
            if old_path.exists():
                old_path.unlink()
        except OSError:
            pass

    print(f"Generated PDF:\n  {out_pdf_downloads}\n  {out_pdf_artifact}")


if __name__ == "__main__":
    main()
