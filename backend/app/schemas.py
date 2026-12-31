from typing import List, Optional, Dict, Any, Literal
from pydantic import BaseModel, Field, field_validator, model_validator


VertexBatchModelLiteral = Literal["gemini-3.8-flash", "gemini-3-flash-preview"]


class EvaluationModeUpdateRequest(BaseModel):
    evaluation_mode: Literal["REALTIME", "VERTEX_BATCH"]


class RealtimeEngineUpdateRequest(BaseModel):
    realtime_engine: Literal["GEMINI_POOL", "AI_GATEWAY_QWEN"]


class VertexBatchModelUpdateRequest(BaseModel):
    vertex_batch_model: VertexBatchModelLiteral


class ReevaluateSubmissionsRequest(BaseModel):
    scope: Literal["selected", "all", "stale_rubric"] = "selected"
    submission_ids: Optional[List[str]] = None
    evaluation_mode: Literal["REALTIME", "VERTEX_BATCH"]
    realtime_engine: Optional[Literal["GEMINI_POOL", "AI_GATEWAY_QWEN"]] = "GEMINI_POOL"
    vertex_batch_model: Optional[VertexBatchModelLiteral] = None
    preserve_manual_overrides: bool = False


# ====================================================================
# Rubric Extraction Schemas (Gemini Structured Output)
# ====================================================================

class RubricCriterion(BaseModel):
    criterion_id: str = Field(description="Unique identifier for criterion, e.g. C1, C2")
    description: str = Field(description="Rubric condition or step, e.g. 'Stated correct formula'")
    marks: float = Field(ge=0.0, description="Marks assigned to this criterion")

class ExamSection(BaseModel):
    section_id: str = Field(description="Section identifier, e.g. 'Section A', 'Section B'")
    title: str = Field(default="", description="Section title or description, e.g. 'Short Answer Questions'")
    instructions: Optional[str] = Field(None, description="e.g. 'Attempt any 3 out of 4 questions'")
    total_questions: int = Field(default=0, description="Total questions available in this section")
    attempt_limit: Optional[int] = Field(None, description="Max questions counted toward total. None means all compulsory.")
    max_marks: float = Field(default=0.0, description="Total maximum marks possible from this section")
    question_ids: List[str] = Field(default_factory=list, description="Question identifiers belonging to this section")

class RubricQuestion(BaseModel):
    question_id: str = Field(description="Main question identifier, e.g. Q1, Q2")
    subquestion_id: Optional[str] = Field(None, description="Subquestion if applicable, e.g. a, b, 1(a)")
    section_id: Optional[str] = Field(None, description="Section ID if this question belongs to a section")
    question_text: str = Field(default="", description="Text of the question")
    max_marks: float = Field(default=0.0, ge=0.0, description="Maximum marks for this question")
    official_answer: str = Field(default="", description="Official model answer or solution key")
    accepted_alternatives: List[str] = Field(default_factory=list, description="Accepted alternative methods/answers")
    criteria: List[RubricCriterion] = Field(default_factory=list, description="List of grading criteria breakdown")
    numerical_tolerances: Optional[str] = Field(None, description="Numerical margin of error, units required, or tolerances")
    grading_notes: Optional[str] = Field(None, description="General guidelines or instructions for graders")

class ExamRubricExtractionResult(BaseModel):
    exam_title: str = Field(default="Examination", description="Title or header of the exam")
    subject: str = Field(default="General", description="Subject name")
    total_marks: float = Field(ge=0.0, description="Total maximum marks for the exam")
    sections: List[ExamSection] = Field(default_factory=list, description="Exam sections with optional attempt limits")
    questions: List[RubricQuestion] = Field(description="List of all questions with rubrics")

    @property
    def total_exam_marks(self) -> float:
        return self.total_marks

# ====================================================================
# Student Grading Schemas (Gemini Structured Output)
# ====================================================================

class AnswerRegionItem(BaseModel):
    page_number: int = Field(ge=1, description="1-indexed page number where the answer is written")
    x: float = Field(ge=0.0, le=1.0, description="Normalized X coordinate of top-left corner (0.0 to 1.0)")
    y: float = Field(ge=0.0, le=1.0, description="Normalized Y coordinate of top-left corner (0.0 to 1.0)")
    width: float = Field(ge=0.0, le=1.0, description="Normalized width (0.0 to 1.0)")
    height: float = Field(ge=0.0, le=1.0, description="Normalized height (0.0 to 1.0)")

    @model_validator(mode="after")
    def clamp_and_validate(self):
        # Ensure bounding box does not exceed page bounds
        if self.x + self.width > 1.01:
            self.width = max(0.01, 1.0 - self.x)
        if self.y + self.height > 1.01:
            self.height = max(0.01, 1.0 - self.y)
        return self

class CriterionScoreItem(BaseModel):
    criterion_id: str
    description: str
    max_marks: float = Field(ge=0.0)
    # CRITICAL: `evidence` MUST precede `awarded_marks` so the model audits before scoring!
    evidence: str = Field(
        default="",
        description=(
            "Strict 4-part format: "
            "(1) Full credit: 'PASS | QUOTE: \"<exact verbatim substring from extracted_student_answer>\"' "
            "(2) Partial credit (units mismatch/minor flaw with correct formula): 'PARTIAL: <short flaw> | QUOTE: \"<exact verbatim substring>\"' "
            "(3) Zero credit: 'FAIL: <short flaw> | QUOTE: \"<exact verbatim substring>\"' "
            "(4) Omitted: 'MISSING'"
        ),
    )
    awarded_marks: float = Field(
        ge=0.0,
        description="Discrete 0.5 increments. MUST be 0.0 if evidence starts with 'FAIL:' or 'MISSING'.",
    )

class GradedAnswerItem(BaseModel):
    question_id: str = Field(description="Question identifier corresponding to approved rubric, e.g. Q1")
    subquestion_id: Optional[str] = Field(None, description="Subquestion if applicable, e.g. a, b")
    section_id: Optional[str] = Field(None, description="Section ID if question belongs to a section")
    is_extra_attempt: bool = Field(default=False, description="True if answer is an extra attempt beyond the section limit")
    page_number: int = Field(default=1, ge=1, description="Primary page number for this answer")
    is_missing: bool = Field(default=False, description="True if student did not attempt or answer cannot be found")
    extracted_student_answer: str = Field(
        default="",
        description="Literal character-for-character transcription of physical ink (including 4-field [DIAGRAM: ...] blocks for sketches). Stop where ink ends; never autocorrect or solve.",
    )
    regions: List[AnswerRegionItem] = Field(default_factory=list, description="Normalized [0,1] bounding boxes enclosing this answer")
    max_marks: float = Field(ge=0.0, description="Max marks configured for this question")
    # CRITICAL: `criterion_scores` and `grading_rationale` MUST precede `awarded_marks`!
    criterion_scores: List[CriterionScoreItem] = Field(default_factory=list)
    grading_rationale: str = Field(description="Concise 1-2 sentence audit summary of criteria met vs missed")
    awarded_marks: float = Field(ge=0.0, description="Sum of awarded_marks from criterion_scores, clamped to max_marks")
    transcription_uncertainty: float = Field(default=0.0, ge=0.0, le=1.0)
    grading_uncertainty: float = Field(default=0.0, ge=0.0, le=1.0)
    needs_review: bool = Field(default=False)
    review_reason: Optional[str] = Field(None)

class StudentGradingExtractionResult(BaseModel):
    submission_identifier: Optional[str] = Field(None, description="Identifier of the paper")
    student_name_detected: Optional[str] = Field(None, description="Student name if visible on page header")
    roll_number_detected: Optional[str] = Field(None, description="Roll number if visible on page header")
    answers: List[GradedAnswerItem] = Field(description="Evaluated answers for all rubric questions")


class CompactAnswerRegion(BaseModel):
    p: int = Field(ge=1, description="1-indexed PDF page")
    box_2d: List[int] = Field(
        description="Native Gemini bounding box [ymin, xmin, ymax, xmax] as integers in [0, 1000]"
    )


class CompactCriterionScore(BaseModel):
    i: str = Field(description="Criterion ID from the approved rubric")
    e: str = Field(
        description=(
            "Evidence: PASS | QUOTE: \"...\", PARTIAL: flaw | QUOTE: \"...\", "
            "FAIL: flaw | QUOTE: \"...\", or MISSING"
        )
    )
    m: float = Field(ge=0.0, description="Marks awarded for this criterion")


class CompactGradedAnswer(BaseModel):
    q: str = Field(description="Question ID from the approved rubric")
    s: Optional[str] = Field(
        default=None,
        description="Sub-question ID from the approved rubric (verbatim); omit when the entry has none",
    )
    p: int = Field(default=1, ge=1, description="Primary 1-indexed PDF page")
    t: str = Field(description="Verbatim transcription of the student's physical ink")
    b: List[CompactAnswerRegion] = Field(description="Answer regions, one per page containing the answer")
    c: List[CompactCriterionScore] = Field(description="Criterion evidence and marks")
    m: float = Field(ge=0.0, description="Total marks awarded for this answer")
    g: str = Field(description="Concise grading rationale")
    u: float = Field(default=0.0, ge=0.0, le=1.0, description="Transcription uncertainty")
    v: float = Field(default=0.0, ge=0.0, le=1.0, description="Grading uncertainty")
    n: bool = Field(default=False, description="Whether this answer needs human review")
    w: Optional[str] = Field(default=None, description="Reason for human review")
    x: bool = Field(default=False, description="Whether the answer is missing")
    k: bool = Field(default=False, description="Whether this answer is an extra attempt")

    @model_validator(mode="before")
    @classmethod
    def _normalise_unattempted(cls, values: Any) -> Any:
        """Fill the required compact fields on an unattempted entry.

        The gateway model routinely returns blank rubric entries as
        ``{'q': 'Q8', 'x': true}`` and omits t/b/c/m/g, which fails validation and
        kills the whole paper. An entry flagged missing carries no marks by
        definition, so default those fields instead of rejecting the response.
        """
        if not isinstance(values, dict) or not values.get("x"):
            return values
        normalised = dict(values)
        if normalised.get("t") is None:
            normalised["t"] = ""
        if normalised.get("b") is None:
            normalised["b"] = []
        if normalised.get("m") is None:
            normalised["m"] = 0.0
        if normalised.get("g") is None:
            normalised["g"] = ""
        criteria = normalised.get("c")
        if criteria is None:
            normalised["c"] = []
        elif isinstance(criteria, list):
            normalised["c"] = [
                {**item, "m": 0.0} if isinstance(item, dict) and item.get("m") is None else item
                for item in criteria
            ]
        return normalised


class CompactStudentGradingResult(BaseModel):
    sn: Optional[str] = Field(default=None, description="Detected student name")
    rn: Optional[str] = Field(default=None, description="Detected roll number")
    a: List[CompactGradedAnswer] = Field(description="Graded answers")


class QwenCompactAnswerRegion(BaseModel):
    p: int = Field(ge=1, description="1-indexed PDF page")
    x1: int = Field(ge=0, le=1000, description="Left edge in [0, 1000]")
    y1: int = Field(ge=0, le=1000, description="Top edge in [0, 1000]")
    x2: int = Field(ge=0, le=1000, description="Right edge in [0, 1000]")
    y2: int = Field(ge=0, le=1000, description="Bottom edge in [0, 1000]")


class QwenCompactGradedAnswer(CompactGradedAnswer):
    b: List[QwenCompactAnswerRegion] = Field(
        description="Answer regions with integer [0, 1000] corner coordinates"
    )


class QwenCompactStudentGradingResult(BaseModel):
    sn: Optional[str] = Field(default=None, description="Detected student name")
    rn: Optional[str] = Field(default=None, description="Detected roll number")
    a: List[QwenCompactGradedAnswer] = Field(description="Graded answers")


class PageOrientationItem(BaseModel):
    page: int = Field(ge=1, description="1-indexed image number in input order")
    choice: Literal["A", "B", "C"] = Field(
        description="Panel letter showing upright, right-side-up handwriting: A (original), B (90 CW), or C (270 CW)"
    )


class LandscapeOrientationResult(BaseModel):
    pages: List[PageOrientationItem] = Field(description="Detected orientation correction per landscape page")


# ====================================================================
# API Request & Response Schemas
# ====================================================================

class RubricApproveRequest(BaseModel):
    rubric_data: ExamRubricExtractionResult

class SingleAnswerReevaluateRequest(BaseModel):
    teacher_prompt: Optional[str] = Field(default="", description="Teacher guidance or correction instructions")
    region_id: Optional[str] = Field(default=None, description="Specific bounding box region ID if multiple exist")

class ReevaluatedCriterionScore(BaseModel):
    criterion_id: str
    evidence: str = Field(
        default="",
        description="Evidence quote or reason: PASS | QUOTE: \"...\", PARTIAL: ... | QUOTE: \"...\", FAIL: ... | QUOTE: \"...\", or MISSING"
    )
    awarded_marks: float = Field(ge=0.0, description="Awarded marks in 0.5 increments for this criterion")

class SingleAnswerReevaluationResult(BaseModel):
    refined_student_text: str = Field(description="Corrected/clarified transcription of student handwriting in the cropped region")
    criteria_scores: List[ReevaluatedCriterionScore] = Field(description="Updated criteria scores and evidence for this question")
    total_awarded_marks: float = Field(ge=0.0, description="Total awarded marks for this question")
    updated_rationale: str = Field(
        description=(
            "General academic explanation of why these marks were awarded, written from scratch "
            "and independent of any teacher request: what the student did and which criteria it satisfies"
        )
    )
    guidance_explanation: str = Field(
        description=(
            "How the teacher's guidance/correction request was interpreted and what it changed "
            "(e.g. handwriting re-read, a criterion moved from PARTIAL to PASS). Empty when no "
            "teacher guidance was supplied. Never part of updated_rationale."
        )
    )
    adjustment_summary: str = Field(description="One-sentence concise summary of the re-evaluation adjustment")

class ManualEditAnswerRequest(BaseModel):
    awarded_marks: Optional[float] = None
    extracted_text: Optional[str] = None
    grading_rationale: Optional[str] = None
    revaluation_note: Optional[str] = None
    question_id: Optional[str] = None
    subquestion_id: Optional[str] = None
    needs_review: Optional[bool] = None
    reason: str = Field(default="Teacher manual correction")
    criterion_scores: Optional[List[CriterionScoreItem]] = None

class ManualEditRegionRequest(BaseModel):
    page_number: int
    x: float
    y: float
    width: float
    height: float
    reason: str = Field(default="Teacher adjusted bounding box")
    answer_id: Optional[str] = None

class QuotaSettingsUpdateRequest(BaseModel):
    rpm_limit: int = Field(gt=0)
    tpm_limit: int = Field(gt=0)
    rpd_limit: int = Field(gt=0)

class BenchmarkRecordRequest(BaseModel):
    submission_id: str
    exam_id: str
    ground_truth_marks: float
    ground_truth_answers_json: Optional[str] = None
    transcription_accepted: bool = True
    mapping_correct: bool = True
    box_accepted: bool = True
    marks_matched: bool = True
    explanation_sufficient: bool = True
    manual_intervention_required: bool = False
    notes: Optional[str] = None
