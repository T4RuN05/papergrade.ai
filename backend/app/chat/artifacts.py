"""Deterministic, server-hydrated UI artifact cards for Mark.

Rules enforced here:
* Zero LLM involvement: every value comes from the verified role context built by
  ``context.py`` (SQL + ``exam_analytics_snapshots``). The model never authors a card.
* Closed registry: only the six typed payloads below can be produced.
* Route allow-list: every action href is a relative internal route and nothing else.
* At most three cards per turn, de-duplicated by type.
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, field_validator

ARTIFACT_TYPES = (
    "trend_line_chart",
    "comparison_bar_chart",
    "structured_data_table",
    "kpi_summary_strip",
    "printable_brief_card",
    "action_link_card",
)

ALLOWED_ROUTE_PREFIXES = (
    "/student/",
    "/parent/",
    "/exams/",
    "/batches/",
    "/revaluations/",
    "/analytics/",
    "/submissions/",
)

Tone = Literal["neutral", "positive", "warning", "alert"]
ArtifactType = Literal[
    "trend_line_chart",
    "comparison_bar_chart",
    "structured_data_table",
    "kpi_summary_strip",
    "printable_brief_card",
    "action_link_card",
]


# ---------------------------------------------------------------------------
# Route allow-list (mirrored in the frontend before rendering a Next.js Link)
# ---------------------------------------------------------------------------

def is_allowed_route(href: Any) -> bool:
    """True only for a relative internal route on the allow-list."""
    if not isinstance(href, str):
        return False
    h = href.strip()
    if not h or not h.startswith("/") or h.startswith("//"):
        return False
    if any(ch in h for ch in ("\\", ":", "\n", "\r", "\t", " ")):
        return False
    path = h.split("?")[0].split("#")[0]
    if not path.startswith("/"):
        return False
    return any(path == prefix[:-1] or path.startswith(prefix) for prefix in ALLOWED_ROUTE_PREFIXES)


# ---------------------------------------------------------------------------
# Pydantic v2 payload schemas
# ---------------------------------------------------------------------------

class _Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ArtifactMeta(_Schema):
    source: Literal["sql", "snapshot"] = "sql"
    sample_n: Optional[int] = None
    caveat: Optional[str] = None


class TrendPoint(_Schema):
    x: str
    y: float
    meta: Optional[Dict[str, Any]] = None


class TrendSeries(_Schema):
    key: str
    label: str
    variant: Literal["primary", "benchmark", "secondary"] = "primary"
    points: List[TrendPoint]


class TrendData(_Schema):
    x_label: str
    y_unit: str = "%"
    series: List[TrendSeries]


class BarItem(_Schema):
    label: str
    value: float
    max_value: Optional[float] = None
    tone: Tone = "neutral"
    note: Optional[str] = None


class BarData(_Schema):
    orientation: Literal["horizontal", "vertical"] = "horizontal"
    unit: Literal["marks", "%", "count"] = "marks"
    bars: List[BarItem]


class TableColumn(_Schema):
    key: str
    label: str
    align: Literal["left", "right"] = "left"
    sortable: bool = True


class TableData(_Schema):
    columns: List[TableColumn]
    rows: List[Dict[str, Any]]
    export_filename: Optional[str] = None


class KpiItem(_Schema):
    label: str
    value: Any
    delta: Optional[str] = None
    tone: Tone = "neutral"
    subtext: Optional[str] = None


class KpiData(_Schema):
    items: List[KpiItem]

    @field_validator("items")
    @classmethod
    def _two_to_four(cls, value: List[KpiItem]) -> List[KpiItem]:
        if not 2 <= len(value) <= 4:
            raise ValueError("kpi_summary_strip requires 2-4 items")
        return value


class BriefSection(_Schema):
    heading: str
    bullets: List[str]


class BriefData(_Schema):
    badge: str
    header_title: str
    header_meta: List[str]
    sections: List[BriefSection]
    footer_note: Optional[str] = None


class ActionItem(_Schema):
    label: str
    description: Optional[str] = None
    href: str
    tone: Literal["default", "warning"] = "default"
    disabled_reason: Optional[str] = None

    @field_validator("href")
    @classmethod
    def _internal_route(cls, value: str) -> str:
        if not is_allowed_route(value):
            raise ValueError(f"route not on allow-list: {value!r}")
        return value


class ActionData(_Schema):
    actions: List[ActionItem]


_DATA_MODEL = {
    "trend_line_chart": TrendData,
    "comparison_bar_chart": BarData,
    "structured_data_table": TableData,
    "kpi_summary_strip": KpiData,
    "printable_brief_card": BriefData,
    "action_link_card": ActionData,
}


def _new_id() -> str:
    return f"art_{uuid.uuid4().hex[:10]}"


def _card(
    kind: ArtifactType,
    title: str,
    data: _Schema,
    subtitle: Optional[str] = None,
    meta: Optional[ArtifactMeta] = None,
) -> Optional[Dict[str, Any]]:
    """Validate a payload and return the JSON envelope (None when invalid/empty)."""
    if data is None:
        return None
    try:
        payload = data.model_dump(mode="json")
    except Exception:
        return None
    if not payload:
        return None
    return {
        "id": _new_id(),
        "type": kind,
        "title": title[:80],
        "subtitle": subtitle[:140] if subtitle else None,
        "data": payload,
        "meta": (meta or ArtifactMeta()).model_dump(mode="json"),
    }


# ---------------------------------------------------------------------------
# Query intent detection (deterministic)
# ---------------------------------------------------------------------------

_TREND_RE = re.compile(
    r"\b(trend|trajectory|progress|history|over time|improv|declin|growth|graph|chart|timeline|"
    r"compare (?:my|the|his|her) (?:exams?|tests?))\b"
)
_COMPARE_RE = re.compile(
    r"\b(compare|comparison|breakdown|autopsy|lost marks?|los(?:e|es|ing|t) (?:marks?|points?)|where .*(?:lose|losing|lost|drop)|weak|weakest|"
    r"bucket|score ?band|bands?|difficulty|discrimination|failure rate|root cause|mistakes?|"
    r"kam|kami|chuki|chook)\b|"
    # Devanagari has no word boundaries after matras, so match without \b.
    r"(?:कमी|कम|चूक|गुण)"
)
_TABLE_RE = re.compile(
    r"\b(table|list|rows?|question[- ]by[- ]question|per question|at[- ]risk|queue|pending|"
    r"matrix|recent exams?|item analysis|which questions?|absent|miss(?:ed|ing)? (?:tests?|exams?))\b|"
    r"(?:गैरहजर)"
)
_KPI_RE = re.compile(
    r"\b(summary|overview|kpi|pulse|status|snapshot|average|rank)\b|"
    r"(?:अंक|रैंक|रँक|गुण)"
)
_BRIEF_RE = re.compile(
    r"\b(plan|brief|briefing|ptm|parent[- ]teacher|action plan|next test|executive|weekly)\b"
)
_LINK_RE = re.compile(
    r"\b(pdf|checked paper|download|open|link|view|purged|expire|revaluation|re-?evaluation|appeal|"
    r"re-?check)\b|"
    r"(?:रीचेक)"
)
_ACADEMIC_RE = re.compile(
    r"\b(marks?|scores?|scored|grades?|graded|results?|ranks?|exams?|tests?|papers?|questions?|"
    r"performance|study|improve|weak|strong|percent|subjects?|report|progress|trajectory|trend|"
    r"compare|comparison|breakdown|plan|brief|pdf|revalu|appeal|analytic|analysis|summary|overview|"
    r"pulse|risk|queue|bands?|difficulty|rubric|autopsy|mistakes?|child|batch|branch|institute|"
    r"students?|classes?|kpi|"
    r"kam|kami|chuki|absent|recheck)\b|"
    r"(?:अंक|गुण|कमी|कम|चूक|गैरहजर|रीचेक|रैंक|रँक)"
)


# "Drive kaise connect karein?" is a support walkthrough, not a data question.
_HOWTO_RE = re.compile(
    r"\b(?:kaise|kese|kaisay)\b|\bhow\s+(?:to|do|can|should|does)\b|\bsteps?\s+(?:to|for)\b",
    re.IGNORECASE,
)
# Narrative cards restate data; on a how-to they replace the answer instead of adding
# to it. Data cards (table/chart) may still be genuinely useful for a mixed question.
_HOWTO_BLOCKED = ("printable_brief_card", "kpi_summary_strip")


def _academic_intent(q: str) -> bool:
    return bool(_ACADEMIC_RE.search(q))


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def _num(value: Any, digits: int = 1) -> float:
    try:
        return round(float(value or 0.0), digits)
    except (TypeError, ValueError):
        return 0.0


def _pct_label(value: Any, digits: int = 1) -> str:
    return f"{_num(value, digits)}%"


def _short(text: Any, limit: int = 18) -> str:
    raw = str(text or "").strip()
    return raw if len(raw) <= limit else raw[: limit - 1].rstrip() + "…"


def _truthy(value: Any) -> bool:
    return bool(value) if not isinstance(value, str) else value.lower() in ("1", "true", "yes")


def _date_label(value: Any) -> str:
    raw = str(value or "").strip()
    return raw[:10] if len(raw) >= 10 else (raw or "—")


# ---------------------------------------------------------------------------
# STUDENT
# ---------------------------------------------------------------------------

_AUTOPSY_TONES = {
    "Unattempted": "alert",
    "Concept Gaps": "warning",
    "Execution Slips": "warning",
    "Presentation": "neutral",
}


def _trend_shape(values: List[float]) -> Dict[str, Any]:
    """First/last alone hid a 12-point dip inside a 6-exam band."""
    if not values:
        return {}
    changes = [values[i] - values[i - 1] for i in range(1, len(values))]
    turning = any(
        changes[i - 1] * changes[i] < 0 for i in range(1, len(changes))
    )
    return {
        "first": round(values[0], 1),
        "last": round(values[-1], 1),
        "min": round(min(values), 1),
        "max": round(max(values), 1),
        "range": round(max(values) - min(values), 1),
        "non_monotonic": turning,
    }


_STUDENT_AUTOPSY_RE = re.compile(
    r"\b(autopsy|lost marks?|los(?:e|es|ing|t) (?:marks?|points?)|concept gaps?|calculation slips?|"
    r"execution slips?|silly mistakes?|mistakes?|skipped|unattempted|presentation|root cause|"
    r"where .*(?:lose|losing|lost|drop)|kam|kami|chuki|chook)\b|"
    r"(?:कमी|कम|चूक|गुण)"
)
_STUDENT_SUBJECT_CMP_RE = re.compile(
    r"\b(subjects?|physics|chem(?:istry)?|math(?:s|ematics)?|bio(?:logy)?)\b"
)
_STUDENT_EXAM_CMP_RE = re.compile(
    r"\b(compare|comparison|versus|vs\.?|across (?:exams?|tests?)|between (?:exams?|tests?))\b"
)


def _student_trend(traj: List[Dict[str, Any]], focus: Optional[str] = None) -> Optional[Dict[str, Any]]:
    points = [t for t in traj if t.get("percentage") is not None]
    if len(points) < 2:
        return None
    points = points[-6:]
    values = [_num(p.get("percentage")) for p in points]
    shape = _trend_shape(values)
    caveat = None
    if shape.get("non_monotonic"):
        caveat = (
            f"Scores ranged {shape['min']:g}%–{shape['max']:g}% (a {shape['range']:g}-point "
            "spread) and did not move in one direction; never describe the trend from the "
            "first and last points alone."
        )
    scope_prefix = f"{focus.strip()} • " if focus and str(focus).strip() else ""
    return _card(
        "trend_line_chart",
        "Your score trend",
        TrendData(
            x_label="Exam",
            y_unit="%",
            series=[
                TrendSeries(
                    key="student",
                    label="You",
                    variant="primary",
                    points=[TrendPoint(x=_short(p.get("exam_title"), 14), y=_num(p.get("percentage"))) for p in points],
                )
            ],
        ),
        subtitle=(
            f"{scope_prefix}{len(points)} most recent published exams • "
            f"range {shape['min']:g}%–{shape['max']:g}%"
        ),
        meta=ArtifactMeta(source="snapshot", caveat=caveat),
    )


def _student_exam_comparison(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    subs = [
        s for s in (ctx.get("recent_published_submissions") or [])
        if isinstance(s, dict) and s.get("percentage") is not None
    ]
    if len(subs) < 2:
        return None
    bars = [
        BarItem(
            label=_short(s.get("exam_title") or s.get("subject") or "Exam", 20),
            value=_num(s.get("percentage")),
            tone="positive" if _num(s.get("percentage")) >= 60 else ("warning" if _num(s.get("percentage")) >= 40 else "alert"),
        )
        for s in subs[:6]
    ]
    return _card(
        "comparison_bar_chart",
        "Exam score comparison",
        BarData(orientation="horizontal", unit="%", bars=bars),
        subtitle=f"{len(bars)} recent published exams",
        meta=ArtifactMeta(source="sql"),
    )


def _student_subject_comparison(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    subs = [
        s for s in (ctx.get("recent_published_submissions") or [])
        if isinstance(s, dict) and s.get("percentage") is not None and s.get("subject")
    ]
    buckets: Dict[str, List[float]] = {}
    for s in subs:
        subj = str(s.get("subject")).strip()
        if subj:
            buckets.setdefault(subj, []).append(_num(s.get("percentage")))
    if len(buckets) < 2:
        return None
    bars = []
    for subj, vals in list(buckets.items())[:8]:
        avg = round(sum(vals) / len(vals), 1)
        bars.append(
            BarItem(
                label=_short(subj, 20),
                value=avg,
                tone="positive" if avg >= 60 else ("warning" if avg >= 40 else "alert"),
            )
        )
    return _card(
        "comparison_bar_chart",
        "Subject average comparison",
        BarData(orientation="horizontal", unit="%", bars=bars),
        subtitle=f"Average % across {len(subs)} published exams",
        meta=ArtifactMeta(source="sql"),
    )


def _student_autopsy(analytics: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    rows = analytics.get("lost_marks_autopsy") or []
    bars = [
        BarItem(
            label=str(r.get("bucket") or "Other"),
            value=_num(r.get("marks")),
            tone=_AUTOPSY_TONES.get(str(r.get("bucket")), "neutral"),  # type: ignore[arg-type]
        )
        for r in rows
        if r.get("bucket")
    ]
    if not bars or not any(b.value > 0 for b in bars):
        return None
    return _card(
        "comparison_bar_chart",
        "Lost-marks autopsy",
        BarData(orientation="horizontal", unit="marks", bars=bars),
        subtitle="Marks lost by cause across published exams",
        meta=ArtifactMeta(source="sql", caveat="Buckets come from rubric criteria, not estimated time."),
    )


def _question_status(q: Dict[str, Any]) -> str:
    flags: List[str] = []
    if _truthy(q.get("is_missing")):
        flags.append("Unattempted")
    if _truthy(q.get("needs_review")):
        flags.append("Needs review")
    if _truthy(q.get("is_manual_override")):
        flags.append("Teacher adjusted")
    if _truthy(q.get("low_confidence_reading")):
        flags.append("Low-confidence read")
    if _truthy(q.get("is_extra_attempt")):
        flags.append("Extra attempt")
    return ", ".join(flags) if flags else "Graded"


def _student_question_table(ctx: Dict[str, Any], focus: Optional[str]) -> Optional[Dict[str, Any]]:
    subs = ctx.get("recent_published_submissions") or []
    if not subs:
        return None
    chosen = subs[0]
    if focus:
        # The model names the exam/subject it is talking about; honour it instead of
        # always showing the newest paper. Falls back to subs[0] when nothing matches.
        needle = str(focus).strip().lower()
        for sub in subs:
            hay = " ".join(
                str(sub.get(k) or "") for k in ("submission_id", "exam_title", "subject")
            ).lower()
            if needle and hay and (needle in hay or hay in needle):
                chosen = sub
                break
    questions = chosen.get("questions") or []
    if not questions:
        return None
    rows: List[Dict[str, Any]] = []
    for q in questions[:12]:
        awarded = _num(q.get("awarded_marks"))
        max_marks = _num(q.get("max_marks"))
        rows.append(
            {
                "question": str(q.get("question_id") or "—")
                + (f" ({q.get('subquestion_id')})" if q.get("subquestion_id") else ""),
                "awarded": awarded,
                "max": max_marks,
                "lost": _num(max(0.0, max_marks - awarded)),
                "status": _question_status(q),
            }
        )
    slug = re.sub(r"[^a-z0-9]+", "-", str(chosen.get("exam_title") or "exam").lower()).strip("-")[:40]
    return _card(
        "structured_data_table",
        "Question-by-question marks",
        TableData(
            columns=[
                TableColumn(key="question", label="Question"),
                TableColumn(key="awarded", label="Awarded", align="right"),
                TableColumn(key="max", label="Max", align="right"),
                TableColumn(key="lost", label="Lost", align="right"),
                TableColumn(key="status", label="Status"),
            ],
            rows=rows,
            export_filename=f"{slug or 'exam'}-questions.csv",
        ),
        subtitle=f"{chosen.get('exam_title') or 'Latest exam'} • {chosen.get('subject') or ''}".strip(" •"),
    )


def _student_kpi(analytics: Dict[str, Any], ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not analytics:
        return None
    items: List[KpiItem] = [
        KpiItem(label="Average", value=_pct_label(analytics.get("average_pct")), subtext=f"{analytics.get('exams_count', 0)} published exams"),
        KpiItem(label="Attempt rate", value=_pct_label(analytics.get("attempt_rate_pct")), tone="neutral"),
        KpiItem(
            label="Accuracy",
            value=_pct_label(analytics.get("accuracy_pct")),
            tone="positive" if _num(analytics.get("accuracy_pct")) >= 60 else "warning",
        ),
    ]
    for sub in ctx.get("recent_published_submissions") or []:
        if sub.get("batch_rank"):
            items.append(
                KpiItem(
                    label="Batch rank",
                    value=f"{sub.get('batch_rank')} / {sub.get('batch_total_ranked')}",
                    subtext=_short(sub.get("exam_title"), 24),
                )
            )
            break
    return _card(
        "kpi_summary_strip",
        "Performance snapshot",
        KpiData(items=items[:4]),
        subtitle=str(analytics.get("batch_name") or "") or None,
    )


def _student_brief(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    analytics = ctx.get("analytics") or {}
    recovery = analytics.get("top_recovery_opportunities") or []
    buckets = [b for b in (analytics.get("lost_marks_autopsy") or []) if _num(b.get("marks")) > 0]
    if not buckets and not recovery:
        return None
    where_lost = [f"{b.get('bucket')}: {_num(b.get('marks'))} marks" for b in buckets[:4]]
    focus = [f"{_short(r.get('criterion'), 70)} — {_num(r.get('lost_marks'))} marks" for r in recovery[:3]]
    sections = [
        BriefSection(heading="Where marks are going", bullets=where_lost or ["No lost marks recorded yet."]),
        BriefSection(heading="Practice before the next test", bullets=focus or ["Attempt every question before the window closes."]),
        BriefSection(
            heading="How to practise",
            bullets=[
                "Redo the lost-mark questions from scratch, then check against the rubric.",
                "Simulate exam timing so unattempted questions are reduced.",
            ],
        ),
    ]
    profile = ctx.get("student_profile") or {}
    return _card(
        "printable_brief_card",
        "Next-test action plan",
        BriefData(
            badge="ACTION PLAN",
            header_title="Next-test action plan",
            header_meta=[m for m in (profile.get("batch_name"), profile.get("branch_name")) if m],
            sections=sections,
            footer_note="Built from your published grading records with verified rubric criteria.",
        ),
        subtitle=f"Based on {analytics.get('exams_count', 0)} published exams",
    )


def _student_actions(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    actions: List[ActionItem] = []
    for sub in ctx.get("recent_published_submissions") or []:
        if _truthy(sub.get("is_document_purged")):
            continue
        days = sub.get("pdf_days_remaining")
        if days is None or _num(days) <= 0:
            continue
        route = sub.get("route")
        if not is_allowed_route(route):
            continue
        actions.append(
            ActionItem(
                label="View checked paper",
                description=f"{_short(sub.get('exam_title'), 40)} • PDF available for {int(_num(days))} more day(s)",
                href=str(route),
            )
        )
        break

    for sub in ctx.get("recent_published_submissions") or []:
        if sub.get("revaluation_window_open"):
            actions.append(
                ActionItem(
                    label="Request revaluation",
                    description="7-day window open for this result",
                    href="/student/revaluation",
                    tone="warning",
                )
            )
            break

    for rev in ctx.get("revaluation_requests") or []:
        if rev.get("status") in ("SUBMITTED", "IN_REVIEW", "PENDING"):
            actions.append(
                ActionItem(
                    label="Track revaluation",
                    description=_short(rev.get("exam_title"), 40),
                    href="/student/revaluation",
                )
            )
            break

    if not actions:
        return None
    return _card("action_link_card", "Open next", ActionData(actions=actions[:3]))


def _student_cards(ctx: Dict[str, Any], q: str, focus: Optional[str]) -> Dict[str, Optional[Dict[str, Any]]]:
    analytics = ctx.get("analytics") or {}
    traj = analytics.get("trajectory") or []
    wants_autopsy = bool(_STUDENT_AUTOPSY_RE.search(q))
    wants_subject_cmp = bool(_STUDENT_SUBJECT_CMP_RE.search(q)) and bool(_STUDENT_EXAM_CMP_RE.search(q))
    wants_exam_cmp = bool(_STUDENT_EXAM_CMP_RE.search(q))
    if wants_autopsy:
        comparison = _student_autopsy(analytics)
    elif wants_subject_cmp:
        comparison = _student_subject_comparison(ctx) or _student_exam_comparison(ctx) or _student_autopsy(analytics)
    elif wants_exam_cmp:
        comparison = _student_exam_comparison(ctx) or _student_subject_comparison(ctx) or _student_autopsy(analytics)
    else:
        comparison = _student_autopsy(analytics) or _student_exam_comparison(ctx)
    return {
        "trend_line_chart": _student_trend(traj, focus=focus),
        "comparison_bar_chart": comparison,
        "structured_data_table": _student_question_table(ctx, focus),
        "kpi_summary_strip": _student_kpi(analytics, ctx),
        "printable_brief_card": _student_brief(ctx),
        "action_link_card": _student_actions(ctx),
    }


# ---------------------------------------------------------------------------
# PARENT (strictly read-only; n >= 10 benchmark gate; median on skew)
# ---------------------------------------------------------------------------

_PARENT_BAR_MAP = {
    "Unattempted": ("Left Blank", "alert"),
    "Concept Gaps": ("Needs Concept Revision", "warning"),
    "Execution Slips": ("Silly / Calculation Mistakes", "warning"),
}

BENCHMARK_MIN_N = 10
MEDIAN_SKEW_PP = 3.0


def _parent_trend(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    analytics = ctx.get("analytics") or {}
    traj = [t for t in (analytics.get("trajectory") or []) if t.get("percentage") is not None]
    if len(traj) < 2:
        return None
    traj = traj[-6:]
    child_points = [TrendPoint(x=_short(t.get("exam_title"), 14), y=_num(t.get("percentage"))) for t in traj]

    bench_points: List[TrendPoint] = []
    skewed = False
    for t in traj:
        n = int(_num(t.get("batch_sample_n"), 0))
        avg = t.get("batch_average_pct")
        if avg is None or n < BENCHMARK_MIN_N:
            continue
        meta: Dict[str, Any] = {"sample_n": n}
        median = t.get("batch_median_pct")
        if median is not None:
            meta["median_pct"] = _num(median)
            if abs(_num(avg) - _num(median)) > MEDIAN_SKEW_PP:
                skewed = True
        bench_points.append(TrendPoint(x=_short(t.get("exam_title"), 14), y=_num(avg), meta=meta))

    series = [TrendSeries(key="student", label="Your child", variant="primary", points=child_points)]
    if bench_points:
        series.append(TrendSeries(key="benchmark", label="Batch Avg", variant="benchmark", points=bench_points))

    shape = _trend_shape([_num(t.get("percentage")) for t in traj])
    subtitle = "Latest published exams"
    if bench_points:
        subtitle += " • Batch benchmark shown where n ≥ 10"
    if shape:
        subtitle += f" • range {shape['min']:g}%–{shape['max']:g}%"
    caveats: List[str] = []
    if shape.get("non_monotonic"):
        caveats.append(
            f"Scores ranged {shape['min']:g}%–{shape['max']:g}% (a {shape['range']:g}-point "
            "spread) and did not move in one direction; never describe the trend from the "
            "first and last points alone."
        )
    if skewed:
        caveats.append(
            "Batch mean and median differ by more than 3 points, so the benchmark may hide "
            "a skewed score spread."
        )
    return _card(
        "trend_line_chart",
        "Progress over time",
        TrendData(x_label="Exam", y_unit="%", series=series),
        subtitle=subtitle,
        meta=ArtifactMeta(source="snapshot", caveat=" ".join(caveats) or None),
    )


def _parent_comparison(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    analytics = ctx.get("analytics") or {}
    bars: List[BarItem] = []
    for row in analytics.get("root_cause_bars") or []:
        mapped = _PARENT_BAR_MAP.get(str(row.get("bucket")))
        if not mapped:
            continue
        bars.append(BarItem(label=mapped[0], value=_num(row.get("marks")), tone=mapped[1]))  # type: ignore[arg-type]
    if not bars or not any(b.value > 0 for b in bars):
        return None
    return _card(
        "comparison_bar_chart",
        "Where marks are lost",
        BarData(orientation="horizontal", unit="marks", bars=bars),
        subtitle="Plain-language breakdown for parents",
    )


def _parent_table(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    row_titles: List[str] = []
    for sub in ctx.get("recent_published_submissions") or []:
        rows.append(
            {
                "date": _date_label(sub.get("graded_at")),
                "subject": str(sub.get("subject") or "—"),
                "status": "GRADED",
                "score": _pct_label(sub.get("percentage")),
                "batch_avg": "—",
            }
        )
        row_titles.append(str(sub.get("exam_title") or "").strip().lower())
    for exam in ctx.get("missed_or_upcoming_exams") or []:
        status = str(exam.get("status") or "").upper()
        rows.append(
            {
                "date": "—",
                "subject": str(exam.get("subject") or "—"),
                "status": "MISSED" if status in ("CLOSED", "EXPIRED", "COMPLETED") else "PENDING",
                "score": "—",
                "batch_avg": "—",
            }
        )
        row_titles.append(str(exam.get("title") or exam.get("exam_title") or "").strip().lower())
    if not rows:
        return None

    # Fill the anonymized batch average only where the snapshot had n >= 10.
    traj_by_title = {
        str(t.get("exam_title") or "").strip().lower(): t
        for t in ((ctx.get("analytics") or {}).get("trajectory") or [])
        if t.get("exam_title")
    }
    for row, exam_title in zip(rows, row_titles):
        match = traj_by_title.get(exam_title) if exam_title else None
        if not match and exam_title:
            match = next((t for title, t in traj_by_title.items() if title in exam_title or exam_title in title), None)
        if not match:
            continue
        n = int(_num(match.get("batch_sample_n"), 0))
        if match.get("batch_average_pct") is not None and n >= BENCHMARK_MIN_N:
            row["batch_avg"] = _pct_label(match.get("batch_average_pct"))

    return _card(
        "structured_data_table",
        "Recent exams",
        TableData(
            columns=[
                TableColumn(key="date", label="Date"),
                TableColumn(key="subject", label="Subject"),
                TableColumn(key="status", label="Status"),
                TableColumn(key="score", label="Score", align="right"),
                TableColumn(key="batch_avg", label="Batch Avg", align="right"),
            ],
            rows=rows[:10],
            export_filename="recent-exams.csv",
        ),
        subtitle="Batch average appears only when at least 10 papers were submitted.",
    )


def _parent_kpi(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    analytics = ctx.get("analytics") or {}
    pulse = str(analytics.get("pulse") or "STEADY")
    pulse_tone = {"IMPROVING": "positive", "STEADY": "neutral", "NEEDS_ATTENTION": "warning"}.get(pulse, "neutral")
    missed = len(ctx.get("missed_or_upcoming_exams") or [])
    items = [
        KpiItem(label="Pulse", value=pulse.replace("_", " ").title(), tone=pulse_tone),
        KpiItem(label="Average", value=_pct_label(analytics.get("average_pct"))),
        KpiItem(label="Missed tests", value=missed, tone="warning" if missed else "neutral"),
    ]
    return _card("kpi_summary_strip", "Parent pulse", KpiData(items=items), subtitle="Read-only summary")


def _parent_brief(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    analytics = ctx.get("analytics") or {}
    profile = ctx.get("student_profile") or {}
    pulse = str(analytics.get("pulse") or "STEADY")
    weak = [
        _PARENT_BAR_MAP.get(str(b.get("bucket")), (str(b.get("bucket")), ""))[0]
        for b in (analytics.get("root_cause_bars") or [])
        if _num(b.get("marks")) > 0
    ]
    sections = [
        BriefSection(
            heading="What we can see",
            bullets=[
                f"Average score: {_pct_label(analytics.get('average_pct'))}.",
                f"Latest pulse: {pulse.replace('_', ' ').title()}.",
            ],
        ),
        BriefSection(
            heading="Where to help at home",
            bullets=[f"Spend 20 focused minutes on {area.lower()}." for area in weak[:3]]
            or ["Encourage a full attempt in the next test window."],
        ),
        BriefSection(
            heading="How to use this",
            bullets=[
                "Ask your child to walk you through one corrected question.",
                "Check the portal together before the next test window closes.",
            ],
        ),
    ]
    title = f"{str(profile.get('full_name') or 'Your child').split()[0]}'s progress brief"
    return _card(
        "printable_brief_card",
        "Parent summary",
        BriefData(
            badge="PARENT BRIEF",
            header_title=title,
            header_meta=[m for m in (profile.get("batch_name"), profile.get("branch_name")) if m],
            sections=sections,
            footer_note="Scores come from published grading records. No peer names or ranks are included.",
        ),
    )


def _parent_actions(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Parents are read-only: never a filing, upload or Drive-sync action."""
    actions: List[ActionItem] = []
    for sub in ctx.get("recent_published_submissions") or []:
        if _truthy(sub.get("is_document_purged")):
            continue
        days = sub.get("pdf_days_remaining")
        if days is None or _num(days) <= 0:
            continue
        route = sub.get("route")
        if not is_allowed_route(route) or not str(route).startswith("/parent/"):
            continue
        actions.append(
            ActionItem(
                label="Open checked paper",
                description=f"Available for {int(_num(days))} more day(s)",
                href=str(route),
            )
        )
        break
    if actions:
        return _card("action_link_card", "Read-only links", ActionData(actions=actions))
    return _card(
        "action_link_card",
        "Read-only links",
        ActionData(actions=[ActionItem(label="Open exam history", href="/parent/portal?tab=exams")]),
    )


def _parent_cards(ctx: Dict[str, Any], q: str, focus: Optional[str]) -> Dict[str, Optional[Dict[str, Any]]]:
    return {
        "trend_line_chart": _parent_trend(ctx),
        "comparison_bar_chart": _parent_comparison(ctx),
        "structured_data_table": _parent_table(ctx),
        "kpi_summary_strip": _parent_kpi(ctx),
        "printable_brief_card": _parent_brief(ctx),
        "action_link_card": _parent_actions(ctx),
    }


# ---------------------------------------------------------------------------
# BRANCH_MANAGER
# ---------------------------------------------------------------------------

DQ_MIN_N = 15
DQ_LOW_CONFIDENCE_MAX = 20


def _item_analysis(ctx: Dict[str, Any]) -> Dict[str, Any]:
    return ctx.get("item_analysis") or {}


def _branch_bands(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    analytics = ctx.get("analytics") or {}
    bands = analytics.get("score_bands") or []
    if not bands:
        return None
    tones = {"<40%": "alert", "40-60%": "warning", "60-80%": "neutral", "80%+": "positive"}
    bars = [
        BarItem(
            label=str(b.get("band")),
            value=float(b.get("count") or 0),
            tone=tones.get(str(b.get("band")), "neutral"),  # type: ignore[arg-type]
        )
        for b in bands
    ]
    if not any(b.value > 0 for b in bars):
        return None
    latest = analytics.get("latest_exam") or {}
    return _card(
        "comparison_bar_chart",
        "Score-band distribution",
        BarData(orientation="vertical", unit="count", bars=bars),
        subtitle=f"{latest.get('title') or 'Latest published exam'} • {int(_num(latest.get('submitted_count')))} papers",
        meta=ArtifactMeta(source="snapshot", sample_n=int(_num(latest.get("submitted_count"))) or None),
    )


def _branch_batch_comparison(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Side-by-side batch means.

    A "CET-1 vs CET-2" question used to fall through to the single-exam score
    bands, so the card showed one exam's distribution while the prose compared
    two batches — the card contradicted the answer.
    """
    analytics = ctx.get("analytics") or {}
    rows = [
        b
        for b in (analytics.get("batches") or [])
        if b.get("batch_name") and b.get("mean_pct") is not None
    ]
    if len(rows) < 2:
        return None
    shown = rows[:8]
    bars = [
        BarItem(
            label=_short(b.get("batch_name"), 22),
            value=_num(b.get("mean_pct")),
            tone=(
                "positive"
                if _num(b.get("mean_pct")) >= 60
                else ("warning" if _num(b.get("mean_pct")) >= 40 else "alert")
            ),
        )
        for b in shown
    ]
    papers = sum(int(_num(b.get("students_with_results"))) for b in shown)
    return _card(
        "comparison_bar_chart",
        "Batch comparison",
        BarData(orientation="horizontal", unit="%", bars=bars),
        subtitle=f"Average score by batch • {analytics.get('window_basis') or 'recent published exams'}",
        meta=ArtifactMeta(
            source="sql",
            sample_n=papers or None,
            caveat="Each bar is the batch's average percentage, not one exam's score bands.",
        ),
    )


def _branch_difficulty(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    stats = item.get("question_stats") or []
    if not stats:
        return None
    bars = []
    for row in stats[:8]:
        p = _num(row.get("difficulty_p")) * 100.0
        bars.append(
            BarItem(
                label=str(row.get("question_id") or "—"),
                value=round(p, 1),
                tone="alert" if p < 40 else ("warning" if p < 60 else "neutral"),
            )
        )
    return _card(
        "comparison_bar_chart",
        "Question difficulty (p_q)",
        BarData(orientation="horizontal", unit="%", bars=bars),
        subtitle=f"{item.get('exam_title') or ''} • {int(_num(item.get('submitted_count')))} papers".strip(" •"),
        meta=ArtifactMeta(
            source="snapshot",
            sample_n=int(_num(item.get("submitted_count"))) or None,
            caveat="p_q is the average share of each question's marks earned by the cohort.",
        ),
    )


def _branch_rubric(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    stats = item.get("criterion_stats") or []
    if not stats:
        return None
    bars = [
        BarItem(
            label=_short(row.get("criterion_name") or row.get("criterion_id"), 34),
            value=_num(row.get("failure_rate_pct")),
            tone="alert" if _num(row.get("failure_rate_pct")) >= 50 else "warning",
        )
        for row in stats[:6]
    ]
    if not bars:
        return None
    return _card(
        "comparison_bar_chart",
        "Rubric criterion failure rate (F_c)",
        BarData(orientation="horizontal", unit="%", bars=bars),
        subtitle=str(item.get("exam_title") or "") or None,
        meta=ArtifactMeta(source="snapshot", sample_n=int(_num(item.get("submitted_count"))) or None),
    )


def _branch_table(ctx: Dict[str, Any], q: str) -> Optional[Dict[str, Any]]:
    item = _item_analysis(ctx)
    wants_item = bool(re.search(r"difficulty|question|rubric|criterion|item", q)) and item.get("question_stats")
    if wants_item:
        n = int(_num(item.get("submitted_count")))
        include_d = n >= DQ_MIN_N
        columns = [TableColumn(key="question", label="Question")]
        columns.append(TableColumn(key="difficulty", label="Difficulty %", align="right"))
        if include_d:
            columns.append(TableColumn(key="discrimination", label="D_q", align="right"))
        columns.append(TableColumn(key="skip", label="Skip %", align="right"))
        rows = []
        for row in (item.get("question_stats") or [])[:12]:
            entry: Dict[str, Any] = {
                "question": str(row.get("question_id") or "—"),
                "difficulty": round(_num(row.get("difficulty_p")) * 100.0, 1),
                "skip": _num(row.get("skip_rate_pct")),
            }
            if include_d:
                d_val = row.get("discrimination_d")
                entry["discrimination"] = None if d_val is None else _num(d_val, 3)
            rows.append(entry)
        caveat = None
        if not include_d:
            caveat = f"Discrimination (D_q) hidden: fewer than {DQ_MIN_N} papers."
        elif n < DQ_LOW_CONFIDENCE_MAX:
            caveat = f"Low-confidence discrimination: only {n} papers (15–19 range)."
        return _card(
            "structured_data_table",
            "Gradescope-style item analysis",
            TableData(columns=columns, rows=rows, export_filename="item-analysis.csv"),
            subtitle=str(item.get("exam_title") or "") or None,
            meta=ArtifactMeta(source="snapshot", sample_n=n or None, caveat=caveat),
        )

    at_risk = (ctx.get("analytics") or {}).get("at_risk_students") or []
    if at_risk:
        shown = at_risk[:12]
        rows = [
            {
                "name": str(s.get("full_name") or "—"),
                "roll": str(s.get("roll_number") or "—"),
                "average": _pct_label(s.get("average_pct")),
                "why": str(s.get("reason") or "rolling average below 40%"),
                "parent": "Registered" if s.get("parent_registered") else "Not registered",
            }
            for s in shown
        ]
        hidden = len(at_risk) - len(shown)
        return _card(
            "structured_data_table",
            "At-risk student radar",
            TableData(
                columns=[
                    TableColumn(key="name", label="Student"),
                    TableColumn(key="roll", label="Roll"),
                    TableColumn(key="average", label="Average", align="right"),
                    TableColumn(key="why", label="Why"),
                    TableColumn(key="parent", label="Parent"),
                ],
                rows=rows,
                export_filename="at-risk-students.csv",
            ),
            subtitle="Rolling average below 40% or a 10-point drop across exams, in exam order",
            # sample_n is what the card actually shows, not the full flagged list.
            meta=ArtifactMeta(
                source="sql",
                sample_n=len(shown),
                caveat=(f"Showing {len(shown)} of {len(at_risk)} flagged students." if hidden > 0 else None),
            ),
        )
    return None


def _branch_kpi(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    analytics = ctx.get("analytics") or {}
    latest = analytics.get("latest_exam") or {}
    if not latest:
        return None
    items = [
        KpiItem(label="Latest mean", value=_pct_label(latest.get("mean_pct")), subtext=_short(latest.get("title"), 26)),
        KpiItem(label="Pass rate", value=_pct_label(latest.get("pass_pct")), tone="positive" if _num(latest.get("pass_pct")) >= 60 else "warning"),
        KpiItem(label="Papers graded", value=int(_num(latest.get("submitted_count")))),
        KpiItem(label="At risk", value=len(analytics.get("at_risk_students") or []), tone="alert" if analytics.get("at_risk_students") else "neutral"),
    ]
    return _card("kpi_summary_strip", "Branch snapshot", KpiData(items=items), subtitle=str(analytics.get("branch_id") or "") or None)


def _branch_brief(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    pii = (ctx.get("artifact_pii") or {}).get("matched_students") or []
    analytics = ctx.get("analytics") or {}
    if pii:
        student = pii[0]
        profile = (student.get("student_profile") or {}) if isinstance(student.get("student_profile"), dict) else {}
        recent = student.get("recent_published_submissions") or []
        snapshot = [
            f"{_short(s.get('exam_title'), 42)}: {_pct_label(s.get('percentage'))} ({_num(s.get('awarded_marks'))}/{_num(s.get('max_marks'))})"
            for s in recent[:4]
        ]
        sections = [
            BriefSection(heading="Performance snapshot", bullets=snapshot or ["No published results yet."]),
            BriefSection(
                heading="Talking points for the PTM",
                bullets=[
                    "Walk through the highest lost-mark question together.",
                    "Agree one revision habit before the next test.",
                ],
            ),
            BriefSection(
                heading="Follow-up",
                bullets=["Share the checked paper link (if not purged) and the revaluation window if open."],
            ),
        ]
        return _card(
            "printable_brief_card",
            "PTM student brief",
            BriefData(
                badge="PTM BRIEF",
                header_title=f"PTM brief — {student.get('name') or 'Student'}",
                header_meta=[m for m in (student.get("roll_number"), student.get("batch_name"), student.get("branch_name")) if m],
                sections=sections,
                footer_note="Student identifiers are attached server-side and never sent to the language model.",
            ),
        )

    latest = analytics.get("latest_exam") or {}
    if not latest:
        return None
    sections = [
        BriefSection(
            heading="Batch pulse",
            bullets=[
                f"Mean { _pct_label(latest.get('mean_pct')) } across {int(_num(latest.get('submitted_count')))} papers.",
                f"Pass rate {_pct_label(latest.get('pass_pct'))}.",
            ],
        ),
        BriefSection(
            heading="Watch list",
            bullets=[f"{s.get('full_name')} — {_pct_label(s.get('average_pct'))}" for s in (analytics.get("at_risk_students") or [])[:3]]
            or ["No at-risk students flagged."],
        ),
    ]
    return _card(
        "printable_brief_card",
        "Batch debrief",
        BriefData(badge="BATCH DEBRIEF", header_title="Batch debrief", header_meta=[str(latest.get("title") or "")], sections=sections),
    )


def _branch_actions(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    actions: List[ActionItem] = []
    item = _item_analysis(ctx)
    if item.get("exam_id"):
        actions.append(ActionItem(label="Open exam analytics", href=f"/analytics?exam={item['exam_id']}"))
    latest = (ctx.get("analytics") or {}).get("latest_exam") or {}
    if latest.get("exam_id"):
        actions.append(ActionItem(label="Review pending grading", href=f"/exams/{latest['exam_id']}"))
    if not actions:
        return None
    return _card("action_link_card", "Branch actions", ActionData(actions=actions[:3]))


def _branch_cards(
    ctx: Dict[str, Any], q: str, focus: Optional[str], exam_scoped_ok: bool = True
) -> Dict[str, Optional[Dict[str, Any]]]:
    item = _item_analysis(ctx)
    wants_rubric = bool(re.search(r"rubric|criterion|failure", q))
    wants_difficulty = bool(re.search(r"difficulty|discriminat|question|item", q))
    wants_bands = bool(re.search(r"band|distribution|spread|histogram", q))
    if wants_rubric and item.get("criterion_stats"):
        comparison = _branch_rubric(item)
    elif wants_difficulty and item.get("question_stats"):
        comparison = _branch_difficulty(item)
    elif wants_bands:
        comparison = _branch_bands(ctx)
    else:
        # A branch comparison is about its batches: one exam's score bands answered
        # "CET-1 vs CET-2" and "show that comparison as a graph" with the wrong scope.
        comparison = _branch_batch_comparison(ctx) or _branch_bands(ctx)
    # Exam-scoped cards all read the branch's latest-exam snapshot, so they are
    # withheld when the user's subject/exam filter cannot be honoured for it.
    return {
        "trend_line_chart": None,
        "comparison_bar_chart": comparison if exam_scoped_ok else None,
        "structured_data_table": _branch_table(ctx, q),
        "kpi_summary_strip": _branch_kpi(ctx) if exam_scoped_ok else None,
        "printable_brief_card": _branch_brief(ctx) if exam_scoped_ok else None,
        "action_link_card": _branch_actions(ctx),
    }


# ---------------------------------------------------------------------------
# INSTITUTE_DIRECTOR
# ---------------------------------------------------------------------------

def _director_branches(ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [b for b in ((ctx.get("analytics") or {}).get("branches") or []) if b.get("branch_name")]


def _director_comparison(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    branches = _director_branches(ctx)
    if len(branches) < 2:
        return None
    bars = [
        BarItem(
            label=_short(b.get("branch_name"), 22),
            value=_num(b.get("mean_pct")),
            tone="positive" if _num(b.get("mean_pct")) >= 60 else ("warning" if _num(b.get("mean_pct")) >= 40 else "alert"),
        )
        for b in branches[:10]
    ]
    return _card(
        "comparison_bar_chart",
        "Cross-branch overall averages",
        BarData(orientation="horizontal", unit="%", bars=bars),
        subtitle="Mean percentage per branch across published exams",
        meta=ArtifactMeta(source="snapshot"),
    )


def _director_table(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    branches = _director_branches(ctx)
    if not branches:
        return None
    rows = [
        {
            "branch": str(b.get("branch_name")),
            "exams": int(_num(b.get("exams_count"))),
            "mean": _num(b.get("mean_pct")),
            "pass": _num(b.get("pass_pct")),
            "value_add": _num(b.get("value_add_pct")),
        }
        for b in branches
    ]
    return _card(
        "structured_data_table",
        "Cross-branch KPI matrix",
        TableData(
            columns=[
                TableColumn(key="branch", label="Branch"),
                TableColumn(key="exams", label="Exams", align="right"),
                TableColumn(key="mean", label="Mean %", align="right"),
                TableColumn(key="pass", label="Pass %", align="right"),
                TableColumn(key="value_add", label="Value add (pp)", align="right"),
            ],
            rows=rows,
            export_filename="branch-kpi-matrix.csv",
        ),
        subtitle=f"{len(rows)} branches",
        meta=ArtifactMeta(source="snapshot"),
    )


def _director_kpi(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    branches = _director_branches(ctx)
    if not branches:
        return None
    mean = round(sum(_num(b.get("mean_pct")) for b in branches) / len(branches), 1)
    pass_pct = round(sum(_num(b.get("pass_pct")) for b in branches) / len(branches), 1)
    items = [
        KpiItem(label="Branches", value=len(branches)),
        KpiItem(label="Institute mean", value=_pct_label(mean), tone="positive" if mean >= 60 else "warning"),
        KpiItem(label="Institute pass", value=_pct_label(pass_pct), tone="positive" if pass_pct >= 60 else "warning"),
        KpiItem(label="Exams tracked", value=sum(int(_num(b.get("exams_count"))) for b in branches)),
    ]
    return _card("kpi_summary_strip", "Institute snapshot", KpiData(items=items), subtitle="Cross-branch rollup")


def _director_brief(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    branches = _director_branches(ctx)
    if not branches:
        return None
    ranked = sorted(branches, key=lambda b: _num(b.get("mean_pct")), reverse=True)
    sections = [
        BriefSection(
            heading="Institute pulse",
            bullets=[
                f"{b.get('branch_name')}: {_pct_label(b.get('mean_pct'))} mean, {_pct_label(b.get('pass_pct'))} pass."
                for b in ranked[:4]
            ],
        ),
        BriefSection(
            heading="Needs attention",
            bullets=[
                f"{b.get('branch_name')}: {_pct_label(b.get('mean_pct'))} mean across {int(_num(b.get('exams_count')))} exams."
                for b in reversed(ranked[-2:])
            ],
        ),
        BriefSection(
            heading="This week",
            bullets=["Review the lowest branch's item analysis and share one rubric fix with its manager."],
        ),
    ]
    return _card(
        "printable_brief_card",
        "Weekly executive brief",
        BriefData(
            badge="EXECUTIVE BRIEF",
            header_title="Weekly academic brief",
            header_meta=[f"{len(branches)} branches"],
            sections=sections,
            footer_note="Compiled from immutable exam analytics snapshots.",
        ),
    )


def _director_actions(ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    branches = _director_branches(ctx)
    if not branches:
        return None
    actions = [
        ActionItem(label=f"Open {_short(b.get('branch_name'), 24)} workspace", href=f"/analytics?branch={b.get('branch_id')}")
        for b in branches[:2]
    ]
    return _card("action_link_card", "Branch workspaces", ActionData(actions=actions))


def _director_cards(ctx: Dict[str, Any], q: str, focus: Optional[str]) -> Dict[str, Optional[Dict[str, Any]]]:
    return {
        "trend_line_chart": None,
        "comparison_bar_chart": _director_comparison(ctx),
        "structured_data_table": _director_table(ctx),
        "kpi_summary_strip": _director_kpi(ctx),
        "printable_brief_card": _director_brief(ctx),
        "action_link_card": _director_actions(ctx),
    }


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def _preferences(q: str) -> List[str]:
    prefs: List[str] = []
    if _BRIEF_RE.search(q):
        prefs += ["printable_brief_card", "kpi_summary_strip"]
    if _COMPARE_RE.search(q):
        prefs += ["comparison_bar_chart"]
    if _TABLE_RE.search(q):
        prefs += ["structured_data_table"]
    if _TREND_RE.search(q):
        prefs += ["trend_line_chart"]
    if _LINK_RE.search(q):
        prefs += ["action_link_card"]
    if _KPI_RE.search(q):
        prefs += ["kpi_summary_strip"]
    return prefs


def _select(available: Dict[str, Optional[Dict[str, Any]]], prefs: List[str]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for key in prefs:
        card = available.get(key)
        if not card or key in seen:
            continue
        if card.get("type") not in ARTIFACT_TYPES:
            continue
        try:
            _DATA_MODEL[card["type"]].model_validate(card.get("data") or {})
        except Exception:
            continue
        seen.add(key)
        out.append(card)
        if len(out) >= 3:
            break
    return out


def _filter_context_for_artifacts(
    ctx: Dict[str, Any],
    subject: Optional[str] = None,
    exam_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Filter submissions and the analytics trajectory by subject or exam_name.

    A filter that matches nothing is discarded rather than emptying the context,
    otherwise one fuzzy exam name would silently remove every card for the turn.
    """
    if not subject and not exam_name:
        return ctx
    filtered = dict(ctx)
    sub_kw = (subject or "").strip().lower()
    exam_kw = (exam_name or "").strip().lower()

    def _matches(item: Dict[str, Any]) -> bool:
        s = str(item.get("subject") or "").lower()
        t = str(item.get("exam_title") or item.get("title") or item.get("exam") or "").lower()
        if sub_kw and sub_kw not in s and sub_kw not in t:
            return False
        if exam_kw and exam_kw not in t and exam_kw not in s:
            return False
        return True

    def _keep(items: Any) -> Optional[List[Dict[str, Any]]]:
        if not isinstance(items, list) or not items:
            return None
        kept = [r for r in items if isinstance(r, dict) and _matches(r)]
        return kept or None

    subs = _keep(ctx.get("recent_published_submissions"))
    if subs:
        filtered["recent_published_submissions"] = subs

    # The trajectory lives under analytics, not at the top level; filtering only the
    # top-level key left charts and KPIs covering every subject.
    analytics = ctx.get("analytics")
    if isinstance(analytics, dict):
        traj = _keep(analytics.get("trajectory"))
        if traj:
            filtered["analytics"] = {**analytics, "trajectory": traj}

    top_traj = _keep(ctx.get("trajectory"))
    if top_traj:
        filtered["trajectory"] = top_traj
    return filtered


def _filter_is_verifiable(
    ctx: Dict[str, Any], subject: Optional[str] = None, exam_name: Optional[str] = None
) -> bool:
    """Can this subject/exam filter actually re-scope the exam-scoped cards?

    Live bug: "Maths ka score distribution" rendered the latest (Physics) exam's
    bands — card subtitle "3.8 Flash" — while the prose said "Maths", so the card
    contradicted itself. Branch aggregates come from one exam's snapshot; when the
    filter provably points at a different exam they are withheld rather than
    relabelled. Nothing to check against means no proof either way, so keep them.
    """
    needles = [n for n in ((subject or "").strip().lower(), (exam_name or "").strip().lower()) if n]
    if not needles:
        return True
    analytics = ctx.get("analytics") or {}
    title = str((analytics.get("latest_exam") or {}).get("title") or "").strip().lower()
    item_title = str((ctx.get("item_analysis") or {}).get("exam_title") or "").strip().lower()
    hay = " ".join(t for t in (title, item_title) if t)
    if any(n in hay for n in needles):
        return True
    rows = [
        r
        for r in (ctx.get("recent_published_submissions") or [])
        if isinstance(r, dict)
        and (not title or str(r.get("exam_title") or "").strip().lower() == title)
    ]
    if not rows:
        return True
    for row in rows:
        blob = f"{row.get('subject') or ''} {row.get('exam_title') or ''}".strip().lower()
        if any(n in blob for n in needles):
            return True
    return False


def build_artifacts(
    role: Optional[str],
    query: Optional[str],
    context_payload: Optional[Dict[str, Any]],
    focus: Optional[str] = None,
    requested_types: Optional[List[str]] = None,
    subject: Optional[str] = None,
    exam_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Build at most three verified cards for this turn (0 LLM tokens)."""
    ctx = context_payload or {}
    if not isinstance(ctx, dict) or ctx.get("error"):
        return []
    q = (query or "").strip().lower()
    if requested_types is None and (not q or not _academic_intent(q)):
        return []

    exam_scoped_ok = _filter_is_verifiable(ctx, subject=subject, exam_name=exam_name)
    ctx = _filter_context_for_artifacts(ctx, subject=subject, exam_name=exam_name)
    # The model's exam/subject pick doubles as the focus for question-level cards.
    focus = focus or exam_name or subject
    normalized_role = (role or "").upper()
    if normalized_role == "STUDENT":
        available = _student_cards(ctx, q, focus)
    elif normalized_role == "PARENT":
        available = _parent_cards(ctx, q, focus)
    elif normalized_role == "BRANCH_MANAGER":
        available = _branch_cards(ctx, q, focus, exam_scoped_ok)
    elif normalized_role == "INSTITUTE_DIRECTOR":
        available = _director_cards(ctx, q, focus)
    else:
        return []

    prefs = list(requested_types) if requested_types is not None else _preferences(q)
    # Guard against the classic student mismatch where a trend prompt accidentally
    # requests comparison_bar_chart (lost-marks autopsy) instead of trend_line_chart.
    if (
        normalized_role == "STUDENT"
        and "comparison_bar_chart" in prefs
        and "trend_line_chart" not in prefs
        and _TREND_RE.search(q)
        and not _STUDENT_AUTOPSY_RE.search(q)
        and not _STUDENT_EXAM_CMP_RE.search(q)
    ):
        prefs = ["trend_line_chart" if p == "comparison_bar_chart" else p for p in prefs]
    if _HOWTO_RE.search(q) or not _academic_intent(q):
        prefs = [p for p in prefs if p not in _HOWTO_BLOCKED]
    return _select(available, prefs)


def narrative_hint(artifacts: List[Dict[str, Any]]) -> str:
    """One-line output-token saver appended to the *end* of the user block."""
    if not artifacts:
        return ""
    titles = ", ".join(str(a.get("title") or "card") for a in artifacts[:3])
    has_fig = any(a.get("type") == "textbook_figure_card" for a in artifacts[:3])
    fig_note = " Reference any attached textbook diagram by its Fig label (e.g. 'See Fig X.Y below')." if has_fig else ""
    return (
        f"Attached verified UI cards: [{titles}]. Do NOT repeat table rows or chart values in Markdown; "
        f"explain the key takeaway in 3–5 concise lines referencing the cards.{fig_note}"
    )
