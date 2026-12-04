---
name: onboarding-motion
description: Build or revise the PaperGrade onboarding/hero motion video. Use whenever the task involves animating product screens, storyboarding the landing hero, Remotion/CSS motion for PaperGrade, timing/easing/transitions, or replacing HeroMotionStage with video. Encodes the motion language extracted from the reference clip and the PaperGrade-specific adaptation rules.
---

# PaperGrade Onboarding Motion

Read `ONBOARDING_MOTION_REFERENCE.md` in the repo root before starting. It is the source
study (36s reference clip, 1164x1044, 30fps, near-white Elip job-search UI). The reference is
**motion grammar only** — never copy its product, copy, palette, or scene order.

## Non-negotiables

- Light Notion system is the art direction for this film: canvas #F6F5F4, surface #FFFFFF,
  hairline #E6E6E6, ink #000000, ink-secondary #31302E, ink-muted #615D59, ink-faint #A39E98,
  primary #0075DE, success #1AAE39, warning #DD5B00. One blue action per screen, no gradients,
  no glow, radii 8/6/4, hairline does the separating, ~40% empty space.
- Type is Inter; captions use dark lead clause + gray tail.
- One absolute frame clock. Scene enter/hold/exit windows in frames. No wall-clock timers.
- Text and numbers stay real text/vector. Never rasterize UI into bitmaps.
- Only show states the product actually has. No invented progress, counts, or outcomes.
- Quiet holds between fast moves. Do not keep every element in motion.

## Motion grammar to apply

1. Fast entrance, readable settle.
2. Staggered emergence for chips, rows, criteria (40-70ms steps).
3. Scale + translation together; soft shadow to imply depth.
4. One deliberate perspective/3D moment per transition, not everywhere.
5. State changes inside a stable object (idle -> processing -> complete).
6. Phrase reveal: dark lead clause, gray continuation.
7. Background field moves and softens; foreground hero stays sharp.
8. Semantic morphs: the same object changes role across scenes.
9. Selective emphasis: the chosen row lifts, siblings dim.
10. Blur keyed to velocity, on background layers only.

## Continuity rule

Every scene boundary must be a handoff of the **same visual object**: the last frame of scene N
equals the first frame of scene N+1 (position, scale, state). Pick one protagonist object
(submission sheet, rubric, or grade) and carry it end to end. If the workflow genuinely changes
objects, cut on the object's exit rather than faking continuity.

## Scene decomposition (approved flow)

`Problem -> Workspace -> Build -> Submit -> Grade -> Appeal -> Publish -> Keep`

SaaS demo, 46.5s, 30fps, 1395 frames, light theme. Continuity comes from the **persistent app
shell** (sidebar + header) and the role badge (ADMIN / STUDENT / FACULTY), not from a travelling
object. Each scene: one action, one visible outcome, one truthful state.

Numbers must stay consistent across scenes: 48 scripts, scheme out of 50, grade 44.5 then 45.0
after teacher override, 46.0 after the appeal, rank #3 -> #2.

## Build order

1. Block narrative + hold times.
2. Tune paths, scale, perspective, shadow.
3. Add motion blur last, only on moving/background layers.
4. Verify legibility at the real embed size (~900px wide in the hero, ~380px mobile).
5. Check first/last frames for a clean loop.
6. Respect `prefers-reduced-motion`: poster frame + static fallback.

## Product truths you may show

Timed submission windows and a live upload queue; locked rubrics with criteria marks;
parallel batch grading with per-question scores; revaluation/appeal with faculty revision and
audit log; publish to standings + CSV; 15-day retention; BYOS Google Drive link for permanent
copies; Google sign-in after linking; notifications with deep links.
