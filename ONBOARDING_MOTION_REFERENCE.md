# Onboarding Motion Reference — Transferable Motion Study

**Purpose:** study the supplied clip closely to extract a reusable motion-graphics language for a future, code-rendered PaperGrade AI onboarding video. The clip is a reference for pacing, transitions, depth, blur, and state changes; its Elip product, wording, palette, layout, and storyboard are not the target. This document records the reference and translates its techniques into product-specific directions. No animation or application code has been changed.

## 1. Source and evidence

- **Source:** `C:\Users\tarun\Downloads\onboarding.mp4`
- **Video:** H.264/AVC, progressive, 1164 × 1044 pixels, 30 fps, 36.000 seconds, 1,080 frames, approximately 2.41 MB. Aspect ratio is 97:87 (about 1.115:1).
- **Color/video stream:** 8-bit `yuv420p`, BT.709. There is one video stream and no audio stream.
- **Container metadata:** the MP4 comment says `Made with Remotion 4.0.529`; the encoder tag is `Lavf60.16.100`. This is evidence that the file was rendered or passed through a Remotion/FFmpeg pipeline, but container metadata can be inherited or overwritten and cannot establish which tool authored the original visuals.
- **Review method:** every source frame was included in twelve sequential 30-fps contact sheets (90 frames per sheet), then the motion was checked at 10 fps and key poses at full resolution. Sheet coverage is: 1 `f000–f089`, 2 `f090–f179`, 3 `f180–f269`, 4 `f270–f359`, 5 `f360–f449`, 6 `f450–f539`, 7 `f540–f629`, 8 `f630–f719`, 9 `f720–f809`, 10 `f810–f899`, 11 `f900–f989`, and 12 `f990–f1079`. One full-resolution still per second was also used to read text and inspect key poses. Time windows below are therefore accurate to roughly 0.1 seconds for the sampled motion beats; the MP4 alone does not reveal the original keyframe curves or layer stack.
- **No source project:** no After Effects project, Remotion composition, font files, or original design assets accompanied the MP4. Exact fonts, layer names, original blur settings, and authored keyframe values cannot be recovered from pixels alone.

### How to read this study

The supplied MP4 shows a near-white job-search product branded “elip.” The image shared in chat shows PaperGrade AI’s dark grading workflow and the stages Collect / Rubric / Grade / Appeal / Publish. They are intentionally different: use the MP4 only to study how motion is staged, and use PaperGrade’s actual product, language, and visual system to shape a future video. The reference’s copy, colors, cards, and scene order are not a template to reproduce. PaperGrade’s screenshot is an initial content and art-direction cue; actual screens and product behavior should be checked when implementation begins.

## 2. What the clip communicates

The piece demonstrates an AI job-search assistant completing setup and then doing recurring work for the user:

1. Ask what role the user wants and accept a natural-language query.
2. Read a large set of postings and select three matches.
3. Connect LinkedIn.
4. Parse a resume into a short profile and skill set.
5. Turn the profile, work preferences, and salary target into search filters.
6. Scan postings, choose three jobs, and deliver the results in an inbox-style digest.
7. Show that some days return no matches, then loop back to the search prompt.

The editing is not a succession of unrelated hard cuts. UI elements travel between states: the original query becomes a query pill, job cards become a sign-in prompt, a completed resume becomes extracted tags, and selected tags reappear as criteria on a job card. That spatial continuity is one of the strongest transferable techniques. For PaperGrade, preserve the sense of meaningful objects changing roles, but use grading objects and workflow states that belong to PaperGrade.

## 3. Timecoded reference storyboard (observed, not target script)

This section describes what the Elip reference actually shows so its motion can be studied. It is not a proposed PaperGrade narrative or sequence of screens. Frame numbering is zero-based: `frame n = n / 30 seconds`. The final encoded frame is frame 1079 at 35.9667 seconds. The following windows are approximate visual boundaries, not claims about exact source keyframes.

### 00:00–00:01.8 — Search prompt

- Large centered heading: **“What are we looking for today?”**
- Beneath it, a wide, white rounded composer with a typed query beginning **“paid design internship…”** and resolving to **“paid design internships, remote”**.
- Along the composer’s lower row are **Find jobs**, **Tailor my resume**, **Check my fit**, a microphone icon, and a dark square send button.
- The initial composition is sparse and centered, with a lot of breathing room. The query/caret gives the otherwise still frame a small amount of life.
- A very faint, low-contrast field of job-list rows is already present behind the foreground, foreshadowing the search results.

### 00:01.8–00:03.4 — Query becomes results

- The question and composer soften/fade while the completed query detaches into a small rounded pill near the upper-right part of the composition.
- A response line appears at the left: **“elip. 3 picks for you, out of 214 I read today.”**
- One featured card comes forward; two other job cards emerge behind it. The middle card is the visual anchor, with the side cards offset and partly obscured.
- The featured card reads **Diffzene · Bengaluru**, **UI/UX Design Intern**, with Internship, Remote, and **₹25k a month** tags, a short Figma-related summary, **Strong fit**, and **Open job**. Other visible roles include Lumen Studio and a research internship at Nova Labs.
- The search surface gains scale and depth while the background stays pale and low contrast.

### 00:03.4–00:05.8 — Three cards and a 3D transition

- Three job cards spread into a loose horizontal stack. The middle card remains larger and in front; the left and right cards sit behind it with different offsets.
- Selected chips invert to dark fills with white text. Card edges, corner radii, and soft shadows make the items read as floating physical UI cards.
- Near the end of this beat, the cards compress/rotate toward an edge-on view. The broad card stack resolves into a narrow, black **Continue with LinkedIn** button with a small **RECOMMENDED** badge. The background job rows continue moving behind it.
- This is a short 3D/perspective move, not merely a crossfade: there is visible foreshortening and a moment when the surface is nearly edge-on.

### 00:05.8–00:08.8 — Setup and LinkedIn state

- The headline **“Two minutes of setup.”** reveals in stages, with the lead words dark and the trailing phrase lighter gray.
- The LinkedIn CTA holds near the center. A lighter secondary option beneath it reads **Use Google or GitHub instead**.
- The button status changes to **Connecting to LinkedIn…** with a small activity indicator, then becomes **LinkedIn connected** with a check mark.
- A small white badge appears above it: **Visible to 800+ recruiters**.
- The transition sells a real product state rather than just decorative motion: CTA → pending → success.

### 00:08.8–00:11.8 — Resume drop and parsing

- The LinkedIn success elements shift toward the left as a wide **Drop your resume** area appears to the right.
- One or more white document pages fall in from above and settle over the drop area. Their motion is short and gravity-like, with slight angle/overlap to imply physical sheets.
- A dark processing pill enters and becomes the focus. It reads **suraj mahale CV.pdf**, **Reading…**, and **DEFAULT**, with a circular progress indicator and a thin progress bar.
- The success state is retained behind the processing pill, which creates continuity between account setup and profile setup.

### 00:11.8–00:14.8 — Resume facts become filters

- The file pill resolves to a completed summary: **1 internship · 3 projects · 9 skills**.
- A small **From your resume** label appears, followed by skill/role chips that pop out and arrange into a loose cluster: **Design**, **UI/UX Designer**, **Product Designer**, **Web & UI Designer**, **Figma**, **Wireframing**, and **Prototyping**.
- Work-type choices appear in two rows: **Full-time / Internship / Part-time** and **Remote / Hybrid / On-site**. Internship and Remote are selected, indicated by a dark fill and check mark; unselected options are light.
- A larger white **Your pay goal** card arrives with a horizontal slider. It initially displays **₹0 a month**.
- This sequence is a good example of multiple UI layers animating at different speeds: the résumé pill remains as an anchor while chips, preference toggles, and the slider appear around it.

### 00:14.8–00:17.8 — Salary target and first filtered card

- The slider knob travels to the right and the value counts up to **₹25,000 a month**. The thin track fills with a dark segment behind the knob.
- **Start searching** appears under the slider after the value settles.
- A Diffzene job card enters on the right. The extracted role/experience tags and selected work filters travel toward it and fill its tag row. The result visibly reflects the profile data that was just extracted.
- The scene becomes denser, but the salary slider and one highlighted job card stay readable as the foreground; background rows remain soft.

### 00:17.8–00:21.6 — “Every answer is a filter”

- A large top-centered statement reveals progressively: **“Every answer is a filter.”** The phrase’s second part is lighter gray than the first.
- Selected tags settle into the job card. Unselected/related tags and resume facts remain grouped to the left.
- The composed UI holds long enough to read, then begins to widen and rotate into a search-results surface. This is a transition from close-up product detail to a larger system view.

### 00:21.6–00:25.8 — Live search across a results field

- The earlier card composition pulls back; multiple horizontal rows of tiny job listings expand across the width of the frame.
- The rows sit on slightly different vertical/depth planes and are angled in perspective. They move laterally at different apparent speeds, creating parallax and the impression of scanning a much larger dataset.
- A thin rounded outline selects one listing. A small label above it reads **“elip. reading today’s postings”** and its counter advances visibly through values such as 177, 186, 205, and 214.
- Larger selected job cards rise/slide into the foreground while the small rows continue behind them. Near 24–25 seconds, three results become the prominent set:
  - **Design Ops Intern · Kitebox · Gurugram**
  - **UI Design Intern · Fernway · Remote**
  - **Design Intern · Halcyon · Jaipur**
- The rows carry the strongest directional softness in the clip. Foreground result cards remain more legible than the moving scan field.

### 00:25.8–00:29.5 — “Elip picks three” and inbox transition

- The title **“Elip picks three.”** settles at the top.
- The three picked cards align into a horizontal group while a white inbox panel grows behind them. The cards and inbox briefly overlap, making the transformation feel like the search result is being delivered rather than replaced.
- The inbox header is **Inbox**, with **from Elip** on the right. The first message row reads **Your 3 picks for today**, with company names **Diffzene, Lumen Studio, Nova Labs**.

### 00:29.5–00:33.3 — Daily inbox and the empty day

- The inbox becomes a centered four-row list. Visible content includes:
  - **Thu:** Your 3 picks for today — Diffzene, Lumen Studio, Nova Labs
  - **Wed:** No picks today — Nothing cleared the bar. Back tomorrow.
  - **Tue:** Your 3 picks for today — Qubixo, Saltbox, Fernway
  - **Mon:** Your 3 picks for today — Crossing Infotech, Lattice Bay, Kitebox
- The headline **“In your inbox, every morning.”** appears above it, again with a dark lead phrase and a gray trailing phrase.
- The Wednesday row lifts forward and becomes the selected/active row. The other rows dim, while **“Some days, none.”** appears above. This is the final product message and a deliberate change in emphasis, not a random list animation.

### 00:33.3–00:36.0 — Reset/loop opening

- The selected “No picks today” row fades back into the wider inbox composition.
- The inbox recedes and the composer returns. The headline **“What are we looking for today?”** is visible again and a new query begins typing at the end of the clip.
- The final frame is at 35.9667 seconds, so the apparent loop reset happens at the boundary between clips rather than on a frame at exactly 36.000 seconds.

### Second-by-second frame audit

Each line covers the 30 consecutive frames in that one-second interval. For example, `f000–f029` spans 0.000–0.9667 seconds. The original source frame number is the reliable key for any later comparison render.

- **00s · f000–f029:** centered question and composer; query text/caret is present. The frame is mostly empty near-white space.
- **01s · f030–f059:** composer copy changes into the Elip message state; the query detaches toward the upper right and the question softens. The first response text and a featured role card begin to appear.
- **02s · f060–f089:** query pill and “3 picks” response are readable; the Diffzene card moves to the foreground while other roles remain behind it.
- **03s · f090–f119:** the three-card group becomes clear. The center card is largest; left/right results provide depth and breadth.
- **04s · f120–f149:** job-card details and selected tags settle. The composition begins compressing toward the next state.
- **05s · f150–f179:** cards rotate/foreshorten and resolve to the centered LinkedIn recommendation button.
- **06s · f180–f209:** “Two minutes of setup.” is revealed above the LinkedIn button; secondary sign-in text sits below.
- **07s · f210–f239:** title and CTA hold; the CTA then changes to a connecting state near the end of this interval.
- **08s · f240–f269:** LinkedIn changes from connecting to connected, including its check mark; the recruiter-visibility badge appears.
- **09s · f270–f299:** LinkedIn success shifts left; the resume drop area appears and document sheets start entering from above/right.
- **10s · f300–f329:** the file pill is prominent with `suraj mahale CV.pdf`, “Reading…”, a circular indicator, and a progress bar.
- **11s · f330–f359:** parsing completes; the résumé summary and “From your resume” source label begin to replace the reading state.
- **12s · f360–f389:** résumé summary remains as an anchor; role/skill chips start popping outward from it.
- **13s · f390–f419:** more skill chips settle into a cluster; work-type/location options and the salary card arrive.
- **14s · f420–f449:** selected Internship/Remote options hold; pay goal is still near its initial ₹0 state.
- **15s · f450–f479:** pay slider begins moving and the rupee amount counts upward.
- **16s · f480–f509:** salary reaches ₹25,000/month; “Start searching” is visible; a job card begins entering on the right.
- **17s · f510–f539:** filter chips transfer to the job card and the profile/search composition becomes fully populated.
- **18s · f540–f569:** filtered card and resume-derived tags hold while the top headline begins its reveal.
- **19s · f570–f599:** “Every answer is a filter.” grows into the dominant headline; the wider results-plane transition begins.
- **20s · f600–f629:** the headline is fully readable; close-up components start pulling back into the larger search field.
- **21s · f630–f659:** tilted results rows enter and expand across the frame; a selected row and scan-count label become focal points.
- **22s · f660–f689:** the scan counter is around 177–186; postings glide behind the selected-record outline.
- **23s · f690–f719:** the counter continues upward (around 205); a picked job card lifts out of the moving rows.
- **24s · f720–f749:** the counter reaches 214; three selected jobs form a clearer foreground group.
- **25s · f750–f779:** “Elip picks three.” is fully presented over the three-job composition.
- **26s · f780–f809:** a white inbox panel grows behind/under the job picks; the first digest item appears.
- **27s · f810–f839:** the results field recedes; inbox rows become the main visual object.
- **28s · f840–f869:** inbox contents expand and the “In your inbox…” headline starts to reveal.
- **29s · f870–f899:** the complete four-day inbox list and “In your inbox, every morning.” headline hold.
- **30s · f900–f929:** the inbox remains centered and readable; the emphasis starts shifting toward its no-picks day.
- **31s · f930–f959:** Wednesday’s “No picks today” row lifts above the other rows; surrounding messages fade.
- **32s · f960–f989:** “Some days, none.” is fully readable; the elevated row is the clear focal item.
- **33s · f990–f1019:** the no-picks state holds, then the headline/list begin fading and the prompt composition starts returning.
- **34s · f1020–f1049:** the question/composer reappear; the previous inbox content recedes.
- **35s · f1050–f1079:** a fresh query begins typing in the composer. The clip ends mid-entry, ready to restart at the opening pose.

## 4. Visual system and composition

Everything in this section describes the Elip source’s visual treatment. It is evidence for how its motion reads, not an art direction to copy into PaperGrade; the PaperGrade palette and interface should come from the product itself.

### Palette and contrast

- The stage is near-white/light gray with a barely visible center-to-edge tonal change. It is not a pure blank white field: faint horizontal interface rows and soft haze add depth.
- The principal palette is monochrome: near-black, white, and several neutral grays. Black is reserved for selected chips, primary buttons, processing/status pills, and text emphasis.
- Card borders are very light; shadows are soft, broad, and low-opacity. There are no strong colored gradients or saturated accent fields in the sampled clip.
- Text hierarchy is carried by size, weight, and gray value. The black-plus-gray headline treatment repeats across multiple scenes.

### Typography

- A modern neutral sans-serif is used throughout. The exact family cannot be established from the MP4; it resembles common product UI sans fonts, but choosing Inter/Geist/etc. would be an implementation guess until the source font is found.
- Headlines are large and centered, with sentence case rather than all caps. Secondary content is compact and gray. UI labels use short lines and tightly grouped metadata.
- Numeric values and status counters animate as part of the interface; in a code-rendered adaptation, keep them as actual text so they stay sharp.

### Shape language

- Primary cards: white surfaces, subtle 1 px gray outline, medium-large radius, low diffuse shadow.
- Chips/buttons: rounded pills. Selected state is black with white text; unselected state is white/light gray with dark or gray text.
- Status/toast elements are dark rounded rectangles, often with a white icon at the left and a check/progress indicator at the right.
- The composer is a wide, taller-than-a-single-line white card with its text area above a row of action chips.
- The inbox is a larger white panel containing a stacked set of inset rows, each with a round logo mark, two text lines, and a weekday at right.

### Layout and depth

- The canvas is almost square. Main content is centered horizontally and usually occupies the middle third of the frame, leaving substantial whitespace above and below.
- The clip repeatedly layers a sharp focal card over a much larger, low-contrast field of tiny job rows. That background is clipped at the frame edges so it feels like a world extending beyond the viewport.
- During close-up shots, the main card has a slight elevation and shadow. During search shots, rows become a large tilted plane with several visible bands and a selected record. Smaller background items are deliberately less legible than the focal cards.
- Depth comes from overlaps, scale differences, perspective skew, softness, and shadow; it is not just a flat sequence of screenshots.

## 5. Motion grammar observed

1. **Fast entrance, readable settle.** New cards and chips arrive quickly, then hold nearly still long enough to read. The clip does not keep every UI element in constant motion.
2. **Staggered emergence.** Chips and cards do not all appear on one frame. They come in as a small cascade, making the UI feel assembled from data.
3. **Scale plus translation.** Cards generally move while scaling slightly, then settle into their final position. Their softness/shadow reinforces the impression that they move through depth.
4. **Perspective/3D rotation.** The job-card stack folds/turns into the LinkedIn CTA. The broad search field later tilts as a plane. These are the clearest 3D moments.
5. **State changes inside stable objects.** LinkedIn goes from idle to connecting to connected; the résumé changes from reading to parsed; the salary count changes while its slider moves. The container usually stays present while its content/state changes.
6. **Phrase reveal.** Headline phrases appear in chunks/words rather than as a single static title. The lead phrase is dark and the continuation is gray.
7. **Background motion with foreground priority.** Repeated job rows glide behind the hero object. Directional blur/softness is strongest in this moving field, while the selected card remains relatively sharp.
8. **Semantic morphs.** The query becomes a pill, résumé fields become chips, filter chips become card tags, selected jobs become inbox rows. Keeping these transitions visually connected matters more than adding extra effects.
9. **Intentional emphasis.** A selected row lifts forward while siblings fade; selected filters turn black; successful processing gains a check. Each motion communicates a state change.
10. **Quiet holds between fast moves.** The story alternates brief bursts and pauses. Keeping only the speed and dropping the holds would make this kind of onboarding feel busier and less legible.

### Motion blur: what is visible and what is not

- **Visible:** during major pans/rotations, the repeated results field smears horizontally and becomes softer; some moving cards also appear softened around fast transitions. In held states the hero UI is sharp.
- **Likely implementation:** a combination of a deliberately soft/low-opacity background layer, blur keyed during movement, and render-time motion blur. A final MP4 cannot distinguish those techniques with certainty.
- **Implementation rule:** keep blur on moving/background layers and reduce it as velocity approaches zero. Avoid blurring all text uniformly. For a deterministic rendered video, use temporal subframe sampling or a motion-blur renderer rather than relying only on browser CSS blur; use CSS/SVG blur for an intentionally soft background field.
- **Starting point for tuning:** test a moderate shutter blur around major transitions. The clip does not expose an exact shutter angle, so any numeric shutter setting is a starting hypothesis, not a discovered fact. Use the reference to judge the character of blur, not to demand a pixel match.

## 6. Transfer principles for a PaperGrade onboarding video

The goal is to carry over the reference’s motion logic, not its surface design. Keep PaperGrade’s own dark visual identity and product language. The workflow shown in the shared image provides a useful narrative spine—Collect → Rubric → Grade → Appeal → Publish—but the screen content and behavior in each stage should come from the real product.

### Reference technique to product adaptation

| Motion technique observed in the reference | PaperGrade adaptation idea | Confidence / validation needed |
| --- | --- | --- |
| A prompt/query becomes a pill, then that pill and its meaning travel into later scenes. | Let a collected submission, selected rubric, or grade become the visual anchor that carries into the next stage. Keep identity and placement continuous where the workflow really preserves that object. | Transferable motion principle; choose the actual object from the product UI. |
| Small cards, chips, and status details enter in a staggered cascade. | Reveal queue rows, rubric criteria, score details, or published records in a short sequence rather than popping an entire screen in at once. Reserve this for information that benefits from progressive explanation. | Transferable technique; actual data fields are unverified. |
| One foreground card stays sharp while a larger field of records moves softly behind it. | Use the active submission or selected grade as the readable hero, with other work represented as a subdued queue or gradebook field. Make the foreground/background hierarchy match the real product screen. | Strong transferable technique; avoid implying unsupported workload or counts. |
| A stable UI object changes status internally (idle → processing → complete). | Show real PaperGrade states such as received, being evaluated, or published only if those are true states in the product. Animate status, progress, and completion inside the same object. | State wording and whether progress is available require product confirmation. |
| A group of cards turns or compresses into another surface. | Use a perspective fold or a camera move to bridge stages—for example, submission detail opening into rubric detail—only where the metaphor remains clear and does not suggest a false interaction. | Motion can transfer; transition metaphor needs design review. |
| A chosen record lifts forward while surrounding items dim. | Use selective focus to explain an appeal or highlight a grade being published; let supporting rubric/feedback details come forward only if they exist in the interface. | Appeal is a stage label in the image; exact appeal workflow is unverified. |
| Several rows glide at different apparent speeds, with blur strongest in the background. | Represent collection or grading with layered records and subtle directional blur, while keeping scores, student-facing text, and controls legible. | Transferable depth/blur treatment; choose safe and appropriate data for the audience. |
| A selected result group overlaps and resolves into an inbox panel. | Let completed grades or a publish action resolve into PaperGrade’s real destination surface, if that matches the product. | Destination and publish semantics require confirmation. |

### Candidate stage-by-stage story spine

These are visual directions inferred from the shared screenshot, not claims that the current product has particular controls, statuses, or interactions. Confirm each beat against PaperGrade’s real onboarding goal and UI before animation is designed.

1. **Collect:** establish an incoming-submissions queue; bring one submission into focus and show the real receipt/upload state. A document entering the queue can act as the persistent object for the next scenes.
2. **Rubric:** introduce the relevant rubric beside or over the submission. Criteria may assemble in a measured cascade if that reflects how instructors create, select, or apply rubrics in the product.
3. **Grade:** carry the same submission and rubric into an evaluation state. If the product exposes grading progress or generated feedback, reveal that state within the same anchored card; otherwise use a simpler transition into a completed grade.
4. **Appeal:** focus one real appeal case and connect it visually to its existing grade, rubric, and evidence. Keep the motion calm and legible; do not invent a review step or outcome.
5. **Publish:** resolve the finalized result into the product’s actual publish destination and show a truthful completion state. The final hold should make the user benefit clear before the sequence ends.

For a concise onboarding story, emphasize one clear action and one visible outcome per stage, with a single submission or grade carried across transitions. The reference shows that a few connected objects can communicate a workflow more clearly than a run of unrelated full-screen UI shots. Target duration and screen time per stage remain product decisions.

## 7. Code-only implementation approach

The reference is built from recognizable UI surfaces and text, so the same class of animation can be rendered from code as crisp vector/text layers rather than a painted bitmap. The implementation should target PaperGrade’s actual display and delivery context.

### Recommended composition model

- Treat 1164 × 1044 at 30 fps as measured properties of the reference only. Choose PaperGrade’s aspect ratio, resolution, and frame rate based on where the video will appear; then compose for that canvas from the start.
- Drive all animation from one absolute frame/time value. Define scene boundaries and enter/hold/exit windows in frames; avoid independent wall-clock timers so playback, scrubbing, and export remain deterministic.
- Build reusable components from real PaperGrade surfaces: workflow-stage shell/navigation, submission and queue rows, rubric details, grade/feedback details, appeal state, and publish result. Keep illustrative UI truthful to the product.
- Keep repeated submission/grade records on a separate layer. Use seeded data/positions for repeated records so every render matches and no random drift occurs.
- Prefer HTML/CSS or SVG for cards and text; use transforms for x/y/scale/rotation and perspective transforms for meaningful PaperGrade transitions. Keep content as text/vector shapes to retain crispness.
- Interpolate text and numbers by frame only when the information is real: headline phrase reveals, upload or grading progress, totals, and status labels. Keep UI state data explicit so displayed selection, progress, and completion states match the product story.
- Use easing deliberately: quick ease-out for entry, a restrained spring/overshoot for chips and card settles, and longer eased camera moves for major scene transitions. Preserve the clip’s quiet holds.
- Add motion blur only after the transforms and timing are right. Blur should correlate with movement speed and be layer-specific; protect important text and status details. Render at the target frame rate and inspect on the intended display size.

### Suggested PaperGrade scene/component decomposition

1. `WorkflowIntro`: product value statement and PaperGrade’s actual workflow navigation.
2. `Collect`: incoming submission(s), queue, and truthful receipt state.
3. `Rubric`: the actual rubric selection or criteria surface used by the product.
4. `Grade`: one submission carried into its actual grading result or feedback surface.
5. `Appeal`: the real appeal-review surface and its relationship to the original result.
6. `Publish`: the actual final destination and published/complete state.
7. `WorkflowOutro`: concise value statement or call to action, if appropriate for the delivery context.

These names are structural placeholders, not a committed script. Each scene should define a local frame range while sharing one global timeline. When a real product object persists across stages, animate that same visual object across the boundary where practical; do not force continuity when the workflow changes objects.

### Adaptation checklist for a future build

- Confirm the onboarding objective, audience, actual product stages, and the target video placement/aspect ratio.
- Use PaperGrade’s palette, typography, spacing, icons, and actual interface as the visual source of truth.
- Set target duration, frame rate, and composition size before tuning easing.
- Block the narrative and readable hold times first; then tune movement paths, scale, perspective, shadows, and blur.
- Keep text crisp and status labels truthful. Check legibility at the actual embedded/display size.
- Use deterministic per-frame playback so the sequence exports consistently and can be reviewed or revised precisely.
- Tune transitions that serve the story: a submission entering the workflow, criteria connecting to a grade, an appeal tied to its source grade, and a published result reaching its destination—subject to actual product behavior.
- Use source comparison only to study motion qualities such as timing, depth, blur, and continuity. Do not compare PaperGrade frames pixel-for-pixel against Elip.
- Check the first and last frames for a clean loop only if the chosen delivery context calls for one.

## 8. Current repository context

- The project frontend manifest identifies Next.js 14.2.15, React 18, and Tailwind CSS 3.4.1.
- The frontend manifest does not list Remotion, Framer Motion, GSAP, or another dedicated timeline/motion package as a direct dependency. The MP4’s Remotion tag means a Remotion composition is a plausible future rendering route, but it would require adding that tooling; the existing application stack can also render the UI with React and deterministic CSS/SVG transforms.
- The current app is PaperGrade AI. Its shared screenshot supplies an initial visual/content direction; the Elip clip supplies motion reference only. A later implementation should inspect PaperGrade’s actual onboarding and product screens before choosing its final storyboard.

## 9. Confidence and remaining unknowns

**Confidence is high** about the reference’s visible story beats, approximate timing, layout hierarchy, major motion paths, and foreground/background sharpness treatment. The observed motion grammar can be translated into a deterministic code-rendered composition for PaperGrade without cloning the Elip story or design.

**The study does not aim for pixel identity.** The exact font, hidden layers, original easing curves, shutter/blur settings, project-space dimensions before export, and vector assets are not encoded in the clip. The provenance tag suggests a Remotion export path, but it is not definitive. Before implementation, the remaining product decisions include the onboarding objective and audience, real screens/states for each stage, target placement and aspect ratio, target duration, whether voiceover/music is wanted, and which content can be shown. Those decisions affect the PaperGrade storyboard, not the motion principles observed here.

**Research status:** every frame of the reference was included in the visual review, and its observable motion techniques have been documented for adaptation. This study is ready to inform a PaperGrade-specific storyboard and code implementation when requested. No animation implementation has been started.
