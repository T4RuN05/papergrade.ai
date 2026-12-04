# PaperGrade — onboarding / hero demo

47.5s, 30fps, 1920×1080, light Notion theme. Eight scenes, one persistent app shell.

## Run

```bash
cd motion
npm install
npm run dev      # Remotion Studio, scrub the timeline
npm run render   # out/papergrade-demo.mp4
```

Still frames for review:

```bash
npx remotion still src/index.ts PaperGradeDemo out/scene5-f900.png --frame=900
python scripts/contact_sheet.py
```

## Structure

| File | Role |
| --- | --- |
| `src/theme.ts` | Light Notion tokens, radii, motion constants |
| `src/fonts.ts` | Inter via `@remotion/google-fonts` |
| `src/timeline.ts` | Scene frame ranges — the single source of truth |
| `src/components/Chrome.tsx` | App shell, role badge, primary button, card |
| `src/components/UI.tsx` | Chip, paper sheet, phone frame |
| `src/scenes/*.tsx` | One file per scene |

## Story numbers (keep consistent)

48 scripts · scheme 50 marks · 44.5 initial · 45.0 after teacher override · 46.0 after appeal ·
rank #3 → #2 · 92% · 15-day retention vs Google Drive forever.

## Rules

- Light theme only. One blue action per screen. No gradients or glow.
- Everything driven by frame number; no `Date.now()`.
- Text stays vector. Only the app shell and the phone are chrome.
- `ONBOARDING_MOTION_REFERENCE.md` is the motion study; this composition adapts its grammar,
  not its product or palette.
