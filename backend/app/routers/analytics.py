import uuid
from typing import Optional, Dict, Any
from fastapi import APIRouter, Depends

from backend.app.db.session import get_session, get_db
from backend.app.db.base import get_iso_now
from backend.app.db.models import ExperimentBenchmark
from backend.app.schemas import QuotaSettingsUpdateRequest, BenchmarkRecordRequest
from backend.app.services.usage_service import usage_service
from backend.app.services.auth import require_branch_manager, require_root_admin
from backend.app.services.authorization import verify_exam_tenancy

router = APIRouter(tags=["Analytics & Feasibility"])


@router.get("/usage")
@router.get("/telemetry")
def get_usage(
    exam_id: Optional[str] = None,
    batch_id: Optional[str] = None,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    if exam_id:
        with get_session() as db:
            verify_exam_tenancy(exam_id, current_user, db)
    elif current_user.get("role") != "ROOT_ADMIN":
        # Scope unfiltered tenant metrics cleanly instead of exposing global GCP/platform totals
        metrics = usage_service.get_usage_metrics(exam_id=exam_id, batch_id=batch_id)
        if isinstance(metrics, dict):
            metrics = {k: v for k, v in metrics.items() if k not in ("gcp_paid_keys", "key_health", "raw_keys", "api_keys")}
        return metrics

    metrics = usage_service.get_usage_metrics(exam_id=exam_id, batch_id=batch_id)
    if current_user.get("role") != "ROOT_ADMIN" and isinstance(metrics, dict):
        metrics = {k: v for k, v in metrics.items() if k not in ("gcp_paid_keys", "key_health", "raw_keys", "api_keys")}
    return metrics


@router.get("/chat")
def get_chat_analytics(
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db=Depends(get_db),
):
    """Root-admin chat telemetry: volume, roles, modes. Never returns message content."""
    from sqlalchemy import func, select
    from backend.app.db.models import ApiUsageEvent, ChatMessage, ChatSession

    chat_purposes = ("KB_EMBED_QUERY", "STUDENT_CHAT", "PARENT_CHAT", "STAFF_CHAT", "ROOT_ADMIN_CHAT")
    role_rows = db.execute(
        select(ChatSession.role, func.count(ChatSession.id)).group_by(ChatSession.role)
    ).all()
    usage_rows = db.execute(
        select(
            ApiUsageEvent.request_purpose,
            func.count(ApiUsageEvent.id),
            func.coalesce(func.sum(ApiUsageEvent.input_tokens), 0),
            func.coalesce(func.sum(ApiUsageEvent.output_tokens), 0),
            func.coalesce(func.sum(ApiUsageEvent.estimated_cost_usd), 0.0),
        )
        .where(ApiUsageEvent.request_purpose.in_(chat_purposes))
        .group_by(ApiUsageEvent.request_purpose)
    ).all()
    total_sessions = int(db.scalar(select(func.count(ChatSession.id))) or 0)
    total_messages = int(db.scalar(select(func.count(ChatMessage.id))) or 0)
    breakdown = [
        {
            "purpose": purpose,
            "calls": int(calls),
            "input_tokens": int(inp),
            "output_tokens": int(out),
            "cost_usd": round(float(cost), 6),
        }
        for purpose, calls, inp, out, cost in usage_rows
    ]
    total_usd = round(sum(row["cost_usd"] for row in breakdown), 6)
    return {
        "sessions": {"total": total_sessions, "by_role": {r: int(c) for r, c in role_rows}},
        "messages": {"total": total_messages},
        "pricing_version": "2027-01-01",
        "usd_to_inr": 85.0,
        "total_cost_usd": total_usd,
        "total_cost_inr": round(total_usd * 85.0, 4),
        "breakdown": breakdown,
    }


@router.post("/quota")
@router.post("/quota-settings")
def update_quota_settings(
    req: QuotaSettingsUpdateRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin)
):
    return usage_service.update_quota_settings(req)


@router.post("/test-gcp-paid")
def test_gcp_paid(
    test_all: bool = False,
    current_user: Dict[str, Any] = Depends(require_root_admin)
):
    """
    Executes a test ping through the Google Cloud Paid Vertex AI engine,
    logging the response, token count, duration, or exact error code to telemetry.
    """
    from backend.app.gemini.client import gemini_client
    return gemini_client.test_gcp_paid_connection(test_all=test_all)


@router.post("/benchmark")
def record_benchmark(
    req: BenchmarkRecordRequest,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    """
    Records human teacher verification for an evaluated paper to compute
    transcription, mapping, localization, and grading agreement metrics via ORM.
    """
    with get_session() as db:
        verify_exam_tenancy(req.exam_id, current_user, db)
        bench_id = str(uuid.uuid4())
        now = get_iso_now()

        benchmark = ExperimentBenchmark(
            id=bench_id,
            exam_id=req.exam_id,
            submission_id=req.submission_id,
            ground_truth_marks=req.ground_truth_marks,
            ground_truth_answers_json=req.ground_truth_answers_json,
            transcription_accepted=1 if req.transcription_accepted else 0,
            mapping_correct=1 if req.mapping_correct else 0,
            box_accepted=1 if req.box_accepted else 0,
            marks_matched=1 if req.marks_matched else 0,
            explanation_sufficient=1 if req.explanation_sufficient else 0,
            manual_intervention_required=1 if req.manual_intervention_required else 0,
            notes=req.notes,
            created_at=now,
        )
        db.add(benchmark)
        db.commit()

    return {"id": bench_id, "message": "Benchmark record saved successfully."}


@router.get("/benchmarks/{exam_id}")
def get_exam_benchmarks(
    exam_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    from sqlalchemy import select
    with get_session() as db:
        verify_exam_tenancy(exam_id, current_user, db)
        records = db.scalars(
            select(ExperimentBenchmark)
            .where(ExperimentBenchmark.exam_id == exam_id)
            .order_by(ExperimentBenchmark.created_at.desc())
        ).all()
        db.expunge_all()

    if not records:
        return {
            "sample_size": 0,
            "transcription_accuracy_pct": 0.0,
            "question_mapping_accuracy_pct": 0.0,
            "localization_acceptance_pct": 0.0,
            "exact_score_agreement_pct": 0.0,
            "explanation_sufficiency_pct": 0.0,
            "manual_intervention_rate_pct": 0.0,
            "records": []
        }

    total = len(records)
    transcription_acc = sum(r.transcription_accepted for r in records) / total * 100.0
    mapping_acc = sum(r.mapping_correct for r in records) / total * 100.0
    box_acc = sum(r.box_accepted for r in records) / total * 100.0
    marks_agree = sum(r.marks_matched for r in records) / total * 100.0
    exp_suff = sum(r.explanation_sufficient for r in records) / total * 100.0
    manual_interv = sum(r.manual_intervention_required for r in records) / total * 100.0

    return {
        "sample_size": total,
        "transcription_accuracy_pct": round(transcription_acc, 1),
        "question_mapping_accuracy_pct": round(mapping_acc, 1),
        "localization_acceptance_pct": round(box_acc, 1),
        "exact_score_agreement_pct": round(marks_agree, 1),
        "explanation_sufficiency_pct": round(exp_suff, 1),
        "manual_intervention_rate_pct": round(manual_interv, 1),
        "records": [
            {
                "id": r.id,
                "exam_id": r.exam_id,
                "submission_id": r.submission_id,
                "ground_truth_marks": r.ground_truth_marks,
                "transcription_accepted": r.transcription_accepted,
                "mapping_correct": r.mapping_correct,
                "box_accepted": r.box_accepted,
                "marks_matched": r.marks_matched,
                "explanation_sufficient": r.explanation_sufficient,
                "manual_intervention_required": r.manual_intervention_required,
                "notes": r.notes,
                "created_at": r.created_at,
            }
            for r in records
        ]
    }


# ---------------------------------------------------------------------------
# Multi-Role Academic Analytics & Cached AI Overview (Layers 1 & 2)
# ---------------------------------------------------------------------------
from fastapi import HTTPException, Query
from sqlalchemy import select as sa_select
from backend.app.db.session import get_session
from backend.app.db.models import Exam as ExamModel, Student as StudentModel
from backend.app.services import analytics_service
from backend.app.services.auth import get_current_user


def _resolve_staff_student_access(db, current_user: Dict[str, Any], student_id: str):
    from backend.app.db.models import Batch as BatchModel, Branch as BranchModel

    role = current_user.get("role")
    if role not in ("BRANCH_MANAGER", "INSTITUTE_DIRECTOR", "ROOT_ADMIN"):
        raise HTTPException(status_code=403, detail="Staff access required")

    stu = db.scalar(sa_select(StudentModel).where(StudentModel.id == student_id))
    if not stu:
        raise HTTPException(status_code=404, detail="Student not found")

    batch = db.scalar(sa_select(BatchModel).where(BatchModel.id == stu.batch_id))
    if not batch:
        raise HTTPException(status_code=404, detail="Student batch not found")

    branch = db.scalar(sa_select(BranchModel).where(BranchModel.id == batch.branch_id))
    if not branch:
        raise HTTPException(status_code=404, detail="Student branch not found")

    if role == "BRANCH_MANAGER" and batch.branch_id != current_user.get("branch_id"):
        raise HTTPException(status_code=403, detail="Cannot access student from another branch")
    if role == "INSTITUTE_DIRECTOR" and branch.institute_id != current_user.get("institute_id"):
        raise HTTPException(status_code=403, detail="Cannot access student from another institute")

    return stu, batch, branch


@router.get("/staff/student/{student_id}")
def get_staff_student_analytics_endpoint(
    student_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    with get_session() as db:
        stu, _batch, _branch = _resolve_staff_student_access(db, current_user, student_id)
        return {
            "analytics": analytics_service.get_student_analytics(db, stu.id),
            "topics": analytics_service.get_student_topic_revision(db, stu.id),
        }


@router.get("/staff/student/{student_id}/autopsy")
def get_staff_student_autopsy_endpoint(
    student_id: str,
    bucket: str = Query(...),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    with get_session() as db:
        stu, _batch, _branch = _resolve_staff_student_access(db, current_user, student_id)
        return analytics_service.get_student_autopsy_items(db, stu.id, bucket)


@router.get("/student")
def get_student_analytics_endpoint(
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if current_user.get("role") != "STUDENT":
        raise HTTPException(status_code=403, detail="Student access required")
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    with get_session() as db:
        stu = db.scalar(sa_select(StudentModel).where(StudentModel.user_id == uid))
        if not stu:
            raise HTTPException(status_code=404, detail="Student profile not found")
        return analytics_service.get_student_analytics(db, stu.id)


@router.get("/student/autopsy")
def get_student_autopsy_endpoint(
    bucket: str = Query(...),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if current_user.get("role") != "STUDENT":
        raise HTTPException(status_code=403, detail="Student access required")
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    with get_session() as db:
        stu = db.scalar(sa_select(StudentModel).where(StudentModel.user_id == uid))
        if not stu:
            raise HTTPException(status_code=404, detail="Student profile not found")
        return analytics_service.get_student_autopsy_items(db, stu.id, bucket)


@router.get("/parent")
def get_parent_analytics_endpoint(
    student_id: str = Query(...),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if current_user.get("role") != "PARENT":
        raise HTTPException(status_code=403, detail="Parent access required")
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    with get_session() as db:
        try:
            return analytics_service.get_parent_analytics(db, uid, student_id)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))


@router.get("/parent/autopsy")
def get_parent_autopsy_endpoint(
    student_id: str = Query(...),
    bucket: str = Query(...),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if current_user.get("role") != "PARENT":
        raise HTTPException(status_code=403, detail="Parent access required")
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    with get_session() as db:
        from backend.app.db.models import ParentStudent
        link = db.scalar(
            sa_select(ParentStudent)
            .where(ParentStudent.parent_user_id == uid)
            .where(ParentStudent.student_id == student_id)
            .where(ParentStudent.is_active == 1)
        )
        if not link:
            raise HTTPException(status_code=403, detail="Parent not linked to this student")
        return analytics_service.get_student_autopsy_items(db, student_id, bucket)


@router.get("/branch")
def get_branch_analytics_endpoint(
    branch_id: Optional[str] = Query(None),
    batch_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    role = current_user.get("role")
    if role not in ("BRANCH_MANAGER", "INSTITUTE_DIRECTOR", "ROOT_ADMIN"):
        raise HTTPException(status_code=403, detail="Staff access required")
    target_branch = branch_id or current_user.get("branch_id")
    if role == "BRANCH_MANAGER" and branch_id and branch_id != current_user.get("branch_id"):
        raise HTTPException(status_code=403, detail="Cannot access another branch")
    institute_id = current_user.get("institute_id")
    with get_session() as db:
        from backend.app.db.models import Branch as BranchModel
        if not target_branch:
            q = sa_select(BranchModel)
            if institute_id:
                q = q.where(BranchModel.institute_id == institute_id)
            first_br = db.scalar(q.limit(1))
            target_branch = first_br.id if first_br else None
        if not target_branch:
            raise HTTPException(status_code=400, detail="branch_id is required")
        if not institute_id:
            br = db.scalar(sa_select(BranchModel).where(BranchModel.id == target_branch))
            institute_id = br.institute_id if br else ""
        return analytics_service.get_branch_analytics(db, institute_id, target_branch, batch_id=batch_id)


@router.get("/exam/{exam_id}/item-analysis")
def get_exam_item_analysis_endpoint(
    exam_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    role = current_user.get("role")
    if role not in ("BRANCH_MANAGER", "INSTITUTE_DIRECTOR", "ROOT_ADMIN"):
        raise HTTPException(status_code=403, detail="Staff access required")
    with get_session() as db:
        ex = db.scalar(sa_select(ExamModel).where(ExamModel.id == exam_id))
        if not ex:
            raise HTTPException(status_code=404, detail="Exam not found")
        if role == "BRANCH_MANAGER" and ex.branch_id != current_user.get("branch_id"):
            raise HTTPException(status_code=403, detail="Cannot access another branch's exam")
        if role == "INSTITUTE_DIRECTOR" and ex.institute_id != current_user.get("institute_id"):
            raise HTTPException(status_code=403, detail="Cannot access another institute's exam")
        res = analytics_service.get_exam_item_analysis(db, exam_id)
        db.commit()
        return res


@router.get("/executive")
def get_executive_analytics_endpoint(
    institute_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    role = current_user.get("role")
    if role not in ("INSTITUTE_DIRECTOR", "ROOT_ADMIN"):
        raise HTTPException(status_code=403, detail="Director or Root Admin access required")
    inst_id = institute_id or current_user.get("institute_id")
    if role == "INSTITUTE_DIRECTOR" and not inst_id:
        raise HTTPException(status_code=400, detail="institute_id is required")
    with get_session() as db:
        res = analytics_service.get_executive_analytics(db, inst_id)
        db.commit()
        return res


@router.get("/ai-overview")
def get_ai_overview_endpoint(
    scope_type: str = Query(...),
    scope_id: str = Query(...),
    exam_id: Optional[str] = Query(None),
    lang: str = Query("en"),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    role = current_user.get("role")
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    with get_session() as db:
        inst_id = current_user.get("institute_id") or ""
        if role == "STUDENT":
            from backend.app.db.models import Batch as BatchModel, Branch as BranchModel
            scope_type = "STUDENT_EXAM"
            stu = db.scalar(sa_select(StudentModel).where(StudentModel.user_id == uid))
            if not stu:
                raise HTTPException(status_code=404, detail="Student profile not found")
            payload = analytics_service.get_student_analytics(db, stu.id)
            if isinstance(payload, dict):
                payload["student_name"] = stu.full_name
                payload.pop("data_hash", None)
                try:
                    topic_rev = analytics_service.get_student_topic_revision(db, stu.id)
                    payload["topic_revision_radar"] = [
                        {
                            "subject": t.get("subject"),
                            "chapter_name": t.get("chapter_name"),
                            "subtopic": t.get("subtopic"),
                            "mastery_pct": t.get("mastery_pct"),
                            "marks_lost": t.get("marks_lost"),
                            "dominant_mistake": t.get("dominant_mistake"),
                            "priority_tag": t.get("priority_tag"),
                            "textbook_pages": t.get("textbook_pages"),
                        }
                        for t in (topic_rev.get("topics") or [])[:5]
                    ]
                    payload["topic_mastery_radar"] = [
                        {
                            "subject": t.get("subject"),
                            "chapter_name": t.get("chapter_name"),
                            "mastery_pct": t.get("mastery_pct"),
                            "priority_tag": t.get("priority_tag"),
                        }
                        for t in (topic_rev.get("mastered_topics") or [])[:4]
                    ]
                except Exception:
                    pass
            if not inst_id and stu.batch_id:
                inst_id = db.scalar(
                    sa_select(BranchModel.institute_id)
                    .join(BatchModel, BatchModel.branch_id == BranchModel.id)
                    .where(BatchModel.id == stu.batch_id)
                ) or ""
            scope_id = stu.id
        elif role == "PARENT":
            from backend.app.db.models import Batch as BatchModel, Branch as BranchModel
            scope_type = "PARENT_EXAM"
            try:
                payload = analytics_service.get_parent_analytics(db, uid, scope_id)
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc))
            stu = db.scalar(sa_select(StudentModel).where(StudentModel.id == scope_id))
            if stu and isinstance(payload, dict):
                payload["student_name"] = stu.full_name
                payload.pop("data_hash", None)
                try:
                    topic_rev = analytics_service.get_student_topic_revision(db, stu.id)
                    payload["topic_revision_radar"] = [
                        {
                            "subject": t.get("subject"),
                            "chapter_name": t.get("chapter_name"),
                            "subtopic": t.get("subtopic"),
                            "mastery_pct": t.get("mastery_pct"),
                            "marks_lost": t.get("marks_lost"),
                            "dominant_mistake": t.get("dominant_mistake"),
                            "priority_tag": t.get("priority_tag"),
                            "textbook_pages": t.get("textbook_pages"),
                        }
                        for t in (topic_rev.get("topics") or [])[:5]
                    ]
                    payload["topic_mastery_radar"] = [
                        {
                            "subject": t.get("subject"),
                            "chapter_name": t.get("chapter_name"),
                            "mastery_pct": t.get("mastery_pct"),
                            "priority_tag": t.get("priority_tag"),
                        }
                        for t in (topic_rev.get("mastered_topics") or [])[:4]
                    ]
                except Exception:
                    pass
            if not inst_id and stu and stu.batch_id:
                inst_id = db.scalar(
                    sa_select(BranchModel.institute_id)
                    .join(BatchModel, BatchModel.branch_id == BranchModel.id)
                    .where(BatchModel.id == stu.batch_id)
                ) or ""
        elif role in ("BRANCH_MANAGER", "INSTITUTE_DIRECTOR", "ROOT_ADMIN"):
            if scope_type == "STUDENT_EXAM":
                stu, _batch, branch = _resolve_staff_student_access(db, current_user, scope_id)
                inst_id = branch.institute_id or inst_id
                scope_id = stu.id
                payload = analytics_service.get_student_analytics(db, stu.id)
                if isinstance(payload, dict):
                    payload["student_name"] = stu.full_name
                    payload.pop("data_hash", None)
                    try:
                        topic_rev = analytics_service.get_student_topic_revision(db, stu.id)
                        payload["topic_revision_radar"] = [
                            {
                                "subject": t.get("subject"),
                                "chapter_name": t.get("chapter_name"),
                                "subtopic": t.get("subtopic"),
                                "mastery_pct": t.get("mastery_pct"),
                                "marks_lost": t.get("marks_lost"),
                                "dominant_mistake": t.get("dominant_mistake"),
                                "priority_tag": t.get("priority_tag"),
                                "textbook_pages": t.get("textbook_pages"),
                            }
                            for t in (topic_rev.get("topics") or [])[:5]
                        ]
                        payload["topic_mastery_radar"] = [
                            {
                                "subject": t.get("subject"),
                                "chapter_name": t.get("chapter_name"),
                                "mastery_pct": t.get("mastery_pct"),
                                "priority_tag": t.get("priority_tag"),
                            }
                            for t in (topic_rev.get("mastered_topics") or [])[:4]
                        ]
                    except Exception:
                        pass
            elif scope_type == "INSTITUTE_WEEKLY":
                if role not in ("INSTITUTE_DIRECTOR", "ROOT_ADMIN"):
                    raise HTTPException(status_code=403, detail="Director access required")
                exec_inst = current_user.get("institute_id") if role != "ROOT_ADMIN" else None
                payload = analytics_service.get_executive_analytics(db, exec_inst, include_weak_topics=True)
                inst_id = exec_inst or inst_id or "all"
                if isinstance(payload, dict):
                    try:
                        exec_topics = analytics_service.get_executive_topic_matrix(db, exec_inst)
                        payload["executive_topic_radar"] = [
                            {
                                "subject": t.get("subject"),
                                "chapter_name": t.get("chapter_name"),
                                "scope": t.get("scope"),
                                "dominant_mistake": t.get("dominant_mistake"),
                                "total_marks_lost": t.get("total_marks_lost"),
                                "branch_breakdown": t.get("branches") or t.get("branch_breakdown"),
                            }
                            for t in (exec_topics.get("topics") or [])[:6]
                        ]
                        payload["executive_mastery_radar"] = [
                            {
                                "subject": t.get("subject"),
                                "chapter_name": t.get("chapter_name"),
                                "overall_mastery_pct": t.get("overall_mastery_pct"),
                            }
                            for t in (exec_topics.get("mastered_topics") or [])[:4]
                        ]
                    except Exception:
                        pass
            else:
                target_branch = scope_id or current_user.get("branch_id") or ""
                if not inst_id and target_branch:
                    from backend.app.db.models import Branch as BranchModel
                    br_obj = db.scalar(sa_select(BranchModel).where(BranchModel.id == target_branch))
                    if br_obj and br_obj.institute_id:
                        inst_id = br_obj.institute_id
                payload = analytics_service.get_branch_analytics(db, inst_id, target_branch, include_weak_topics=True)
                if isinstance(payload, dict):
                    try:
                        cohort = analytics_service.get_cohort_topic_attention(
                            db, inst_id, branch_id=target_branch or None
                        )
                        payload["cohort_topic_radar"] = [
                            {
                                "subject": t.get("subject"),
                                "chapter_name": t.get("chapter_name"),
                                "subtopic": t.get("subtopic"),
                                "students_struggling": t.get("students_struggling"),
                                "students_tested": t.get("students_tested"),
                                "struggling_pct": t.get("struggling_pct"),
                                "avg_mastery_pct": t.get("avg_mastery_pct"),
                                "total_marks_lost": t.get("total_marks_lost"),
                                "recommended_action": t.get("recommended_action"),
                            }
                            for t in (cohort.get("topics") or [])[:6]
                        ]
                        payload["cohort_mastery_radar"] = [
                            {
                                "subject": t.get("subject"),
                                "chapter_name": t.get("chapter_name"),
                                "avg_mastery_pct": t.get("avg_mastery_pct"),
                                "students_mastered": t.get("students_mastered"),
                                "students_tested": t.get("students_tested"),
                            }
                            for t in (cohort.get("mastered_topics") or [])[:4]
                        ]
                    except Exception:
                        pass
        else:
            raise HTTPException(status_code=403, detail="Unauthorized role")

    return analytics_service.get_or_generate_ai_overview(
        None,
        institute_id=inst_id,
        scope_type=scope_type,
        scope_id=scope_id,
        exam_id=exam_id,
        lang=lang,
        payload=payload,
    )


# ---------------------------------------------------------------------------
# Topics to Revise & Cohort Topic-Attention Endpoints (Stage 2)
# ---------------------------------------------------------------------------
from pydantic import BaseModel


class ExamTopicOverrideRequest(BaseModel):
    chapter_name: str
    subtopic: str = ""
    book_title: Optional[str] = None
    textbook_pages: Optional[str] = None


@router.get("/student/topics")
def get_student_topics_endpoint(
    exam_id: Optional[str] = Query(None),
    subject: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if current_user.get("role") != "STUDENT":
        raise HTTPException(status_code=403, detail="Student access required")
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    with get_session() as db:
        stu = db.scalar(sa_select(StudentModel).where(StudentModel.user_id == uid))
        if not stu:
            raise HTTPException(status_code=404, detail="Student profile not found")
        return analytics_service.get_student_topic_revision(db, stu.id, exam_id=exam_id, subject=subject)


@router.get("/parent/topics")
def get_parent_topics_endpoint(
    student_id: str = Query(...),
    exam_id: Optional[str] = Query(None),
    subject: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if current_user.get("role") != "PARENT":
        raise HTTPException(status_code=403, detail="Parent access required")
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    with get_session() as db:
        from backend.app.db.models import ParentStudent
        link = db.scalar(
            sa_select(ParentStudent)
            .where(ParentStudent.parent_user_id == uid)
            .where(ParentStudent.student_id == student_id)
            .where(ParentStudent.is_active == 1)
        )
        if not link:
            raise HTTPException(status_code=403, detail="Parent not linked to this student")
        return analytics_service.get_student_topic_revision(db, student_id, exam_id=exam_id, subject=subject)


def _resolve_staff_branch_and_inst(db, current_user: Dict[str, Any], branch_id: Optional[str]) -> tuple[str, str]:
    from backend.app.db.models import Branch as BranchModel
    role = current_user.get("role")
    target_branch = branch_id or current_user.get("branch_id")
    if role == "BRANCH_MANAGER" and branch_id and branch_id != current_user.get("branch_id"):
        raise HTTPException(status_code=403, detail="Cannot access another branch")
    institute_id = current_user.get("institute_id")
    if not target_branch:
        q = sa_select(BranchModel)
        if institute_id:
            q = q.where(BranchModel.institute_id == institute_id)
        first_br = db.scalar(q.limit(1))
        target_branch = first_br.id if first_br else ""
    if not target_branch:
        raise HTTPException(status_code=400, detail="branch_id is required")
    if not institute_id:
        br = db.scalar(sa_select(BranchModel).where(BranchModel.id == target_branch))
        institute_id = br.institute_id if br else ""
    return institute_id or "", target_branch


@router.get("/branch/topics")
def get_branch_topics_endpoint(
    branch_id: Optional[str] = Query(None),
    batch_id: Optional[str] = Query(None),
    subject: Optional[str] = Query(None),
    exam_id: Optional[str] = Query(None),
    mistake_type: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if current_user.get("role") not in ("BRANCH_MANAGER", "INSTITUTE_DIRECTOR", "ROOT_ADMIN"):
        raise HTTPException(status_code=403, detail="Staff access required")
    with get_session() as db:
        inst_id, target_br = _resolve_staff_branch_and_inst(db, current_user, branch_id)
        return analytics_service.get_cohort_topic_attention(
            db,
            institute_id=inst_id,
            branch_id=target_br,
            batch_id=batch_id,
            subject=subject,
            exam_id=exam_id,
            mistake_type=mistake_type,
        )


@router.get("/branch/topics/students")
def get_branch_topic_students_endpoint(
    chapter_name: str = Query(...),
    subtopic: Optional[str] = Query(None),
    subject: Optional[str] = Query(None),
    branch_id: Optional[str] = Query(None),
    batch_id: Optional[str] = Query(None),
    exam_id: Optional[str] = Query(None),
    mode: str = Query("attention"),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if current_user.get("role") not in ("BRANCH_MANAGER", "INSTITUTE_DIRECTOR", "ROOT_ADMIN"):
        raise HTTPException(status_code=403, detail="Staff access required")
    with get_session() as db:
        if branch_id or current_user.get("role") == "BRANCH_MANAGER":
            inst_id, target_br = _resolve_staff_branch_and_inst(db, current_user, branch_id)
        else:
            inst_id = current_user.get("institute_id") or None
            target_br = None
        return analytics_service.get_cohort_topic_students(
            db,
            institute_id=inst_id,
            chapter_name=chapter_name,
            subtopic=subtopic,
            subject=subject,
            branch_id=target_br,
            batch_id=batch_id,
            exam_id=exam_id,
            mode=mode,
        )


@router.get("/executive/topics")
def get_executive_topics_endpoint(
    institute_id: Optional[str] = Query(None),
    subject: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    role = current_user.get("role")
    if role not in ("INSTITUTE_DIRECTOR", "ROOT_ADMIN"):
        raise HTTPException(status_code=403, detail="Director or Root Admin access required")
    inst_id = institute_id if role == "ROOT_ADMIN" else current_user.get("institute_id")
    if role == "INSTITUTE_DIRECTOR" and not inst_id:
        raise HTTPException(status_code=400, detail="institute_id is required")
    with get_session() as db:
        return analytics_service.get_executive_topic_matrix(db, institute_id=inst_id, subject=subject)


@router.patch("/exam/{exam_id}/topics/{question_id:path}")
def override_exam_topic_endpoint(
    exam_id: str,
    question_id: str,
    req: ExamTopicOverrideRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    role = current_user.get("role")
    if role not in ("BRANCH_MANAGER", "INSTITUTE_DIRECTOR", "ROOT_ADMIN"):
        raise HTTPException(status_code=403, detail="Staff access required")
    with get_session() as db:
        ex = db.scalar(sa_select(ExamModel).where(ExamModel.id == exam_id))
        if not ex:
            raise HTTPException(status_code=404, detail="Exam not found")
        if role == "BRANCH_MANAGER" and ex.branch_id != current_user.get("branch_id"):
            raise HTTPException(status_code=403, detail="Cannot edit another branch's exam")
        if role == "INSTITUTE_DIRECTOR" and ex.institute_id != current_user.get("institute_id"):
            raise HTTPException(status_code=403, detail="Cannot edit another institute's exam")
        from backend.app.services.topic_tagging_service import update_exam_question_topic
        row = update_exam_question_topic(
            db,
            exam_id=exam_id,
            question_id=question_id,
            chapter_name=req.chapter_name,
            subtopic=req.subtopic,
            book_title=req.book_title,
            textbook_pages=req.textbook_pages,
        )
        db.commit()
        return {
            "exam_id": exam_id,
            "question_id": row.question_id,
            "chapter_name": row.chapter_name,
            "subtopic": row.subtopic,
            "book_title": row.book_title,
            "textbook_pages": row.textbook_pages,
            "source": row.source,
        }

