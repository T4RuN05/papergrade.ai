import json
from typing import Optional, Dict, Any
from sqlalchemy import select, func, or_
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.services.batch_pilot import vertex_batch_allowed_for_institute
from backend.app.db.session import get_session
from backend.app.db.models import (
    Exam,
    ExamBatch,
    Batch,
    Branch,
    Institute,
    RubricVersion,
    Submission,
)


class ExamService:
    @staticmethod
    def get_exam(exam_id: str) -> Optional[Dict[str, Any]]:
        with get_session() as session:
            stmt = (
                select(
                    Exam,
                    Branch.name.label("branch_name"),
                    Branch.code.label("branch_code"),
                    Branch.city.label("branch_city"),
                    Branch.institute_id.label("branch_inst_id"),
                    Institute.name.label("inst_name"),
                    Institute.code.label("inst_code"),
                )
                .outerjoin(Branch, Exam.branch_id == Branch.id)
                .outerjoin(Institute, Exam.institute_id == Institute.id)
                .where(Exam.id == exam_id)
            )
            res = session.execute(stmt).first()
            if not res:
                return None

            exam, b_name, b_code, b_city, b_inst_id, i_name, i_code = res

            eff_inst_id = exam.institute_id or b_inst_id
            inst_name = i_name
            inst_code = i_code
            if not inst_name and eff_inst_id:
                inst_obj = session.scalar(select(Institute).where(Institute.id == eff_inst_id))
                if inst_obj:
                    inst_name = inst_obj.name
                    inst_code = inst_obj.code

            from backend.app.services.institute_settings_service import get_institute_settings

            inst_cfg = get_institute_settings(eff_inst_id, db=session)
            exam_dict = {
                "id": exam.id,
                "institute_id": eff_inst_id,
                "institute_name": inst_name,
                "institute_code": inst_code,
                "branch_id": exam.branch_id,
                "branch_name": b_name,
                "branch_code": b_code,
                "branch_city": b_city,
                "title": exam.title,
                "subject": exam.subject,
                "total_marks": exam.total_marks,
                "question_paper_path": exam.question_paper_path,
                "answer_key_path": exam.answer_key_path,
                "current_rubric_version_id": exam.current_rubric_version_id,
                "lifecycle_status": exam.lifecycle_status,
                "is_published": exam.is_published,
                "published_at": exam.published_at,
                "retention_expires_at": exam.retention_expires_at,
                "is_document_purged": exam.is_document_purged,
                "purged_at": exam.purged_at,
                "created_by": exam.created_by,
                "batch_scope": exam.batch_scope,
                "batch_ids": exam.batch_ids,
                "status": exam.status,
                "evaluation_mode": exam.evaluation_mode or "REALTIME",
                "vertex_batch_available": vertex_batch_allowed_for_institute(eff_inst_id),
                "vertex_batch_model": (
                    exam.vertex_batch_model
                    or inst_cfg.default_vertex_batch_model
                    or settings.VERTEX_BATCH_MODEL
                ),
                "default_window_duration_minutes": inst_cfg.default_window_duration_minutes,
                "pass_percentage": inst_cfg.pass_percentage,
                "distinction_percentage": inst_cfg.distinction_percentage,
                "realtime_engine": exam.realtime_engine or "GEMINI_POOL",
                "ai_gateway_available": settings.is_ai_gateway_configured,
                "ai_gateway_model": settings.AI_GATEWAY_MODEL,
                "created_at": exam.created_at,
                "updated_at": exam.updated_at,
            }

            # Get approved or latest rubric
            rubric = session.scalar(
                select(RubricVersion)
                .where(RubricVersion.exam_id == exam_id)
                .order_by(RubricVersion.is_approved.desc(), RubricVersion.version_num.desc())
                .limit(1)
            )
            if rubric:
                parsed_rubric_data = {}
                try:
                    parsed_rubric_data = json.loads(rubric.rubric_data) if isinstance(rubric.rubric_data, str) else (rubric.rubric_data or {})
                except Exception:
                    parsed_rubric_data = {}

                # Defensive normalization: ensure questions always have criteria and question_text
                if isinstance(parsed_rubric_data, dict) and "questions" in parsed_rubric_data:
                    for q in parsed_rubric_data.get("questions", []):
                        if isinstance(q, dict):
                            if "criteria" not in q or q["criteria"] is None:
                                q["criteria"] = []
                            if "question_text" not in q or not q["question_text"]:
                                q["question_text"] = q.get("title", "")

                exam_dict["rubric_version"] = {
                    "id": rubric.id,
                    "version_num": rubric.version_num,
                    "is_approved": bool(rubric.is_approved),
                    "rubric_data": parsed_rubric_data,
                    "created_at": rubric.created_at,
                    "approved_at": rubric.approved_at,
                }
                exam_dict["current_rubric_version_num"] = rubric.version_num
                if rubric.is_approved:
                    stale_count = session.scalar(
                        select(func.count(Submission.id)).where(
                            Submission.exam_id == exam_id,
                            Submission.submission_status == "SUBMITTED",
                            Submission.status.in_(["COMPLETED", "GRADED", "REVIEWED", "NEEDS_REVIEW"]),
                            Submission.graded_rubric_version_id.isnot(None),
                            Submission.graded_rubric_version_id != rubric.id,
                        )
                    ) or 0
                    exam_dict["stale_rubric_count"] = int(stale_count)
                else:
                    exam_dict["stale_rubric_count"] = 0
                exam_dict["is_rubric_approved"] = bool(rubric.is_approved)
                exam_dict["has_approved_rubric"] = bool(rubric.is_approved)
            else:
                exam_dict["rubric_version"] = None
                exam_dict["is_rubric_approved"] = False
                exam_dict["has_approved_rubric"] = False

            # Attach own branch name (so detail page never borrows active top-bar branch)
            if exam_dict.get("branch_id"):
                branch_name = session.scalar(
                    select(Branch.name).where(Branch.id == exam_dict["branch_id"])
                )
                exam_dict["branch_name"] = branch_name

            # Attach scoped batches if specific batch scope
            if exam_dict.get("batch_scope") in ("SPECIFIC", "BATCHES"):
                batches = session.execute(
                    select(Batch.id, Batch.name, Batch.academic_year)
                    .join(ExamBatch, ExamBatch.batch_id == Batch.id)
                    .where(ExamBatch.exam_id == exam_id)
                    .order_by(Batch.name.asc())
                ).all()
                exam_dict["scoped_batches"] = [
                    {"id": b[0], "name": b[1], "academic_year": b[2]} for b in batches
                ]
            else:
                exam_dict["scoped_batches"] = []

            return exam_dict


exam_service = ExamService()
