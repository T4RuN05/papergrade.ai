from typing import Dict, Any
from fastapi import APIRouter, HTTPException, Depends

from backend.app.db.session import get_session
from backend.app.schemas import (
    ManualEditAnswerRequest,
    ManualEditRegionRequest,
    SingleAnswerReevaluateRequest,
)
from backend.app.services.grading_service import grading_service
from backend.app.services.auth import require_branch_manager
from backend.app.services.authorization import (
    verify_exam_tenancy,
    verify_submission_tenancy,
)

router = APIRouter(prefix="/api/grading", tags=["Grading & Overrides"])



@router.post("/exams/{exam_id}/clear-all-reviews")
def clear_all_exam_reviews(
    exam_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    with get_session() as db:
        verify_exam_tenancy(exam_id, current_user, db)
    reviewer_id = current_user.get("sub") or "teacher"
    try:
        return grading_service.bulk_clear_exam_reviews(exam_id, reviewer=reviewer_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to bulk clear exam reviews: {str(e)}")


@router.post("/{submission_id}/clear-review")
def clear_submission_review(
    submission_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    with get_session() as db:
        verify_submission_tenancy(submission_id, current_user, db)
    reviewer_id = current_user.get("sub") or "teacher"
    try:
        return grading_service.clear_all_review_flags(submission_id, reviewer=reviewer_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to clear review flags: {str(e)}")


@router.post("/answers/{submission_id}/{answer_id}/edit")
@router.post("/{submission_id}/answers/{answer_id}")
@router.patch("/{submission_id}/answers/{answer_id}")
def edit_answer(
    submission_id: str,
    answer_id: str,
    req: ManualEditAnswerRequest,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    with get_session() as db:
        verify_submission_tenancy(submission_id, current_user, db)
    reviewer_id = current_user.get("sub") or "teacher"
    try:
        return grading_service.manual_edit_answer(submission_id, answer_id, req, reviewer_id=reviewer_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to edit answer: {str(e)}")


@router.post("/answers/{submission_id}/{answer_id}/reevaluate")
@router.post("/{submission_id}/answers/{answer_id}/reevaluate")
def reevaluate_answer_crop(
    submission_id: str,
    answer_id: str,
    req: SingleAnswerReevaluateRequest,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    with get_session() as db:
        verify_submission_tenancy(submission_id, current_user, db)
    try:
        return grading_service.reevaluate_answer(
            submission_id=submission_id,
            answer_id=answer_id,
            teacher_prompt=req.teacher_prompt or "",
            region_id=req.region_id
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to re-evaluate answer: {str(e)}")


@router.post("/regions/{submission_id}/{region_id}/edit")
@router.post("/{submission_id}/regions/{region_id}")
@router.patch("/{submission_id}/regions/{region_id}")
@router.post("/regions/{submission_id}/add")
def edit_region(
    submission_id: str,
    req: ManualEditRegionRequest,
    region_id: str = "new",
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    with get_session() as db:
        verify_submission_tenancy(submission_id, current_user, db)
    reviewer_id = current_user.get("sub") or "teacher"
    try:
        return grading_service.manual_edit_region(submission_id, region_id, req, reviewer_id=reviewer_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to edit region: {str(e)}")


@router.delete("/regions/{submission_id}/{region_id}")
@router.delete("/{submission_id}/regions/{region_id}")
def delete_region(
    submission_id: str,
    region_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    with get_session() as db:
        verify_submission_tenancy(submission_id, current_user, db)
    reviewer_id = current_user.get("sub") or "teacher"
    try:
        return grading_service.delete_region(submission_id, region_id, reviewer_id=reviewer_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to delete region: {str(e)}")
