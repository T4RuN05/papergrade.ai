import uuid
from typing import Optional, Dict, Any, List
from fastapi import APIRouter, Depends

from backend.app.db.session import get_session, get_db
from backend.app.db.base import get_iso_now
from backend.app.db.models import ExperimentBenchmark
from backend.app.schemas import QuotaSettingsUpdateRequest, BenchmarkRecordRequest
from backend.app.services.usage_service import usage_service
from backend.app.services.auth import require_branch_manager, require_root_admin
from backend.app.services.authorization import (
    derive_effective_lifecycle,
    derive_window_is_open,
    verify_exam_tenancy,
)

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
        from backend.app.services.institute_settings_service import (
            assert_parent_portal_enabled,
        )

        assert_parent_portal_enabled(db, current_user)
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
        from backend.app.services.institute_settings_service import (
            assert_parent_portal_enabled,
        )

        assert_parent_portal_enabled(db, current_user)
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
            from backend.app.services.institute_settings_service import (
                assert_parent_portal_enabled,
            )

            assert_parent_portal_enabled(db, current_user)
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
        from backend.app.services.institute_settings_service import (
            assert_parent_portal_enabled,
        )

        assert_parent_portal_enabled(db, current_user)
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


# ---------------------------------------------------------------------------
# Root Admin Command Center (/overview) — Single Cached Aggregation Endpoint
# ---------------------------------------------------------------------------
import threading as _cc_threading
import time as _cc_time
from datetime import datetime as _cc_dt, timedelta as _cc_td, timezone as _cc_tz

_command_center_lock = _cc_threading.Lock()
_command_center_cache: Dict[tuple, tuple] = {}
_COMMAND_CENTER_TTL_SECONDS = 45.0


def _cc_parse_iso(raw: Optional[str]) -> Optional[_cc_dt]:
    if not raw or not isinstance(raw, str):
        return None
    val = raw.strip()
    if not val:
        return None
    try:
        if val.endswith("Z"):
            val = val[:-1] + "+00:00"
        parsed = _cc_dt.fromisoformat(val)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=_cc_tz.utc)
        return parsed.astimezone(_cc_tz.utc)
    except Exception:
        return None


def _cc_percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(idx)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = idx - lo
    return round(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac, 1)


@router.get("/admin/command-center")
def get_admin_command_center_endpoint(
    days: int = Query(30, ge=7, le=90),
    exclude_test: bool = Query(True),
    force: bool = Query(False),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if current_user.get("role") != "ROOT_ADMIN":
        raise HTTPException(status_code=403, detail="Root Admin access required")

    cache_key = (days, bool(exclude_test))
    now_mono = _cc_time.monotonic()
    if not force:
        with _command_center_lock:
            cached = _command_center_cache.get(cache_key)
            if cached is not None and (now_mono - cached[0]) < _COMMAND_CENTER_TTL_SECONDS:
                return cached[1]

    from sqlalchemy import func as sa_func
    from backend.app.config import settings
    from backend.app.db.models import (
        ApiUsageEvent,
        Batch as BatchModel,
        Branch as BranchModel,
        ChatMessage,
        ChatSession,
        EmailLog,
        GoogleStorageConnection,
        Institute as InstituteModel,
        ParentStudent,
        PasswordResetRequest,
        PushSubscription,
        RevaluationRequest,
        Submission as SubmissionModel,
        SubmissionWindow,
        TechnicalReport,
        UserSession,
    )

    now_utc = _cc_dt.now(_cc_tz.utc)
    range_start_dt = (now_utc - _cc_td(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    range_start_iso = range_start_dt.isoformat()
    seven_days_iso = (now_utc - _cc_td(days=7)).isoformat()
    thirty_days_iso = (now_utc - _cc_td(days=30)).isoformat()
    today_utc_prefix = now_utc.strftime("%Y-%m-%d")
    today_utc_iso = f"{today_utc_prefix}T00:00:00"
    in_48h_iso = (now_utc + _cc_td(hours=48)).isoformat()
    now_iso = now_utc.isoformat()

    day_keys = [(range_start_dt + _cc_td(days=i)).strftime("%Y-%m-%d") for i in range(days)]

    with get_session() as db:
        # 1. Resolve allowed institutes & branches
        inst_rows = db.execute(
            sa_select(InstituteModel.id, InstituteModel.name, InstituteModel.code)
            .where(InstituteModel.is_deleted == 0)
        ).all()
        inst_map: Dict[str, Dict[str, str]] = {}
        allowed_inst_ids: List[str] = []
        for row in inst_rows:
            is_test = (
                row.id == "inst_test_institute"
                or str(row.code or "").strip().upper() == "TEST"
                or str(row.name or "").strip().upper() == "TEST INSTITUTE"
            )
            if exclude_test and is_test:
                continue
            allowed_inst_ids.append(row.id)
            inst_map[row.id] = {"name": row.name or "Institute", "code": row.code or ""}

        branch_rows = []
        branch_map: Dict[str, Dict[str, str]] = {}
        allowed_branch_ids: List[str] = []
        if allowed_inst_ids:
            branch_rows = db.execute(
                sa_select(BranchModel.id, BranchModel.institute_id, BranchModel.name)
                .where(BranchModel.institute_id.in_(allowed_inst_ids))
                .order_by(BranchModel.name.asc())
            ).all()
            for br in branch_rows:
                allowed_branch_ids.append(br.id)
                branch_map[br.id] = {
                    "name": br.name or "Branch",
                    "institute_id": br.institute_id,
                    "institute_name": inst_map.get(br.institute_id, {}).get("name", "Institute"),
                }

        # 2. Load exams in scope
        exam_rows = []
        exam_map: Dict[str, Any] = {}
        allowed_exam_ids: List[str] = []
        if allowed_branch_ids:
            exam_rows = db.execute(
                sa_select(
                    ExamModel.id,
                    ExamModel.title,
                    ExamModel.subject,
                    ExamModel.institute_id,
                    ExamModel.branch_id,
                    ExamModel.total_marks,
                    ExamModel.lifecycle_status,
                    ExamModel.is_published,
                    ExamModel.retention_expires_at,
                    ExamModel.is_document_purged,
                    ExamModel.created_at,
                )
                .where(ExamModel.branch_id.in_(allowed_branch_ids))
                .order_by(ExamModel.created_at.desc())
            ).all()
            for ex in exam_rows:
                allowed_exam_ids.append(ex.id)
                exam_map[ex.id] = ex

        # 3. Load submissions in scope (project only scalar columns; never pull stage1 JSON!)
        sub_rows = []
        if allowed_exam_ids:
            sub_rows = db.execute(
                sa_select(
                    SubmissionModel.id,
                    SubmissionModel.exam_id,
                    SubmissionModel.batch_id,
                    SubmissionModel.student_id,
                    SubmissionModel.status,
                    SubmissionModel.submission_status,
                    SubmissionModel.publication_status,
                    SubmissionModel.percentage,
                    SubmissionModel.page_count,
                    SubmissionModel.file_size_bytes,
                    SubmissionModel.submitted_at,
                    SubmissionModel.graded_at,
                    SubmissionModel.retention_expires_at,
                    SubmissionModel.is_document_purged,
                    SubmissionModel.created_at,
                )
                .where(
                    SubmissionModel.exam_id.in_(allowed_exam_ids),
                    SubmissionModel.submission_status == "SUBMITTED",
                )
            ).all()

        # Aggregate pipeline funnel, throughput, turnaround, infra R2, and per-exam stats
        queued_count = 0
        processing_count = 0
        paused_quota_count = 0
        failed_count = 0
        needs_review_count = 0
        funnel_uploaded = 0
        funnel_queued_or_proc = 0
        funnel_needs_review = 0
        funnel_graded_unpub = 0
        funnel_published = 0
        funnel_failed_or_paused = 0
        unpublished_graded_subs = 0

        r2_active_pdfs = 0
        r2_purged_pdfs = 0
        r2_total_bytes = 0
        earliest_purge_dt: Optional[_cc_dt] = None
        earliest_purge_iso: Optional[str] = None

        daily_submitted: Dict[str, int] = {d: 0 for d in day_keys}
        daily_graded: Dict[str, int] = {d: 0 for d in day_keys}
        daily_published: Dict[str, int] = {d: 0 for d in day_keys}
        daily_pages: Dict[str, int] = {d: 0 for d in day_keys}
        daily_scores: Dict[str, List[float]] = {d: [] for d in day_keys}
        turnaround_minutes: List[float] = []
        total_submitted_range = 0
        total_graded_range = 0
        total_pages_range = 0

        exam_stats: Dict[str, Dict[str, Any]] = {}
        branch_scores: Dict[str, List[float]] = {}

        for sub in sub_rows:
            st = str(sub.status or "").upper()
            ex = exam_map.get(sub.exam_id)
            is_pub = bool(sub.publication_status == "PUBLISHED" or (ex and ex.is_published == 1))

            # Queue & funnel counts
            if st == "QUEUED":
                queued_count += 1
                funnel_queued_or_proc += 1
            elif st == "PROCESSING":
                processing_count += 1
                funnel_queued_or_proc += 1
            elif st == "PAUSED_QUOTA":
                paused_quota_count += 1
                funnel_failed_or_paused += 1
            elif st == "FAILED":
                failed_count += 1
                funnel_failed_or_paused += 1
            elif st == "NEEDS_REVIEW":
                needs_review_count += 1
                if is_pub:
                    funnel_published += 1
                else:
                    funnel_needs_review += 1
                    unpublished_graded_subs += 1
            elif st in ("COMPLETED", "GRADED", "REVIEWED"):
                if is_pub:
                    funnel_published += 1
                else:
                    funnel_graded_unpub += 1
                    unpublished_graded_subs += 1
            else:
                funnel_uploaded += 1

            # Per-exam rollups
            es = exam_stats.setdefault(
                sub.exam_id,
                {"submitted": 0, "graded": 0, "needs_review": 0, "failed": 0, "scores": []},
            )
            es["submitted"] += 1
            if st in ("COMPLETED", "GRADED", "REVIEWED", "NEEDS_REVIEW"):
                es["graded"] += 1
            if st == "NEEDS_REVIEW":
                es["needs_review"] += 1
            if st == "FAILED":
                es["failed"] += 1
            if is_pub and sub.percentage is not None:
                pct_val = float(sub.percentage)
                es["scores"].append(pct_val)
                if ex and ex.branch_id:
                    branch_scores.setdefault(ex.branch_id, []).append(pct_val)

            # Throughput & turnaround in range
            sub_ts_raw = sub.submitted_at or sub.created_at
            sub_day = str(sub_ts_raw or "")[:10]
            if sub_day in daily_submitted:
                daily_submitted[sub_day] += 1
                daily_pages[sub_day] += int(sub.page_count or 1)
                total_submitted_range += 1
                total_pages_range += int(sub.page_count or 1)
                if is_pub:
                    daily_published[sub_day] += 1
                    if sub.percentage is not None:
                        daily_scores[sub_day].append(float(sub.percentage))

            if sub.graded_at:
                g_day = str(sub.graded_at)[:10]
                if g_day in daily_graded:
                    daily_graded[g_day] += 1
                    total_graded_range += 1
                dt_sub = _cc_parse_iso(sub_ts_raw)
                dt_grd = _cc_parse_iso(sub.graded_at)
                if dt_sub and dt_grd and dt_grd >= dt_sub:
                    diff_min = (dt_grd - dt_sub).total_seconds() / 60.0
                    if diff_min <= 60 * 24 * 14:  # ignore anomalous >14d manual seeds
                        turnaround_minutes.append(diff_min)

            # R2 storage & retention health
            if sub.is_document_purged:
                r2_purged_pdfs += 1
            else:
                r2_active_pdfs += 1
                r2_total_bytes += int(sub.file_size_bytes or 0)
                if sub.retention_expires_at:
                    exp_dt = _cc_parse_iso(sub.retention_expires_at)
                    if exp_dt and (earliest_purge_dt is None or exp_dt < earliest_purge_dt):
                        earliest_purge_dt = exp_dt
                        earliest_purge_iso = sub.retention_expires_at

        # Also inspect exam retention dates
        for ex in exam_rows:
            if not ex.is_document_purged and ex.retention_expires_at:
                exp_dt = _cc_parse_iso(ex.retention_expires_at)
                if exp_dt and (earliest_purge_dt is None or exp_dt < earliest_purge_dt):
                    earliest_purge_dt = exp_dt
                    earliest_purge_iso = ex.retention_expires_at

        turnaround_minutes.sort()
        median_turnaround_min = _cc_percentile(turnaround_minutes, 50.0) if turnaround_minutes else 0.0

        throughput_series = [
            {
                "date": d,
                "submitted": daily_submitted[d],
                "graded": daily_graded[d],
                "published": daily_published[d],
                "pages": daily_pages[d],
                "avg_score_pct": (
                    round(sum(daily_scores[d]) / len(daily_scores[d]), 1)
                    if daily_scores[d]
                    else None
                ),
            }
            for d in day_keys
        ]

        # 4. Live submission windows (strictly exclude expired lazy-OPEN windows)
        open_window_exam_ids = set()
        live_windows = []
        if allowed_exam_ids:
            win_rows = db.execute(
                sa_select(
                    SubmissionWindow.id,
                    SubmissionWindow.exam_id,
                    SubmissionWindow.status,
                    SubmissionWindow.deadline_at,
                    SubmissionWindow.grace_deadline_at,
                )
                .where(
                    SubmissionWindow.exam_id.in_(allowed_exam_ids),
                    SubmissionWindow.status.in_(("OPEN", "GRACE")),
                )
                .order_by(SubmissionWindow.opened_at.desc())
            ).all()
            for w in win_rows:
                if not derive_window_is_open(w.status, w.deadline_at, w.grace_deadline_at, now_utc):
                    continue
                open_window_exam_ids.add(w.exam_id)
                ex = exam_map.get(w.exam_id)
                br_info = branch_map.get(ex.branch_id, {}) if ex else {}
                live_windows.append({
                    "window_id": w.id,
                    "exam_id": w.exam_id,
                    "exam_title": ex.title if ex else "Exam",
                    "branch_name": br_info.get("name", ""),
                    "deadline_at": w.deadline_at,
                })

        # 5. Revaluations, tech reports, password resets
        open_revals_count = 0
        oldest_reval_at: Optional[str] = None
        resolved_revals_30d = 0
        if allowed_exam_ids:
            rev_rows = db.execute(
                sa_select(RevaluationRequest.status, RevaluationRequest.requested_at, RevaluationRequest.resolved_at)
                .where(RevaluationRequest.exam_id.in_(allowed_exam_ids))
            ).all()
            for rv in rev_rows:
                rst = str(rv.status or "").upper()
                if rst in ("SUBMITTED", "UNDER_REVIEW", "IN_REVIEW", "PENDING"):
                    open_revals_count += 1
                    if rv.requested_at and (oldest_reval_at is None or str(rv.requested_at) < oldest_reval_at):
                        oldest_reval_at = str(rv.requested_at)
                elif rst in ("RESOLVED", "CLOSED", "COMPLETED"):
                    if rv.resolved_at and str(rv.resolved_at) >= thirty_days_iso:
                        resolved_revals_30d += 1

        open_tech_reports = 0
        if allowed_inst_ids:
            open_tech_reports = (
                db.scalar(
                    sa_select(sa_func.count(TechnicalReport.id)).where(
                        TechnicalReport.status.in_(["OPEN", "IN_PROGRESS"]),
                        TechnicalReport.institute_id.in_(allowed_inst_ids),
                    )
                )
                or 0
            )

        pending_password_resets = 0
        if allowed_branch_ids:
            pending_password_resets = (
                db.scalar(
                    sa_select(sa_func.count(PasswordResetRequest.id)).where(
                        PasswordResetRequest.status == "PENDING",
                        PasswordResetRequest.branch_id.in_(allowed_branch_ids),
                    )
                )
                or 0
            )

        # 6. Ready-to-publish exams count & exams_board
        ready_to_publish_exams = 0
        exams_board = []
        for ex in exam_rows:
            es = exam_stats.get(ex.id, {"submitted": 0, "graded": 0, "needs_review": 0, "failed": 0, "scores": []})
            is_pub = bool(ex.is_published == 1)
            if (
                not is_pub
                and es["submitted"] > 0
                and es["graded"] == es["submitted"]
                and es["failed"] == 0
            ):
                ready_to_publish_exams += 1
            br_info = branch_map.get(ex.branch_id, {})
            exams_board.append({
                "id": ex.id,
                "title": ex.title,
                "subject": ex.subject,
                "institute_id": ex.institute_id,
                "institute_name": br_info.get("institute_name") or inst_map.get(ex.institute_id, {}).get("name", "Institute"),
                "branch_id": ex.branch_id,
                "branch_name": br_info.get("name", "Branch"),
                "created_at": ex.created_at,
                "lifecycle_status": derive_effective_lifecycle(
                    raw_lifecycle=ex.lifecycle_status,
                    is_published=is_pub,
                    window_is_open=(ex.id in open_window_exam_ids),
                ),
                "is_published": is_pub,
                "total_marks": float(ex.total_marks or 0),
                "submitted_count": es["submitted"],
                "graded_count": es["graded"],
                "needs_review_count": es["needs_review"],
                "failed_count": es["failed"],
                "avg_score_pct": round(sum(es["scores"]) / len(es["scores"]), 1) if es["scores"] else None,
                "has_open_window": ex.id in open_window_exam_ids,
            })

        # 7. AI Engine Health (from api_usage_events in range)
        api_query = sa_select(
            ApiUsageEvent.success,
            ApiUsageEvent.duration_ms,
            ApiUsageEvent.total_tokens,
            ApiUsageEvent.estimated_cost_usd,
        ).where(
            ApiUsageEvent.timestamp >= range_start_iso,
            ApiUsageEvent.is_mock == 0,
        )
        if exclude_test and allowed_exam_ids:
            api_query = api_query.where(
                (ApiUsageEvent.exam_id.in_(allowed_exam_ids)) | (ApiUsageEvent.exam_id.is_(None))
            )
        api_rows = db.execute(api_query).all()
        ai_total_calls = len(api_rows)
        ai_ok = sum(1 for r in api_rows if int(r.success or 0) == 1)
        ai_durations = sorted(float(r.duration_ms or 0) for r in api_rows if r.duration_ms is not None)
        ai_tokens = sum(int(r.total_tokens or 0) for r in api_rows)
        ai_cost = round(sum(float(r.estimated_cost_usd or 0.0) for r in api_rows), 4)
        ai_health = {
            "total_calls": ai_total_calls,
            "success_rate_pct": round((ai_ok / ai_total_calls) * 100.0, 1) if ai_total_calls > 0 else 100.0,
            "p50_ms": int(round(_cc_percentile(ai_durations, 50.0))),
            "p95_ms": int(round(_cc_percentile(ai_durations, 95.0))),
            "total_tokens": ai_tokens,
            "estimated_cost_usd": ai_cost,
        }

        # 8. Branch & Batch Adoption Matrix + Rolling Auth Session Health
        branch_matrix = []
        sessions_healthy = 0
        sessions_expiring_48h = 0
        if allowed_branch_ids:
            batch_rows = db.execute(
                sa_select(BatchModel.id, BatchModel.branch_id, BatchModel.name)
                .where(BatchModel.branch_id.in_(allowed_branch_ids))
                .order_by(BatchModel.name.asc())
            ).all()
            batch_ids = [b.id for b in batch_rows]
            stu_rows = []
            if batch_ids:
                stu_rows = db.execute(
                    sa_select(
                        StudentModel.id,
                        StudentModel.batch_id,
                        StudentModel.user_id,
                        StudentModel.account_claimed,
                    )
                    .where(StudentModel.batch_id.in_(batch_ids))
                ).all()

            all_stu_ids = [st.id for st in stu_rows]
            all_stu_uids = [st.user_id for st in stu_rows if st.user_id]

            parent_active_stu_ids = set()
            if all_stu_ids:
                parent_active_stu_ids = {
                    r[0]
                    for r in db.execute(
                        sa_select(ParentStudent.student_id)
                        .where(ParentStudent.student_id.in_(all_stu_ids), ParentStudent.is_active == 1)
                    ).all()
                }

            drive_uids = set()
            push_uids = set()
            active_7d_uids = set()
            if all_stu_uids:
                drive_uids = {
                    r[0]
                    for r in db.execute(
                        sa_select(GoogleStorageConnection.user_id)
                        .where(
                            GoogleStorageConnection.user_id.in_(all_stu_uids),
                            GoogleStorageConnection.is_active == 1,
                        )
                    ).all()
                }
                push_uids = {
                    r[0]
                    for r in db.execute(
                        sa_select(PushSubscription.user_id)
                        .where(PushSubscription.user_id.in_(all_stu_uids))
                    ).all()
                }
                sess_rows = db.execute(
                    sa_select(
                        UserSession.user_id,
                        UserSession.last_active_at,
                        UserSession.expires_at,
                    )
                    .where(
                        UserSession.user_id.in_(all_stu_uids),
                        UserSession.is_revoked == 0,
                        UserSession.expires_at >= now_iso,
                    )
                ).all()
                best_exp_by_user: Dict[str, str] = {}
                for sr in sess_rows:
                    if sr.last_active_at and str(sr.last_active_at) >= seven_days_iso:
                        active_7d_uids.add(sr.user_id)
                    if sr.expires_at:
                        prev_exp = best_exp_by_user.get(sr.user_id)
                        if prev_exp is None or str(sr.expires_at) > prev_exp:
                            best_exp_by_user[sr.user_id] = str(sr.expires_at)
                for _uid, exp_str in best_exp_by_user.items():
                    if exp_str < in_48h_iso:
                        sessions_expiring_48h += 1
                    else:
                        sessions_healthy += 1

            stus_by_batch: Dict[str, List[Any]] = {}
            for st in stu_rows:
                stus_by_batch.setdefault(st.batch_id, []).append(st)

            batches_by_branch: Dict[str, List[Any]] = {}
            for b in batch_rows:
                batches_by_branch.setdefault(b.branch_id, []).append(b)

            for br in branch_rows:
                br_batches = []
                br_total = 0
                br_claimed = 0
                br_parents = 0
                br_drive = 0
                br_push = 0
                br_active_7d = 0
                for b in batches_by_branch.get(br.id, []):
                    bst = stus_by_batch.get(b.id, [])
                    bt = len(bst)
                    bc = sum(1 for x in bst if x.account_claimed)
                    bp = sum(1 for x in bst if x.id in parent_active_stu_ids)
                    bd = sum(1 for x in bst if x.user_id and x.user_id in drive_uids)
                    bpu = sum(1 for x in bst if x.user_id and x.user_id in push_uids)
                    ba7 = sum(1 for x in bst if x.user_id and x.user_id in active_7d_uids)
                    br_total += bt
                    br_claimed += bc
                    br_parents += bp
                    br_drive += bd
                    br_push += bpu
                    br_active_7d += ba7
                    br_batches.append({
                        "batch_id": b.id,
                        "batch_name": b.name,
                        "total_students": bt,
                        "claimed_students": bc,
                        "parents_active": bp,
                        "drive_connected": bd,
                        "push_devices": bpu,
                        "active_7d": ba7,
                    })
                scores = branch_scores.get(br.id, [])
                branch_matrix.append({
                    "institute_id": br.institute_id,
                    "institute_name": inst_map.get(br.institute_id, {}).get("name", "Institute"),
                    "branch_id": br.id,
                    "branch_name": br.name,
                    "total_students": br_total,
                    "claimed_students": br_claimed,
                    "parents_active": br_parents,
                    "drive_connected": br_drive,
                    "push_devices": br_push,
                    "active_7d": br_active_7d,
                    "avg_score_pct": round(sum(scores) / len(scores), 1) if scores else None,
                    "batches": br_batches,
                })

        # 9. Mark AI Engagement (from chat_messages joined to chat_sessions)
        cm_query = (
            sa_select(
                ChatMessage.created_at,
                ChatMessage.user_id,
                ChatMessage.sender,
                ChatMessage.artifacts_json,
            )
            .join(ChatSession, ChatMessage.session_id == ChatSession.id)
            .where(ChatMessage.created_at >= range_start_iso)
        )
        if exclude_test and allowed_inst_ids:
            cm_query = cm_query.where(ChatSession.institute_id.in_(allowed_inst_ids))
        cm_rows = db.execute(cm_query).all()
        daily_chat_msgs: Dict[str, int] = {d: 0 for d in day_keys}
        daily_chat_users: Dict[str, set] = {d: set() for d in day_keys}
        all_chat_users = set()
        total_chat_messages = 0
        artifacts_count = 0
        for cm in cm_rows:
            day = str(cm.created_at or "")[:10]
            if str(cm.sender or "").upper() == "USER":
                total_chat_messages += 1
                if cm.user_id:
                    all_chat_users.add(cm.user_id)
                if day in daily_chat_msgs:
                    daily_chat_msgs[day] += 1
                    if cm.user_id:
                        daily_chat_users[day].add(cm.user_id)
            elif cm.artifacts_json and str(cm.artifacts_json).strip() not in ("", "[]", "null", "{}"):
                artifacts_count += 1

        mark_ai = {
            "daily_series": [
                {
                    "date": d,
                    "messages": daily_chat_msgs[d],
                    "unique_users": len(daily_chat_users[d]),
                }
                for d in day_keys
            ],
            "total_messages": total_chat_messages,
            "unique_students": len(all_chat_users),
            "artifacts_count": artifacts_count,
        }

        # 10. Brevo email quota (today UTC + 7d reliability)
        brevo_sent_today = (
            db.scalar(
                sa_select(sa_func.count(EmailLog.id)).where(
                    EmailLog.created_at >= today_utc_iso,
                    EmailLog.status == "SENT",
                )
            )
            or 0
        )
        brevo_sent_7d = (
            db.scalar(
                sa_select(sa_func.count(EmailLog.id)).where(
                    EmailLog.created_at >= seven_days_iso,
                    EmailLog.status == "SENT",
                )
            )
            or 0
        )
        brevo_failed_7d = (
            db.scalar(
                sa_select(sa_func.count(EmailLog.id)).where(
                    EmailLog.created_at >= seven_days_iso,
                    EmailLog.status == "FAILED",
                )
            )
            or 0
        )

    active_jobs_count = queued_count + processing_count + paused_quota_count
    if processing_count > 0 or queued_count > 0:
        worker_state = "ACTIVE"
    elif paused_quota_count > 0:
        worker_state = "PAUSED_QUOTA"
    else:
        worker_state = "DORMANT"

    result = {
        "meta": {
            "generated_at": now_iso,
            "days": days,
            "exclude_test": bool(exclude_test),
            "active_model": settings.GEMINI_MODEL,
            "gemini_configured": bool(settings.is_gemini_configured),
            "active_api_keys": len(settings.configured_api_keys),
            "worker_state": worker_state,
            "active_jobs_count": active_jobs_count,
        },
        "triage": {
            "queued_count": queued_count,
            "processing_count": processing_count,
            "paused_quota_count": paused_quota_count,
            "failed_count": failed_count,
            "needs_review_count": needs_review_count,
            "open_revals_count": open_revals_count,
            "oldest_reval_at": oldest_reval_at,
            "resolved_revals_30d": resolved_revals_30d,
            "ready_to_publish_exams": ready_to_publish_exams,
            "unpublished_graded_subs": unpublished_graded_subs,
            "live_windows": live_windows,
            "open_tech_reports": open_tech_reports,
            "pending_password_resets": pending_password_resets,
        },
        "throughput": {
            "daily_series": throughput_series,
            "total_submitted": total_submitted_range,
            "total_graded": total_graded_range,
            "total_pages": total_pages_range,
            "median_turnaround_min": median_turnaround_min,
        },
        "pipeline_funnel": {
            "uploaded": funnel_uploaded,
            "queued_or_processing": funnel_queued_or_proc,
            "needs_review": funnel_needs_review,
            "graded_unpublished": funnel_graded_unpub,
            "published": funnel_published,
            "failed_or_paused": funnel_failed_or_paused,
        },
        "ai_health": ai_health,
        "branch_matrix": branch_matrix,
        "mark_ai": mark_ai,
        "infra_health": {
            "r2_active_pdfs": r2_active_pdfs,
            "r2_purged_pdfs": r2_purged_pdfs,
            "r2_total_bytes": r2_total_bytes,
            "next_purge_at": earliest_purge_iso,
            "brevo_sent_today": brevo_sent_today,
            "brevo_quota_limit": 280,
            "brevo_failed_7d": brevo_failed_7d,
            "brevo_sent_7d": brevo_sent_7d,
            "sessions_healthy": sessions_healthy,
            "sessions_expiring_48h": sessions_expiring_48h,
        },
        "exams_board": exams_board[:50],
    }

    with _command_center_lock:
        _command_center_cache[cache_key] = (now_mono, result)
    return result

