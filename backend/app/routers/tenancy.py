import copy
import uuid
import random
import secrets
import io
import json
import shutil
import logging
import asyncio
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import select, func, delete, update, or_
import openpyxl

from backend.app.config import settings
from backend.app.db.session import get_db, get_session
from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    Institute,
    InstituteSettings,
    KbDocument,
    KbDocumentInstitute,
    KbChunk,
    KbFigure,
    Branch,
    Subject,
    Batch,
    BatchInviteLink,
    Student,
    User,
    Exam,
    ExamBatch,
    SubmissionWindow,
    RubricVersion,
    Submission,
    Answer,
    AnswerRegion,
    CriterionScore,
    EvaluationQueue,
    RevaluationRequest,
    Notification,
    PushSubscription,
    TechnicalReport,
    AuditLog,
    ApiUsageEvent,
    ExperimentBenchmark,
)
from backend.app.services.auth import (
    BoundedTTLCache,
    get_current_user,
    require_root_admin,
    require_branch_manager,
    invalidate_user_auth_cache,
)
from backend.app.services.authorization import (
    PROD_INSTITUTE_ID,
    derive_window_is_open,
    is_exam_absent_eligible,
)
from backend.app.utils.phone import normalize_phone_number
from backend.app.services.storage import get_storage_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/tenancy", tags=["Tenancy & Student Onboarding"])


class CreateInstituteRequest(BaseModel):
    name: str
    code: str
    subjects: Optional[List[str]] = None


class AddSubjectsRequest(BaseModel):
    subjects: List[str]


class CreateBranchRequest(BaseModel):
    institute_id: str
    name: str
    code: str
    city: str


class UpdateBranchRequest(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    city: Optional[str] = None


class CreateBatchRequest(BaseModel):
    branch_id: str
    name: str
    academic_year: str = "2026"
    exam_id: Optional[str] = "general"


class CreateStudentRequest(BaseModel):
    full_name: str
    roll_number: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    parent_phone: Optional[str] = None


class UpdateStudentRequest(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    parent_phone: Optional[str] = None
    unlink_previous_parent: bool = True


def allocate_next_roll_numbers(db: Session, branch_id: str, count: int = 1) -> List[str]:
    """
    Atomically allocates `count` sequential roll numbers for a branch.
    Uses atomic UPDATE ... RETURNING on the Branch row to serialize
    concurrent student roster uploads and prevent roll number collisions.
    Pattern: {INSTITUTE_CODE}-{BRANCH_CODE}-{SEQUENCE:03d}
    """
    if count <= 0:
        return []

    branch = db.scalar(select(Branch).where(Branch.id == branch_id))
    if not branch:
        raise HTTPException(status_code=404, detail="Branch not found")

    institute = db.scalar(select(Institute).where(Institute.id == branch.institute_id))
    inst_code = (institute.code if institute else "INST").strip().upper()
    branch_code = branch.code.strip().upper()
    prefix = f"{inst_code}-{branch_code}-"

    from sqlalchemy import update, func
    # If last_roll_sequence is uninitialized (0), serialize seeding under FOR UPDATE
    # on PostgreSQL so simultaneous first registrations never race while scanning.
    if (getattr(branch, "last_roll_sequence", 0) or 0) == 0:
        locked_branch = db.scalar(
            select(Branch).where(Branch.id == branch_id).with_for_update()
        )
        if locked_branch is not None:
            branch = locked_branch
    if (getattr(branch, "last_roll_sequence", 0) or 0) == 0:
        existing_rolls = db.scalars(
            select(Student.roll_number).where(Student.roll_number.like(f"{prefix}%"))
        ).all()
        current_seq = 0
        for r in existing_rolls:
            try:
                num = int(r.split("-")[-1])
                if num > current_seq:
                    current_seq = num
            except ValueError:
                pass
        if current_seq > 0:
            db.execute(
                update(Branch)
                .where(Branch.id == branch_id, func.coalesce(Branch.last_roll_sequence, 0) == 0)
                .values(last_roll_sequence=current_seq)
            )
            db.flush()

    stmt = (
        update(Branch)
        .where(Branch.id == branch_id)
        .values(last_roll_sequence=func.coalesce(Branch.last_roll_sequence, 0) + count)
        .returning(Branch.last_roll_sequence)
    )
    new_max_seq = db.scalar(stmt)
    if new_max_seq is None:
        raise HTTPException(status_code=500, detail="Failed to allocate roll sequence")

    start_seq = new_max_seq - count + 1
    allocated = [f"{prefix}{seq:03d}" for seq in range(start_seq, new_max_seq + 1)]
    return allocated


def generate_unique_student_id_num(db: Session) -> str:
    """Generate a unique 6-digit (with 8-digit fallback) numeric student ID using CSPRNG."""
    for attempt in range(32):
        if attempt < 8:
            candidate = str(secrets.randbelow(900000) + 100000)
        else:
            candidate = str(secrets.randbelow(90000000) + 10000000)
        exists = db.scalar(select(Student.id).where(Student.student_id_num == candidate))
        if not exists:
            return candidate
    raise HTTPException(status_code=500, detail="Unable to generate a unique student ID.")


def _format_institute_dict(inst: Institute) -> Dict[str, Any]:
    """Helper to convert Institute ORM instance to client-expected dictionary."""
    subs = []
    if inst.subjects:
        try:
            subs = json.loads(inst.subjects)
        except Exception:
            subs = [s.strip() for s in inst.subjects.split(",") if s.strip()]

    is_del = getattr(inst, "is_deleted", 0) == 1
    del_at = getattr(inst, "deleted_at", None)
    recovery_days_left = None
    if is_del and del_at:
        try:
            from datetime import datetime, timezone, timedelta
            del_dt = datetime.fromisoformat(del_at.replace("Z", "+00:00"))
            exp_dt = del_dt + timedelta(days=7)
            diff_days = (exp_dt - datetime.now(timezone.utc)).total_seconds() / 86400.0
            recovery_days_left = max(0.0, round(diff_days, 1))
        except Exception:
            pass

    return {
        "id": inst.id,
        "name": inst.name,
        "code": inst.code,
        "subjects": subs,
        "is_deleted": 1 if is_del else 0,
        "deleted_at": del_at,
        "recovery_days_left": recovery_days_left,
        "created_at": inst.created_at,
    }


def _format_branch_dict(branch: Branch) -> Dict[str, Any]:
    """Helper to convert Branch ORM instance to client-expected dictionary."""
    subs = None
    if branch.subjects:
        try:
            subs = json.loads(branch.subjects)
        except Exception:
            subs = [s.strip() for s in branch.subjects.split(",") if s.strip()]
    return {
        "id": branch.id,
        "institute_id": branch.institute_id,
        "name": branch.name,
        "code": branch.code,
        "city": branch.city,
        "subjects": subs,
        "created_at": branch.created_at,
    }


def _format_batch_dict(batch: Batch) -> Dict[str, Any]:
    """Helper to convert Batch ORM instance to client-expected dictionary."""
    return {
        "id": batch.id,
        "branch_id": batch.branch_id,
        "exam_id": batch.exam_id,
        "name": batch.name,
        "academic_year": batch.academic_year,
        "status": batch.status,
        "total_submissions": batch.total_submissions,
        "completed_submissions": batch.completed_submissions,
        "failed_submissions": batch.failed_submissions,
        "created_at": batch.created_at,
        "updated_at": batch.updated_at,
    }


def _format_student_dict(student: Student) -> Dict[str, Any]:
    """Helper to convert Student ORM instance to client-expected dictionary."""
    result = {
        "id": student.id,
        "batch_id": student.batch_id,
        "user_id": student.user_id,
        "roll_number": student.roll_number,
        "full_name": student.full_name,
        "email": student.email,
        "phone": student.phone,
        "parent_phone": student.parent_phone,
        "account_claimed": student.account_claimed,
        "claimed_at": student.claimed_at,
        "created_at": student.created_at,
    }
    if not student.account_claimed:
        result["student_id_num"] = student.student_id_num
    return result


_INSTITUTES_CACHE = BoundedTTLCache(maxsize=64, ttl=300.0)
_BRANCHES_CACHE = BoundedTTLCache(maxsize=128, ttl=300.0)


def _invalidate_tenancy_caches() -> None:
    _INSTITUTES_CACHE.clear()
    _BRANCHES_CACHE.clear()


@router.get("/institutes")
def list_institutes(
    include_deleted: bool = Query(False, description="Whether to include soft-deleted institutes in trash (Root Admin only)"),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    user_role = current_user.get("role")
    if user_role not in ("ROOT_ADMIN", "BRANCH_MANAGER", "INSTITUTE_DIRECTOR"):
        return []

    cache_key = (
        f"root|{int(include_deleted)}"
        if user_role == "ROOT_ADMIN"
        else f"scope|{user_role}|{current_user.get('institute_id') or ''}|{current_user.get('branch_id') or ''}"
    )
    cached = _INSTITUTES_CACHE.get(cache_key)
    if cached is not None:
        return copy.deepcopy(cached)

    if user_role == "ROOT_ADMIN":
        stmt = select(Institute).order_by(Institute.created_at.desc())
        if not include_deleted:
            stmt = stmt.where(Institute.is_deleted == 0)
        institutes = db.scalars(stmt).all()
    else:
        inst_id = current_user.get("institute_id")
        if not inst_id and current_user.get("branch_id"):
            branch = db.scalar(select(Branch).where(Branch.id == current_user["branch_id"]))
            if branch:
                inst_id = branch.institute_id
        if inst_id:
            institutes = db.scalars(select(Institute).where(Institute.id == inst_id, Institute.is_deleted == 0)).all()
        else:
            institutes = []

    out = [_format_institute_dict(inst) for inst in institutes]
    _INSTITUTES_CACHE.set(cache_key, copy.deepcopy(out))
    return out


@router.post("/institutes")
def create_institute(
    req: CreateInstituteRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db)
):
    clean_code = req.code.strip().upper()
    existing = db.scalar(select(Institute.id).where(func.upper(Institute.code) == clean_code))
    if existing:
        raise HTTPException(status_code=400, detail="Institute code already exists.")

    inst_id = f"inst_{uuid.uuid4().hex[:12]}"
    now = get_iso_now()

    clean_subjects = [s.strip() for s in (req.subjects or []) if s.strip()]
    if not clean_subjects:
        clean_subjects = ["Physics", "Chemistry", "Maths", "Biology"]
    subjects_json = json.dumps(clean_subjects)

    inst = Institute(
        id=inst_id,
        name=req.name.strip(),
        code=clean_code,
        subjects=subjects_json,
        created_at=now,
    )
    db.add(inst)

    for s_name in clean_subjects:
        s_id = f"sub_{uuid.uuid4().hex[:12]}"
        subj = Subject(
            id=s_id,
            institute_id=inst_id,
            branch_id=None,
            name=s_name,
            code=s_name[:4].upper(),
            created_at=now,
        )
        db.add(subj)

    db.commit()
    _invalidate_tenancy_caches()

    return {
        "status": "success",
        "id": inst_id,
        "name": req.name,
        "code": clean_code,
        "subjects": clean_subjects,
    }


@router.get("/subjects")
def list_subjects(
    branch_id: Optional[str] = None,
    institute_id: Optional[str] = None,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    eff_branch = branch_id or current_user.get("branch_id")
    eff_inst = institute_id or current_user.get("institute_id")

    if eff_branch and not eff_inst:
        br = db.scalar(select(Branch).where(Branch.id == eff_branch))
        if br and br.institute_id:
            eff_inst = br.institute_id

    subjects_set = set()
    subjects_ordered = []

    def add_subject(s: str):
        clean = s.strip()
        if clean and clean.lower() not in subjects_set:
            subjects_set.add(clean.lower())
            subjects_ordered.append(clean)

    # 1. Query branches.subjects
    if eff_branch:
        br = db.scalar(select(Branch).where(Branch.id == eff_branch))
        if br and br.subjects:
            try:
                for s in json.loads(br.subjects):
                    add_subject(str(s))
            except Exception:
                for s in str(br.subjects).split(","):
                    add_subject(s)

    # 2. Query institutes.subjects
    if eff_inst:
        inst = db.scalar(select(Institute).where(Institute.id == eff_inst))
        if inst and inst.subjects:
            try:
                for s in json.loads(inst.subjects):
                    add_subject(str(s))
            except Exception:
                for s in str(inst.subjects).split(","):
                    add_subject(s)

    # 3. Query subjects table
    if eff_branch or eff_inst:
        conds = []
        if eff_branch:
            conds.append(Subject.branch_id == eff_branch)
        if eff_inst:
            conds.append(Subject.institute_id == eff_inst)
        rows = db.scalars(select(Subject.name).where(or_(*conds)).order_by(Subject.name.asc())).all()
        for r_name in rows:
            add_subject(r_name)

    # 4. Check exams table
    if eff_branch or eff_inst:
        exam_stmt = select(Exam.subject).where(Exam.subject.isnot(None))
        if eff_branch:
            exam_stmt = exam_stmt.where(Exam.branch_id == eff_branch)
        else:
            exam_stmt = exam_stmt.where(Exam.institute_id == eff_inst)
        exam_subjects = db.scalars(exam_stmt).all()
        for ex_subj in exam_subjects:
            if ex_subj:
                add_subject(ex_subj)

    # Fallback if none found
    if not subjects_ordered:
        for d in ["Physics", "Chemistry", "Maths", "Biology"]:
            add_subject(d)

    return subjects_ordered


@router.post("/institutes/{institute_id}/subjects")
def add_institute_subjects(
    institute_id: str,
    req: AddSubjectsRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db)
):
    inst = db.scalar(select(Institute).where(Institute.id == institute_id))
    if not inst:
        raise HTTPException(status_code=404, detail="Institute not found")

    current_subs: List[str] = []
    if inst.subjects:
        try:
            current_subs = json.loads(inst.subjects)
        except Exception:
            current_subs = [s.strip() for s in inst.subjects.split(",") if s.strip()]

    existing_lower = {s.lower() for s in current_subs}
    added = []
    now = get_iso_now()

    for s in req.subjects:
        clean = s.strip()
        if clean and clean.lower() not in existing_lower:
            current_subs.append(clean)
            existing_lower.add(clean.lower())
            added.append(clean)
            s_id = f"sub_{uuid.uuid4().hex[:12]}"
            db.add(Subject(
                id=s_id,
                institute_id=institute_id,
                branch_id=None,
                name=clean,
                code=clean[:4].upper(),
                created_at=now,
            ))

    new_json = json.dumps(current_subs)
    inst.subjects = new_json

    # Propagate to branches under this institute that don't have subjects
    branches = db.scalars(select(Branch).where(Branch.institute_id == institute_id)).all()
    for b in branches:
        if not b.subjects or b.subjects == "[]":
            b.subjects = new_json

    db.commit()
    _invalidate_tenancy_caches()
    return {"status": "success", "subjects": current_subs, "added": added}


def _verify_branch_access(db: Session, current_user: Dict[str, Any], branch_id: Optional[str]) -> bool:
    """Check whether current_user is authorized to operate on branch_id."""
    if not branch_id:
        return current_user.get("role") == "ROOT_ADMIN"
    role = current_user.get("role")
    if role == "ROOT_ADMIN":
        return True
    if role == "BRANCH_MANAGER":
        return current_user.get("branch_id") == branch_id
    if role == "INSTITUTE_DIRECTOR":
        inst_id = current_user.get("institute_id")
        br = db.scalar(select(Branch).where(Branch.id == branch_id))
        return bool(br and br.institute_id == inst_id)
    return False

def _verify_batch_access(db: Session, current_user: Dict[str, Any], batch: Optional[Batch]) -> bool:
    """Check whether current_user is authorized to operate on batch."""
    if not batch:
        return False
    return _verify_branch_access(db, current_user, batch.branch_id)


@router.get("/branches")
def list_branches(
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    user_role = current_user["role"]
    cache_key = (
        "root"
        if user_role == "ROOT_ADMIN"
        else f"{user_role}|{current_user.get('institute_id') or ''}|{current_user.get('branch_id') or ''}"
    )
    cached = _BRANCHES_CACHE.get(cache_key)
    if cached is not None:
        return copy.deepcopy(cached)

    if user_role == "ROOT_ADMIN":
        branches = db.scalars(select(Branch).order_by(Branch.name.asc())).all()
    elif user_role == "INSTITUTE_DIRECTOR":
        inst_id = current_user.get("institute_id")
        branches = db.scalars(
            select(Branch).where(Branch.institute_id == inst_id).order_by(Branch.name.asc())
        ).all()
    else:
        branch_id = current_user.get("branch_id")
        branches = db.scalars(select(Branch).where(Branch.id == branch_id)).all()

    out = [_format_branch_dict(b) for b in branches]
    _BRANCHES_CACHE.set(cache_key, copy.deepcopy(out))
    return out


@router.post("/branches")
def create_branch(
    req: CreateBranchRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db)
):
    clean_code = req.code.strip().upper()
    branch_id = f"br_{uuid.uuid4().hex[:12]}"
    now = get_iso_now()

    branch = Branch(
        id=branch_id,
        institute_id=req.institute_id,
        name=req.name.strip(),
        code=clean_code,
        city=req.city.strip(),
        created_at=now,
    )
    db.add(branch)
    db.commit()
    _invalidate_tenancy_caches()

    return {"status": "success", "id": branch_id, "name": req.name, "code": clean_code}


@router.patch("/branches/{branch_id}")
def update_branch(
    branch_id: str,
    req: UpdateBranchRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db)
):
    """Update branch name, code, or city (Root Admin only)."""
    branch = db.scalar(select(Branch).where(Branch.id == branch_id))
    if not branch:
        raise HTTPException(status_code=404, detail="Branch not found")

    if req.name is not None:
        clean_name = req.name.strip()
        if not clean_name:
            raise HTTPException(status_code=400, detail="Branch name cannot be empty.")
        branch.name = clean_name

    if req.city is not None:
        clean_city = req.city.strip()
        if not clean_city:
            raise HTTPException(status_code=400, detail="Branch city cannot be empty.")
        branch.city = clean_city

    if req.code is not None:
        clean_code = req.code.strip().upper()
        if not clean_code:
            raise HTTPException(status_code=400, detail="Branch code cannot be empty.")
        if clean_code != (branch.code or "").strip().upper():
            dup = db.scalar(
                select(Branch.id).where(
                    Branch.institute_id == branch.institute_id,
                    func.upper(Branch.code) == clean_code,
                    Branch.id != branch_id,
                )
            )
            if dup:
                raise HTTPException(
                    status_code=400,
                    detail=f"Branch code '{clean_code}' already exists in this institute.",
                )
            branch.code = clean_code

    db.commit()
    _invalidate_tenancy_caches()
    db.refresh(branch)
    return {"status": "success", "branch": _format_branch_dict(branch)}


@router.delete("/branches/{branch_id}")
def delete_branch(
    branch_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db)
):
    """
    Permanently delete a branch and cascade delete all entities scoped to it:
    - Batches, Students, and Branch-scoped Subjects
    - Branch Manager and Student user accounts (strictly excludes ROOT_ADMIN & INSTITUTE_DIRECTOR)
    - Exams, Exam Batches, Submission Windows, Rubrics, Submissions, Answers, Scores, Queue, Revaluations
    - Cloud & local storage assets
    """
    branch = db.scalar(select(Branch).where(Branch.id == branch_id))
    if not branch:
        raise HTTPException(status_code=404, detail="Branch not found")

    if branch.institute_id == PROD_INSTITUTE_ID:
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Production institute CATCH 25 branches are permanently protected.",
        )

    inst = db.scalar(select(Institute).where(Institute.id == branch.institute_id))
    if inst and (inst.code or "").strip().upper() == "C25":
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Production institute CATCH 25 branches are permanently protected.",
        )

    branch_name = branch.name
    branch_code = branch.code

    # 1. Collect Batch IDs
    batch_ids = db.scalars(select(Batch.id).where(Batch.branch_id == branch_id)).all()

    # 2. Collect Exams
    exam_ids_set = set()
    exams_list: List[Dict[str, Any]] = []
    for ex in db.scalars(select(Exam).where(Exam.branch_id == branch_id)).all():
        exam_ids_set.add(ex.id)
        exams_list.append({
            "id": ex.id,
            "title": ex.title,
            "question_paper_path": ex.question_paper_path,
            "answer_key_path": ex.answer_key_path,
        })
    if batch_ids:
        linked_exam_ids = db.scalars(
            select(ExamBatch.exam_id).where(ExamBatch.batch_id.in_(batch_ids)).distinct()
        ).all()
        new_linked = [eid for eid in linked_exam_ids if eid not in exam_ids_set]
        if new_linked:
            for ex in db.scalars(select(Exam).where(Exam.id.in_(new_linked))).all():
                if ex.id not in exam_ids_set:
                    exam_ids_set.add(ex.id)
                    exams_list.append({
                        "id": ex.id,
                        "title": ex.title,
                        "question_paper_path": ex.question_paper_path,
                        "answer_key_path": ex.answer_key_path,
                    })
    exam_ids_list = list(exam_ids_set)

    # 3. Collect Students & student user IDs
    student_ids: List[str] = []
    student_user_ids: List[str] = []
    if batch_ids:
        for s_id, u_id in db.execute(
            select(Student.id, Student.user_id).where(Student.batch_id.in_(batch_ids))
        ).all():
            student_ids.append(s_id)
            if u_id:
                student_user_ids.append(u_id)

    # 4. Collect Submissions
    sub_ids_set = set()
    subs_list: List[Dict[str, Any]] = []

    def _add_subs(rows):
        for sub in rows:
            if sub.id not in sub_ids_set:
                sub_ids_set.add(sub.id)
                subs_list.append({
                    "id": sub.id,
                    "exam_id": sub.exam_id,
                    "original_file_path": sub.original_file_path,
                    "canonical_pdf_path": sub.canonical_pdf_path,
                    "annotated_pdf_path": sub.annotated_pdf_path,
                })

    if exam_ids_list:
        _add_subs(db.scalars(select(Submission).where(Submission.exam_id.in_(exam_ids_list))).all())
    if batch_ids:
        _add_subs(db.scalars(select(Submission).where(Submission.batch_id.in_(batch_ids))).all())
    if student_ids:
        _add_subs(db.scalars(select(Submission).where(Submission.student_id.in_(student_ids))).all())
    sub_ids_list = list(sub_ids_set)

    # 5. Collect User Accounts (strictly exclude ROOT_ADMIN and INSTITUTE_DIRECTOR)
    protected_roles = {"ROOT_ADMIN", "INSTITUTE_DIRECTOR"}
    user_ids_to_delete = set()
    for u in db.scalars(select(User).where(User.branch_id == branch_id)).all():
        if u.role not in protected_roles:
            user_ids_to_delete.add(u.id)
    if student_user_ids:
        for u in db.scalars(select(User).where(User.id.in_(student_user_ids))).all():
            if u.role not in protected_roles:
                user_ids_to_delete.add(u.id)
    user_ids_list = list(user_ids_to_delete)

    # 6. Collect Technical Report screenshots
    report_files_to_delete: List[tuple] = []
    tr_conds = [TechnicalReport.branch_id == branch_id]
    if user_ids_list:
        tr_conds.append(TechnicalReport.user_id.in_(user_ids_list))
    for tr in db.scalars(select(TechnicalReport).where(or_(*tr_conds))).all():
        if tr.screenshots_json:
            try:
                for s_file in json.loads(tr.screenshots_json):
                    report_files_to_delete.append((tr.id, s_file))
            except Exception:
                pass

    # 6b. Collect branch-scoped private KB documents so deleting a branch never widens them to institute-wide
    kb_branch_docs = db.execute(
        select(KbDocument.id, KbDocument.storage_key, KbDocument.institute_id).where(
            KbDocument.branch_id == branch_id,
            KbDocument.visibility == "INSTITUTE",
        )
    ).all()
    kb_branch_doc_ids = [r[0] for r in kb_branch_docs]
    kb_branch_files_to_delete = [r[1] for r in kb_branch_docs if r[1]]
    kb_branch_fig_prefixes = [
        f"kb/{r[2] or 'unscoped'}/{r[0]}/figures/" for r in kb_branch_docs
    ]

    # 7. Atomic bottom-up ORM deletion
    if sub_ids_list:
        ans_ids = db.scalars(select(Answer.id).where(Answer.submission_id.in_(sub_ids_list))).all()
        if ans_ids:
            _chunked_delete_orm(db, CriterionScore, CriterionScore.answer_id, ans_ids)
            _chunked_delete_orm(db, AnswerRegion, AnswerRegion.answer_id, ans_ids)
        _chunked_delete_orm(db, Answer, Answer.submission_id, sub_ids_list)
        _chunked_delete_orm(db, EvaluationQueue, EvaluationQueue.submission_id, sub_ids_list)
        _chunked_delete_orm(db, RevaluationRequest, RevaluationRequest.submission_id, sub_ids_list)
        _chunked_delete_orm(db, ExperimentBenchmark, ExperimentBenchmark.submission_id, sub_ids_list)
        _chunked_delete_orm(db, ApiUsageEvent, ApiUsageEvent.submission_id, sub_ids_list)
        _chunked_delete_orm(db, Submission, Submission.id, sub_ids_list)

    if exam_ids_list:
        _chunked_delete_orm(db, EvaluationQueue, EvaluationQueue.exam_id, exam_ids_list)
        _chunked_delete_orm(db, RevaluationRequest, RevaluationRequest.exam_id, exam_ids_list)
        _chunked_delete_orm(db, ExperimentBenchmark, ExperimentBenchmark.exam_id, exam_ids_list)
        _chunked_delete_orm(db, ApiUsageEvent, ApiUsageEvent.exam_id, exam_ids_list)
        _chunked_delete_orm(db, Submission, Submission.exam_id, exam_ids_list)
        _chunked_delete_orm(db, RubricVersion, RubricVersion.exam_id, exam_ids_list)
        _chunked_delete_orm(db, SubmissionWindow, SubmissionWindow.exam_id, exam_ids_list)
        _chunked_delete_orm(db, ExamBatch, ExamBatch.exam_id, exam_ids_list)
        _chunked_delete_orm(db, Exam, Exam.id, exam_ids_list)

    db.execute(delete(SubmissionWindow).where(SubmissionWindow.branch_id == branch_id))
    db.execute(delete(Exam).where(Exam.branch_id == branch_id))

    if student_ids:
        from backend.app.db.models import ParentStudent
        _chunked_delete_orm(db, ParentStudent, ParentStudent.student_id, student_ids)
        _chunked_delete_orm(db, RevaluationRequest, RevaluationRequest.student_id, student_ids)

    if batch_ids:
        _chunked_delete_orm(db, ExamBatch, ExamBatch.batch_id, batch_ids)
        _chunked_delete_orm(db, ApiUsageEvent, ApiUsageEvent.batch_id, batch_ids)
        _chunked_delete_orm(db, Student, Student.batch_id, batch_ids)
        _chunked_delete_orm(db, BatchInviteLink, BatchInviteLink.batch_id, batch_ids)
        _chunked_delete_orm(db, Batch, Batch.id, batch_ids)

    db.execute(delete(BatchInviteLink).where(BatchInviteLink.branch_id == branch_id))

    if student_ids:
        _chunked_delete_orm(db, Student, Student.id, student_ids)

    if user_ids_list:
        from backend.app.db.models.auth import PasswordResetRequest
        from backend.app.db.models import UserSession
        _chunked_delete_orm(db, PasswordResetRequest, PasswordResetRequest.user_id, user_ids_list)
        _chunked_delete_orm(db, UserSession, UserSession.user_id, user_ids_list)
        _chunked_delete_orm(db, PushSubscription, PushSubscription.user_id, user_ids_list)
        _chunked_delete_orm(db, Notification, Notification.user_id, user_ids_list)
        _chunked_delete_orm(db, TechnicalReport, TechnicalReport.user_id, user_ids_list)
        _chunked_delete_orm(db, AuditLog, AuditLog.user_id, user_ids_list)

    db.execute(delete(TechnicalReport).where(TechnicalReport.branch_id == branch_id))

    # Detach protected roles if tied to this branch
    db.execute(
        update(User)
        .where(User.branch_id == branch_id, User.role.in_(list(protected_roles)))
        .values(branch_id=None)
    )

    if user_ids_list:
        _chunked_delete_orm(db, User, User.id, user_ids_list)
        for uid in user_ids_list:
            invalidate_user_auth_cache(uid)

    if kb_branch_doc_ids:
        _chunked_delete_orm(db, KbFigure, KbFigure.document_id, kb_branch_doc_ids)
        _chunked_delete_orm(db, KbChunk, KbChunk.document_id, kb_branch_doc_ids)
        _chunked_delete_orm(db, KbDocumentInstitute, KbDocumentInstitute.document_id, kb_branch_doc_ids)
        _chunked_delete_orm(db, KbDocument, KbDocument.id, kb_branch_doc_ids)

    db.execute(delete(Subject).where(Subject.branch_id == branch_id))
    db.delete(branch)
    db.commit()
    _invalidate_tenancy_caches()

    # 8. Post-commit storage cleanup
    storage = get_storage_service()
    deleted_files_count = 0
    for sub in subs_list:
        s_id = sub["id"]
        for path_key in [
            sub.get("original_file_path"),
            sub.get("canonical_pdf_path"),
            sub.get("annotated_pdf_path"),
            f"exports/{s_id}_annotated.pdf",
        ]:
            if path_key:
                try:
                    storage.delete_file(path_key)
                    deleted_files_count += 1
                except Exception as e:
                    logger.warning(f"Failed to delete submission cloud file {path_key}: {e}")

    for ex in exams_list:
        ex_id = ex["id"]
        try:
            deleted_files_count += storage.delete_prefix(f"submissions/{ex_id}/")
            deleted_files_count += storage.delete_prefix(f"exams/{ex_id}/")
            deleted_files_count += storage.delete_prefix(f"renders/exam_{ex_id}_")
        except Exception as e:
            logger.warning(f"Failed to delete exam cloud prefixes {ex_id}: {e}")

    for rep_id, filename in report_files_to_delete:
        try:
            storage.delete_file(f"reports/{rep_id}/{filename}")
            deleted_files_count += 1
        except Exception:
            pass

    for kb_key in kb_branch_files_to_delete:
        try:
            storage.delete_file(kb_key)
            deleted_files_count += 1
        except Exception as e:
            logger.warning(f"Failed to delete branch KB cloud file {kb_key}: {e}")
    for kb_fig_prefix in kb_branch_fig_prefixes:
        try:
            deleted_files_count += storage.delete_prefix(kb_fig_prefix)
        except Exception as e:
            logger.warning(f"Failed to delete branch KB figures prefix {kb_fig_prefix}: {e}")

    logger.info(
        f"Branch '{branch_name}' ({branch_id}) and all cascaded entities permanently deleted by {current_user.get('email')}."
    )

    return {
        "status": "success",
        "message": f"Branch '{branch_name}' ({branch_code}) and all associated batches, exams, submissions, and accounts have been permanently deleted.",
        "branch_id": branch_id,
        "deleted_batches_count": len(batch_ids),
        "deleted_exams_count": len(exam_ids_list),
        "deleted_submissions_count": len(subs_list),
        "deleted_students_count": len(student_ids),
        "deleted_users_count": len(user_ids_list),
        "deleted_files_count": deleted_files_count,
    }


@router.get("/batches")
def list_batches(
    branch_id: Optional[str] = None,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    user_role = current_user.get("role")
    if user_role == "STUDENT":
        stu = db.scalar(select(Student.batch_id).where(Student.user_id == current_user["sub"]))
        batches = db.scalars(select(Batch).where(Batch.id == stu)).all() if stu else []
    elif user_role == "BRANCH_MANAGER":
        user_branch = current_user.get("branch_id")
        batches = db.scalars(
            select(Batch).where(Batch.branch_id == user_branch).order_by(Batch.created_at.desc())
        ).all()
    elif user_role == "INSTITUTE_DIRECTOR":
        inst_id = current_user.get("institute_id")
        inst_branches = select(Branch.id).where(Branch.institute_id == inst_id)
        stmt = select(Batch).where(Batch.branch_id.in_(inst_branches))
        if branch_id:
            stmt = stmt.where(Batch.branch_id == branch_id)
        batches = db.scalars(stmt.order_by(Batch.created_at.desc())).all()
    elif user_role == "ROOT_ADMIN":
        stmt = select(Batch)
        if branch_id:
            stmt = stmt.where(Batch.branch_id == branch_id)
        batches = db.scalars(stmt.order_by(Batch.created_at.desc())).all()
    else:
        batches = []

    return [_format_batch_dict(b) for b in batches]


@router.post("/batches")
def create_batch(
    req: CreateBatchRequest,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db)
):
    # Check tenant isolation
    if not _verify_branch_access(db, current_user, req.branch_id):
        raise HTTPException(status_code=403, detail="Cannot create batches outside your branch/institute scope.")

    batch_id = f"batch_{uuid.uuid4().hex[:12]}"
    now = get_iso_now()

    batch = Batch(
        id=batch_id,
        branch_id=req.branch_id,
        exam_id=req.exam_id or None,
        name=req.name.strip(),
        academic_year=req.academic_year,
        created_at=now,
        updated_at=now,
    )
    db.add(batch)
    db.commit()

    return {"status": "success", "id": batch_id, "name": req.name}


@router.get("/batches/{batch_id}/students")
def list_students_in_batch(
    batch_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db)
):
    # Verify branch/institute scope
    b = db.scalar(select(Batch).where(Batch.id == batch_id))
    if not b:
        raise HTTPException(status_code=404, detail="Batch not found")
    if not _verify_batch_access(db, current_user, b):
        raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another branch/institute.")

    students = db.scalars(
        select(Student).where(Student.batch_id == batch_id).order_by(Student.roll_number.asc())
    ).all()

    # PTM support: bulk-load parent links and their latest session activity (no N+1).
    from backend.app.db.models import ParentStudent, UserSession

    student_ids = [s.id for s in students]
    links = db.execute(
        select(ParentStudent.student_id, ParentStudent.parent_user_id, ParentStudent.is_active)
        .where(ParentStudent.student_id.in_(student_ids), ParentStudent.is_active == 1)
    ).all() if student_ids else []
    parent_user_by_student: Dict[str, str] = {}
    for student_id, parent_user_id, _active in links:
        parent_user_by_student.setdefault(student_id, parent_user_id)

    last_active_by_user: Dict[str, str] = {}
    parent_user_ids = list(set(parent_user_by_student.values()))
    if parent_user_ids:
        session_rows = db.execute(
            select(UserSession.user_id, func.max(UserSession.last_active_at))
            .where(UserSession.user_id.in_(parent_user_ids))
            .group_by(UserSession.user_id)
        ).all()
        last_active_by_user = {uid: last for uid, last in session_rows if last}

    student_user_ids = list({s.user_id for s in students if s.user_id})
    google_picture_by_user: Dict[str, str] = {}
    if student_user_ids:
        pic_rows = db.execute(
            select(User.id, User.google_picture).where(
                User.id.in_(student_user_ids),
                User.google_picture.isnot(None),
            )
        ).all()
        google_picture_by_user = {uid: pic for uid, pic in pic_rows if pic}

    formatted = []
    for s in students:
        item = _format_student_dict(s)
        parent_user_id = parent_user_by_student.get(s.id)
        item["parent_registered"] = bool(parent_user_id)
        item["parent_last_active_at"] = last_active_by_user.get(parent_user_id) if parent_user_id else None
        item["google_picture"] = google_picture_by_user.get(s.user_id) if s.user_id else None
        formatted.append(item)
    return formatted


@router.get("/students/{student_id}/performance")
def get_student_performance_report(
    student_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
):
    """
    Consolidated individual student performance report for Branch Managers, Directors, and Root Admins.
    Returns profile metadata, summary KPIs, full submission history, and synthetic ABSENT rows
    for closed/published exams so the frontend can reuse StudentMarksTrajectory directly.
    """
    from sqlalchemy.orm import defer
    from backend.app.db.models import ParentStudent, RevaluationQuestionDecision
    from backend.app.services.revaluation_service import (
        question_progress,
        request_question_tokens,
        select_preferred_revaluation_requests,
        serialize_decision,
    )

    student = db.scalar(select(Student).where(Student.id == student_id))
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")

    batch = db.scalar(select(Batch).where(Batch.id == student.batch_id))
    if not batch:
        raise HTTPException(status_code=404, detail="Student batch not found")
    if not _verify_batch_access(db, current_user, batch):
        raise HTTPException(status_code=403, detail="Forbidden: student belongs to another branch/institute.")

    google_picture = None
    if student.user_id:
        google_picture = db.scalar(select(User.google_picture).where(User.id == student.user_id))

    parent_link = db.scalar(
        select(ParentStudent.id)
        .where(ParentStudent.student_id == student.id, ParentStudent.is_active == 1)
        .limit(1)
    )

    # Load exams scoped to this student's branch and batch
    branch_exams = db.scalars(
        select(Exam)
        .where(Exam.branch_id == batch.branch_id)
        .order_by(Exam.created_at.desc())
    ).all()

    exam_ids = [e.id for e in branch_exams]
    exam_batches_map: Dict[str, set] = {}
    if exam_ids:
        for eb_eid, eb_bid in db.execute(
            select(ExamBatch.exam_id, ExamBatch.batch_id).where(ExamBatch.exam_id.in_(exam_ids))
        ).all():
            exam_batches_map.setdefault(eb_eid, set()).add(eb_bid)

    applicable_exams: List[Exam] = []
    for ex in branch_exams:
        scope = (getattr(ex, "batch_scope", None) or "ALL").strip().upper()
        if scope in ("SPECIFIC", "BATCHES"):
            allowed = set(exam_batches_map.get(ex.id, set()))
            if not allowed and getattr(ex, "batch_ids", None):
                try:
                    parsed = json.loads(ex.batch_ids)
                    if isinstance(parsed, list):
                        allowed = {str(x).strip() for x in parsed if str(x).strip()}
                except Exception:
                    allowed = {x.strip() for x in str(ex.batch_ids).split(",") if x.strip()}
            if batch.id not in allowed:
                continue
        applicable_exams.append(ex)

    # Load all SUBMITTED rows for this student
    sub_filters = [Submission.student_id == student.id]
    if student.roll_number:
        sub_filters.append(func.upper(Submission.roll_number) == student.roll_number.strip().upper())

    sub_rows = db.execute(
        select(Submission, Exam)
        .options(defer(Submission.stage1_extraction_json))
        .join(Exam, Submission.exam_id == Exam.id)
        .where(or_(*sub_filters), Submission.submission_status == "SUBMITTED")
        .order_by(Submission.created_at.desc())
    ).all()

    seen_exam_ids: set = set()
    deduped_pairs = []
    for s_sub, s_exam in sub_rows:
        if s_sub.exam_id in seen_exam_ids:
            continue
        seen_exam_ids.add(s_sub.exam_id)
        deduped_pairs.append((s_sub, s_exam))

    sub_ids = [s_sub.id for s_sub, _ in deduped_pairs]
    reval_by_sub: Dict[str, Dict[str, Any]] = {}
    if sub_ids:
        rev_rows = db.scalars(
            select(RevaluationRequest)
            .where(RevaluationRequest.submission_id.in_(sub_ids))
            .order_by(RevaluationRequest.requested_at.desc())
        ).all()
        rev_ids = [r.id for r in rev_rows]
        if rev_ids:
            dec_by_req: Dict[str, List[Any]] = {}
            for d in db.scalars(
                select(RevaluationQuestionDecision)
                .where(RevaluationQuestionDecision.request_id.in_(rev_ids))
                .order_by(RevaluationQuestionDecision.resolved_at.asc())
            ).all():
                dec_by_req.setdefault(d.request_id, []).append(d)
            for r in select_preferred_revaluation_requests(rev_rows, dec_by_req):
                if r.submission_id not in reval_by_sub:
                    decisions = dec_by_req.get(r.id, [])
                    progress = question_progress(request_question_tokens(r), decisions)
                    reval_by_sub[r.submission_id] = {
                        "id": r.id,
                        "submission_id": r.submission_id,
                        "student_id": r.student_id,
                        "status": r.status,
                        "student_reason": r.student_reason,
                        "decision": r.decision,
                        "requested_at": r.requested_at,
                        "resolved_at": r.resolved_at,
                        "question_decisions": [serialize_decision(d) for d in decisions],
                        "resolved_question_count": progress["resolved_questions"],
                        "total_question_count": progress["total_questions"],
                        "fully_resolved": progress["fully_resolved"],
                    }

    submissions: List[Dict[str, Any]] = []
    published_pcts: List[float] = []
    published_count = 0
    active_revals_count = 0

    for s_sub, s_exam in deduped_pairs:
        is_pub = bool(s_sub.publication_status == "PUBLISHED" or s_exam.is_published == 1)
        if is_pub:
            published_count += 1
            if s_sub.percentage is not None:
                published_pcts.append(float(s_sub.percentage))
        rev = reval_by_sub.get(s_sub.id)
        if rev and str(rev.get("status") or "").upper() in ("SUBMITTED", "UNDER_REVIEW", "IN_REVIEW", "PENDING") and not rev.get("fully_resolved"):
            active_revals_count += 1

        submissions.append({
            "id": s_sub.id,
            "exam_id": s_sub.exam_id,
            "batch_id": s_sub.batch_id,
            "student_id": s_sub.student_id,
            "student_name": s_sub.student_name,
            "roll_number": s_sub.roll_number,
            "total_awarded_marks": s_sub.total_awarded_marks,
            "max_marks": s_sub.max_marks or s_exam.total_marks,
            "percentage": s_sub.percentage,
            "status": s_sub.status,
            "submission_status": s_sub.submission_status,
            "publication_status": "PUBLISHED" if is_pub else "UNPUBLISHED",
            "is_published": is_pub,
            "exam_is_published": s_exam.is_published or 0,
            "exam_title": s_exam.title,
            "exam_subject": s_exam.subject,
            "exam_date": s_exam.created_at,
            "exam_total_marks": s_exam.total_marks,
            "submitted_at": s_sub.submitted_at,
            "graded_at": s_sub.graded_at,
            "created_at": s_sub.created_at,
            "is_document_purged": bool(s_sub.is_document_purged),
            "student_status": "Results Published" if is_pub else "Under Evaluation",
            "revaluation": rev,
            "is_absent": False,
        })

    # Append synthetic ABSENT entries for closed/published exams the student missed
    unseen_exam_ids = [ex.id for ex in applicable_exams if ex.id not in seen_exam_ids]
    latest_win_by_exam: Dict[str, Any] = {}
    if unseen_exam_ids:
        win_rows = db.execute(
            select(
                SubmissionWindow.exam_id,
                SubmissionWindow.status,
                SubmissionWindow.deadline_at,
                SubmissionWindow.grace_deadline_at,
            )
            .where(SubmissionWindow.exam_id.in_(unseen_exam_ids))
            .order_by(SubmissionWindow.created_at.desc())
        ).all()
        for wr in win_rows:
            if wr.exam_id not in latest_win_by_exam:
                latest_win_by_exam[wr.exam_id] = wr

    absent_count = 0
    for ex in applicable_exams:
        if ex.id in seen_exam_ids:
            continue
        lw = latest_win_by_exam.get(ex.id)
        window_is_open = bool(lw and derive_window_is_open(lw.status, lw.deadline_at, lw.grace_deadline_at))
        has_closed_window = bool(lw is not None and not window_is_open)
        is_closed_or_pub = is_exam_absent_eligible(
            raw_lifecycle=ex.lifecycle_status,
            is_published=bool(ex.is_published == 1),
            window_is_open=window_is_open,
            has_closed_window=has_closed_window,
        )
        if not is_closed_or_pub:
            continue
        absent_count += 1
        submissions.append({
            "id": f"absent_{ex.id}_{student.id}",
            "exam_id": ex.id,
            "batch_id": batch.id,
            "student_id": student.id,
            "student_name": student.full_name,
            "roll_number": student.roll_number,
            "total_awarded_marks": None,
            "max_marks": ex.total_marks,
            "percentage": None,
            "status": "ABSENT",
            "submission_status": "ABSENT",
            "publication_status": "PUBLISHED" if ex.is_published == 1 else "UNPUBLISHED",
            "is_published": bool(ex.is_published == 1),
            "exam_is_published": ex.is_published or 0,
            "exam_title": ex.title,
            "exam_subject": ex.subject,
            "exam_date": ex.created_at,
            "exam_total_marks": ex.total_marks,
            "submitted_at": None,
            "graded_at": None,
            "created_at": ex.created_at,
            "is_document_purged": False,
            "student_status": "Absent",
            "revaluation": None,
            "is_absent": True,
        })

    # Sort newest first by exam_date / created_at
    submissions.sort(key=lambda r: str(r.get("exam_date") or r.get("created_at") or ""), reverse=True)

    submitted_count = len(deduped_pairs)
    total_exams = submitted_count + absent_count
    attendance_pct = round((submitted_count / total_exams) * 100, 1) if total_exams > 0 else 0.0
    average_pct = round(sum(published_pcts) / len(published_pcts), 1) if published_pcts else 0.0

    student_dict = _format_student_dict(student)
    student_dict["google_picture"] = google_picture
    student_dict["parent_registered"] = bool(parent_link)
    student_dict["batch_name"] = batch.name

    return {
        "student": student_dict,
        "summary": {
            "submitted_count": submitted_count,
            "published_count": published_count,
            "absent_count": absent_count,
            "total_exams": total_exams,
            "attendance_pct": attendance_pct,
            "average_pct": average_pct,
            "active_revals_count": active_revals_count,
        },
        "submissions": submissions,
    }


@router.post("/batches/{batch_id}/students")
def add_single_student(
    batch_id: str,
    req: CreateStudentRequest,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db)
):
    # Verify batch exists and branch access
    batch = db.scalar(select(Batch).where(Batch.id == batch_id))
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    if not _verify_batch_access(db, current_user, batch):
        raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another branch/institute.")

    # PaperGrade strictly enforces system-generated unique roll numbers
    allocated = allocate_next_roll_numbers(db, batch.branch_id, count=1)
    clean_roll = allocated[0]

    student_id = f"stu_{uuid.uuid4().hex[:12]}"
    student_id_num = generate_unique_student_id_num(db)
    now = get_iso_now()

    student = Student(
        id=student_id,
        batch_id=batch_id,
        student_id_num=student_id_num,
        roll_number=clean_roll,
        full_name=req.full_name.strip(),
        email=req.email,
        phone=req.phone,
        parent_phone=normalize_phone_number(req.parent_phone),
        account_claimed=0,
        created_at=now,
    )
    db.add(student)

    batch.updated_at = now

    db.commit()

    return {
        "status": "success",
        "id": student_id,
        "student_id_num": student_id_num,
        "roll_number": clean_roll,
        "full_name": req.full_name,
    }


@router.patch("/students/{student_id}")
def update_student(
    student_id: str,
    req: UpdateStudentRequest,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db)
):
    """Update roster identity fields, including the guardian mobile used by the parent portal."""
    from backend.app.db.models import ParentStudent, PasswordResetRequest
    from backend.app.services.portal_cache import PortalStateEpochManager

    student = db.scalar(select(Student).where(Student.id == student_id))
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    batch = db.scalar(select(Batch).where(Batch.id == student.batch_id)) if student.batch_id else None
    if not batch or not _verify_batch_access(db, current_user, batch):
        raise HTTPException(status_code=403, detail="Forbidden: student belongs to another branch/institute.")

    old_name = student.full_name
    old_roll = student.roll_number

    if req.full_name is not None and req.full_name.strip():
        student.full_name = req.full_name.strip()
    if req.email is not None:
        student.email = req.email.strip() or None
    if req.phone is not None:
        student.phone = req.phone.strip() or None

    if req.parent_phone is not None:
        raw = req.parent_phone.strip()
        clean_phone = normalize_phone_number(raw) if raw else None
        if raw and clean_phone is None:
            raise HTTPException(status_code=422, detail="Parent mobile must be a valid 10-digit number.")
        if clean_phone != student.parent_phone and req.unlink_previous_parent:
            # An outdated number must immediately lose read-only access.
            db.execute(
                update(ParentStudent)
                .where(ParentStudent.student_id == student.id)
                .values(is_active=0)
            )
        student.parent_phone = clean_phone

    # Application-level cascade (mirrors PG trigger for SQLite/ORM consistency)
    if student.full_name != old_name or student.roll_number != old_roll:
        db.execute(
            update(Submission)
            .where(Submission.student_id == student.id)
            .values(student_name=student.full_name, roll_number=student.roll_number)
        )
        if student.user_id:
            db.execute(
                update(User)
                .where(User.id == student.user_id)
                .values(full_name=student.full_name)
            )
            db.execute(
                update(TechnicalReport)
                .where(TechnicalReport.user_id == student.user_id)
                .values(user_name=student.full_name, user_roll=student.roll_number)
            )
        db.execute(
            update(PasswordResetRequest)
            .where(
                or_(
                    PasswordResetRequest.roll_number == old_roll,
                    *(
                        [PasswordResetRequest.user_id == student.user_id]
                        if student.user_id
                        else []
                    ),
                )
            )
            .values(student_name=student.full_name, roll_number=student.roll_number)
        )

    db.commit()
    if batch.branch_id and (student.full_name != old_name or student.roll_number != old_roll):
        try:
            from backend.app.db.models.analytics import ExamAnalyticsSnapshot
            db.execute(
                update(ExamAnalyticsSnapshot)
                .where(ExamAnalyticsSnapshot.branch_id == batch.branch_id)
                .values(topic_snapshot_json=None)
            )
            db.commit()
        except Exception:
            pass
    if student.full_name != old_name or student.roll_number != old_roll:
        try:
            from backend.app.services.analytics_service import invalidate_analytics_ram_caches
            invalidate_analytics_ram_caches()
        except Exception:
            pass
    if batch.branch_id:
        PortalStateEpochManager.bump_branch(batch.branch_id)
    return {"status": "success", **_format_student_dict(student)}


@router.post("/batches/{batch_id}/import-parent-phones")
async def import_parent_phones_excel(
    batch_id: str,
    file: UploadFile = File(...),
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
):
    """
    Bulk-assign guardian mobile numbers to students already on a batch roster.

    Expected columns: a roll number column ("Roll Number") and a guardian column
    ("Parent Phone" / "Guardian Mobile"). Rows whose roll number is not on this
    batch, or whose number is invalid, are reported back instead of silently dropped.
    Existing students are never created or deleted by this endpoint.
    """
    from backend.app.db.models import ParentStudent

    if not (file.filename or "").lower().endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="Invalid file format. Please upload an Excel file (.xlsx).")

    batch = db.scalar(select(Batch).where(Batch.id == batch_id))
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    if not _verify_batch_access(db, current_user, batch):
        raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another branch/institute.")

    content = await file.read()
    try:
        rows = await asyncio.to_thread(_parse_excel_sheet_rows, content)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Could not parse Excel spreadsheet: {str(e)}")

    header_row_idx = None
    roll_idx = phone_idx = None
    for idx in range(min(5, len(rows))):
        header = [str(c).strip().lower() if c is not None else "" for c in rows[idx]]
        cand_roll = next((i for i, h in enumerate(header) if "roll" in h or "student id" in h), None)
        cand_phone = next((i for i, h in enumerate(header) if "parent" in h or "guardian" in h), None)
        if cand_roll is not None and cand_phone is not None:
            header_row_idx, roll_idx, phone_idx = idx, cand_roll, cand_phone
            break

    if header_row_idx is None:
        raise HTTPException(
            status_code=400,
            detail="Invalid spreadsheet: expected a 'Roll Number' column and a 'Parent Phone' / 'Guardian Mobile' column.",
        )

    branch = db.scalar(select(Branch).where(Branch.id == batch.branch_id))
    institute = db.scalar(select(Institute).where(Institute.id == branch.institute_id)) if branch else None
    prefix = f"{(institute.code if institute else 'INST').strip().upper()}-{(branch.code if branch else 'BR').strip().upper()}-"

    def _normalized_roll(raw: Any) -> Optional[str]:
        if raw is None:
            return None
        value = str(raw).strip().upper()
        if not value:
            return None
        # A bare sequence number (e.g. "7" or 7.0) is expanded to the branch roll format.
        if value.endswith(".0"):
            value = value[:-2]
        if value.isdigit():
            return f"{prefix}{int(value):03d}"
        return value

    updates: Dict[str, str] = {}
    invalid_rows: List[Dict[str, Any]] = []
    duplicate_rolls: List[Dict[str, Any]] = []

    for row in rows[header_row_idx + 1:]:
        if not row or all(c is None or str(c).strip() == "" for c in row):
            continue
        roll = _normalized_roll(row[roll_idx] if roll_idx < len(row) else None)
        if not roll:
            continue
        raw_phone = row[phone_idx] if phone_idx < len(row) else None
        if raw_phone is None or str(raw_phone).strip() == "":
            # Blank cells never wipe a number that is already on file.
            continue
        clean_phone = normalize_phone_number(str(raw_phone))
        if not clean_phone:
            invalid_rows.append({
                "roll_number": roll,
                "value": str(raw_phone).strip(),
                "reason": "Not a valid 10-digit mobile number",
            })
            continue
        if roll in updates:
            duplicate_rolls.append({
                "roll_number": roll,
                "reason": "Roll number repeated in the uploaded file",
            })
            continue
        updates[roll] = clean_phone

    if not updates and not invalid_rows and not duplicate_rolls:
        raise HTTPException(status_code=400, detail="No parent mobile numbers found in this spreadsheet.")

    students = db.scalars(
        select(Student).where(Student.batch_id == batch_id, Student.roll_number.in_(list(updates.keys())))
    ).all()
    by_roll = {s.roll_number: s for s in students}

    now = get_iso_now()
    updated_count = 0
    unchanged_count = 0
    updated_students: List[Dict[str, Any]] = []
    not_found: List[Dict[str, Any]] = []

    for roll, phone in updates.items():
        student = by_roll.get(roll)
        if not student:
            not_found.append({
                "roll_number": roll,
                "reason": "No student with this roll number in the selected batch",
            })
            continue
        if student.parent_phone == phone:
            unchanged_count += 1
            continue
        if student.parent_phone and student.parent_phone != phone:
            # The outdated number must lose access immediately.
            db.execute(
                update(ParentStudent)
                .where(ParentStudent.student_id == student.id)
                .values(is_active=0)
            )
        student.parent_phone = phone
        updated_count += 1
        updated_students.append({
            "roll_number": roll,
            "full_name": student.full_name,
            "parent_phone": phone,
        })

    batch.updated_at = now
    db.commit()

    return {
        "status": "success",
        "updated_count": updated_count,
        "unchanged_count": unchanged_count,
        "updated_students": updated_students,
        "not_found": not_found,
        "invalid": invalid_rows,
        "duplicate_rolls": duplicate_rolls,
        "message": f"{updated_count} parent mobile number(s) saved.",
    }


def _parse_excel_sheet_rows(content: bytes) -> List[tuple]:
    workbook = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    try:
        sheet = workbook.active
        return list(sheet.iter_rows(values_only=True))
    finally:
        workbook.close()


@router.post("/batches/{batch_id}/import-students")
async def import_students_excel(
    batch_id: str,
    file: UploadFile = File(...),
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    """
    Import student roster from an Excel sheet (.xlsx) (Zero-Hold around file/Excel parsing).
    Automatically allocates sequential, globally unique roll numbers
    under the pattern {INSTITUTE_CODE}-{BRANCH_CODE}-{SEQUENCE:03d}.
    """
    if not file.filename.lower().endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="Invalid file format. Please upload an Excel file (.xlsx).")

    content = await file.read()
    try:
        rows = await asyncio.to_thread(_parse_excel_sheet_rows, content)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Could not parse Excel spreadsheet: {str(e)}")

    if len(rows) < 2:
        raise HTTPException(status_code=400, detail="Excel file is empty or has no data rows.")

    # Locate the actual header row (scan top 5 rows) requiring an explicit Name / Student column
    header_row_idx = None
    roll_idx = name_idx = email_idx = phone_idx = parent_phone_idx = None
    for idx in range(min(5, len(rows))):
        cand_header = [str(c).strip().lower() if c is not None else "" for c in rows[idx]]
        cand_name_idx = next((i for i, h in enumerate(cand_header) if "name" in h or "student" in h), None)
        cand_roll_idx = next((i for i, h in enumerate(cand_header) if "roll" in h or "id" in h), None)
        cand_parent_phone_idx = next(
            (i for i, h in enumerate(cand_header) if "parent" in h or "guardian" in h), None
        )
        if cand_name_idx is not None or (cand_roll_idx is not None and cand_parent_phone_idx is not None):
            header_row_idx = idx
            name_idx = cand_name_idx
            roll_idx = cand_roll_idx
            email_idx = next((i for i, h in enumerate(cand_header) if "email" in h or "mail" in h), None)
            parent_phone_idx = cand_parent_phone_idx
            phone_idx = next(
                (
                    i
                    for i, h in enumerate(cand_header)
                    if ("phone" in h or "mobile" in h)
                    and "parent" not in h
                    and "guardian" not in h
                ),
                None,
            )
            break

    if header_row_idx is None:
        raise HTTPException(
            status_code=400,
            detail="Invalid roster spreadsheet: provide a 'Name' column (for new students) or 'Roll Number' + 'Parent Phone' columns.",
        )

    skipped_duplicates = []
    raw_rows = []
    for row in rows[header_row_idx + 1:]:
        if not row or all(c is None or str(c).strip() == "" for c in row):
            continue
        full_name = ""
        if name_idx is not None and name_idx < len(row) and row[name_idx] is not None:
            full_name = str(row[name_idx]).strip()

        provided_roll = None
        if roll_idx is not None and roll_idx < len(row) and row[roll_idx] is not None:
            cand_roll = str(row[roll_idx]).strip().upper()
            if cand_roll.endswith(".0"):
                cand_roll = cand_roll[:-2]
            if cand_roll and cand_roll.lower() != full_name.lower():
                provided_roll = cand_roll

        # Skip non-student rows (blank names without roll, pure numbers/ranks, date/header artifacts)
        upper_name = full_name.upper()
        if (
            (not full_name and not provided_roll)
            or (full_name and (full_name.isdigit() or upper_name in ("RANK", "SR NO", "SR. NO.", "S.NO", "NAME", "STUDENT", "STUDENT NAME") or upper_name.startswith("DATE:")))
        ):
            continue

        email = str(row[email_idx]).strip() if email_idx is not None and email_idx < len(row) and row[email_idx] is not None else None
        phone = str(row[phone_idx]).strip() if phone_idx is not None and phone_idx < len(row) and row[phone_idx] is not None else None
        parent_phone_raw = (
            str(row[parent_phone_idx]).strip()
            if parent_phone_idx is not None and parent_phone_idx < len(row) and row[parent_phone_idx] is not None
            else None
        )
        raw_rows.append({
            "full_name": full_name,
            "email": email,
            "phone": phone,
            "parent_phone": normalize_phone_number(parent_phone_raw),
            "roll_number": provided_roll,
        })

    if not raw_rows:
        raise HTTPException(status_code=400, detail="Excel file has no valid student rows.")

    with get_session() as db:
        batch = db.scalar(select(Batch).where(Batch.id == batch_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found")
        if not _verify_batch_access(db, current_user, batch):
            raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another branch/institute.")

        rows_needing_rolls = [r for r in raw_rows if not r.get("roll_number")]
        allocated_rolls = allocate_next_roll_numbers(db, batch.branch_id, count=len(rows_needing_rolls)) if rows_needing_rolls else []
        alloc_iter = iter(allocated_rolls)

        branch = db.scalar(select(Branch).where(Branch.id == batch.branch_id))
        institute = db.scalar(select(Institute).where(Institute.id == branch.institute_id)) if branch else None
        inst_code = (institute.code if institute else "INST").strip().upper()
        branch_code = branch.code.strip().upper() if branch else "BR"
        prefix = f"{inst_code}-{branch_code}-"

        resolved_rows = []
        highest_seq = getattr(branch, "last_roll_sequence", 0) or 0

        for row_data in raw_rows:
            r_num = row_data.get("roll_number")
            if not r_num:
                r_num = next(alloc_iter)
            else:
                r_num = str(r_num).strip().upper()
                if r_num.isdigit():
                    r_num = f"{prefix}{int(r_num):03d}"
                try:
                    num = int(r_num.split("-")[-1])
                    if num > highest_seq:
                        highest_seq = num
                except ValueError:
                    pass
            resolved_rows.append((r_num, row_data))

        candidate_rolls = [r_num for r_num, _ in resolved_rows]
        existing_students = db.execute(
            select(Student.id, Student.roll_number).where(Student.roll_number.in_(candidate_rolls))
        ).all()
        existing_roll_map = {row.roll_number: row.id for row in existing_students}

        valid_rows = []
        updated_parent_phones = 0
        seen_in_file: set[str] = set()
        from backend.app.db.models import ParentStudent
        for r_num, row_data in resolved_rows:
            if r_num in existing_roll_map:
                if row_data.get("parent_phone"):
                    existing_stu = db.scalar(
                        select(Student)
                        .where(Student.id == existing_roll_map[r_num])
                        .where(Student.batch_id == batch_id)
                    )
                    if existing_stu:
                        new_phone = row_data["parent_phone"]
                        if existing_stu.parent_phone and existing_stu.parent_phone != new_phone:
                            db.execute(
                                update(ParentStudent)
                                .where(ParentStudent.student_id == existing_stu.id)
                                .values(is_active=0)
                            )
                        existing_stu.parent_phone = new_phone
                        updated_parent_phones += 1
                        continue
                skipped_duplicates.append({
                    "roll_number": r_num,
                    "full_name": row_data["full_name"],
                    "reason": f"Roll number already exists (Student ID: {existing_roll_map[r_num]})"
                })
            elif not row_data.get("full_name"):
                skipped_duplicates.append({
                    "roll_number": r_num,
                    "full_name": "",
                    "reason": "Roll number not found and Name is missing for new student",
                })
            elif r_num in seen_in_file:
                skipped_duplicates.append({
                    "roll_number": r_num,
                    "full_name": row_data["full_name"],
                    "reason": "Duplicate roll number within uploaded Excel file",
                })
            else:
                seen_in_file.add(r_num)
                valid_rows.append((r_num, row_data))

        needed_count = len(valid_rows)
        avail_id_nums: List[str] = []
        chosen_ids: set[str] = set()
        while len(avail_id_nums) < needed_count:
            remaining = needed_count - len(avail_id_nums)
            candidate_pool: set[str] = set()
            while len(candidate_pool) < max(remaining * 2, 16):
                cand = str(random.randint(100000, 999999))
                if cand not in chosen_ids:
                    candidate_pool.add(cand)
            colliding = set(
                db.scalars(
                    select(Student.student_id_num).where(Student.student_id_num.in_(list(candidate_pool)))
                ).all()
            )
            fresh = [cid for cid in candidate_pool - colliding if cid not in chosen_ids]
            chosen_ids.update(fresh)
            avail_id_nums.extend(fresh)

        imported_students = []
        new_student_objs = []
        now = get_iso_now()

        for idx, (r_num, row_data) in enumerate(valid_rows):
            student_id = f"stu_{uuid.uuid4().hex[:12]}"
            student_id_num = avail_id_nums[idx]

            student = Student(
                id=student_id,
                batch_id=batch_id,
                student_id_num=student_id_num,
                roll_number=r_num,
                full_name=row_data["full_name"],
                email=row_data.get("email"),
                phone=row_data.get("phone"),
                parent_phone=row_data.get("parent_phone"),
                account_claimed=0,
                created_at=now,
            )
            new_student_objs.append(student)

            imported_students.append({
                "student_id": student_id,
                "student_id_num": student_id_num,
                "roll_number": r_num,
                "full_name": row_data["full_name"],
            })

        if new_student_objs:
            db.add_all(new_student_objs)

        if branch and highest_seq > (getattr(branch, "last_roll_sequence", 0) or 0):
            branch.last_roll_sequence = highest_seq

        batch.updated_at = now
        db.commit()

    return {
        "status": "success",
        "batch_id": batch_id,
        "imported_count": len(imported_students),
        "updated_parent_phones_count": updated_parent_phones,
        "skipped_duplicates_count": len(skipped_duplicates),
        "skipped_duplicates": skipped_duplicates,
        "students": imported_students,
    }


class BatchUpdateRequest(BaseModel):
    name: Optional[str] = None
    academic_year: Optional[str] = None


@router.patch("/batches/{batch_id}")
def update_batch(
    batch_id: str,
    req: BatchUpdateRequest,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
):
    batch = db.scalar(select(Batch).where(Batch.id == batch_id))
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    if not _verify_batch_access(db, current_user, batch):
        raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another branch/institute.")

    if req.name is not None and req.name.strip():
        batch.name = req.name.strip()
    if req.academic_year is not None and req.academic_year.strip():
        batch.academic_year = req.academic_year.strip()
    db.commit()
    db.refresh(batch)
    return {
        "status": "success",
        "id": batch.id,
        "name": batch.name,
        "academic_year": batch.academic_year,
    }


@router.delete("/batches/{batch_id}")
def delete_batch(
    batch_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db)
):
    batch = db.scalar(select(Batch).where(Batch.id == batch_id))
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    if not _verify_batch_access(db, current_user, batch):
        raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another branch/institute.")

    db.execute(
        update(Student)
        .where(Student.batch_id == batch_id)
        .values(invite_link_id=None)
    )
    db.execute(
        update(KbDocument)
        .where(KbDocument.batch_id == batch_id)
        .values(batch_id=None)
    )
    db.execute(delete(BatchInviteLink).where(BatchInviteLink.batch_id == batch_id))
    db.delete(batch)
    db.commit()
    return {"status": "success", "message": "Batch deleted successfully"}


@router.delete("/batches/{batch_id}/students/{student_id}")
def delete_student_from_batch(
    batch_id: str,
    student_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db)
):
    batch = db.scalar(select(Batch).where(Batch.id == batch_id))
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    if not _verify_batch_access(db, current_user, batch):
        raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another branch/institute.")

    student = db.scalar(select(Student).where(Student.id == student_id, Student.batch_id == batch_id))
    if student:
        user_id_to_clean = student.user_id
        db.delete(student)
        if user_id_to_clean:
            db.execute(delete(User).where(User.id == user_id_to_clean, User.role == "STUDENT"))
            invalidate_user_auth_cache(user_id_to_clean)
        db.commit()

    return {"status": "success", "message": "Student removed successfully"}


def _chunked_delete_orm(db: Session, model, column, ids: List[str], chunk_size: int = 500):
    """Helper to safely execute DELETE queries in chunks."""
    if not ids:
        return
    for i in range(0, len(ids), chunk_size):
        chunk = ids[i : i + chunk_size]
        db.execute(delete(model).where(column.in_(chunk)))


def purge_institute_cascade(
    db: Session,
    institute_id: str,
    caller_email: Optional[str] = None
) -> Dict[str, Any]:
    """
    Permanently delete an entire coaching institute and cascade delete everything under it:
    - Branches and Subjects
    - Batches and Students
    - Staff/Branch Manager and Student user accounts (strictly excludes ROOT_ADMIN)
    - Exams, Exam Batches, Submission Windows, Rubrics
    - Submissions, Answers, Criterion Scores, Answer Regions, Evaluation Queue, Revaluations
    - Cloudinary and Object Storage assets
    """
    if institute_id == PROD_INSTITUTE_ID:
        raise HTTPException(status_code=403, detail="Forbidden: Production institute CATCH 25 is permanently protected.")

    # 1. Verify institute exists
    inst = db.scalar(select(Institute).where(Institute.id == institute_id))
    if not inst:
        raise HTTPException(status_code=404, detail="Institute not found")
    if (inst.code or "").strip().upper() == "C25":
        raise HTTPException(status_code=403, detail="Forbidden: Production institute CATCH 25 is permanently protected.")
    inst_name = inst.name
    inst_code = inst.code

    # 2. Collect Branch IDs
    branch_ids = db.scalars(select(Branch.id).where(Branch.institute_id == institute_id)).all()

    # 3. Collect Batch IDs
    batch_ids = []
    if branch_ids:
        batch_ids = db.scalars(select(Batch.id).where(Batch.branch_id.in_(branch_ids))).all()

    # 4. Collect Exams
    exam_ids_set = set()
    exams_list = []

    inst_exams = db.scalars(select(Exam).where(Exam.institute_id == institute_id)).all()
    for ex in inst_exams:
        exam_ids_set.add(ex.id)
        exams_list.append({
            "id": ex.id,
            "title": ex.title,
            "question_paper_path": ex.question_paper_path,
            "answer_key_path": ex.answer_key_path,
        })

    if branch_ids:
        br_exams = db.scalars(select(Exam).where(Exam.branch_id.in_(branch_ids))).all()
        for ex in br_exams:
            if ex.id not in exam_ids_set:
                exam_ids_set.add(ex.id)
                exams_list.append({
                    "id": ex.id,
                    "title": ex.title,
                    "question_paper_path": ex.question_paper_path,
                    "answer_key_path": ex.answer_key_path,
                })

    if batch_ids:
        linked_exam_ids = db.scalars(
            select(ExamBatch.exam_id).where(ExamBatch.batch_id.in_(batch_ids)).distinct()
        ).all()
        new_linked = [eid for eid in linked_exam_ids if eid not in exam_ids_set]
        if new_linked:
            additional_exams = db.scalars(select(Exam).where(Exam.id.in_(new_linked))).all()
            for ex in additional_exams:
                if ex.id not in exam_ids_set:
                    exam_ids_set.add(ex.id)
                    exams_list.append({
                        "id": ex.id,
                        "title": ex.title,
                        "question_paper_path": ex.question_paper_path,
                        "answer_key_path": ex.answer_key_path,
                    })

    exam_ids_list = list(exam_ids_set)

    # 5. Collect Students & user IDs
    student_ids = []
    student_user_ids = []
    if batch_ids:
        stu_records = db.execute(
            select(Student.id, Student.user_id).where(Student.batch_id.in_(batch_ids))
        ).all()
        for s_id, u_id in stu_records:
            student_ids.append(s_id)
            if u_id:
                student_user_ids.append(u_id)

    # 6. Collect Submissions
    sub_ids_set = set()
    subs_list = []

    def _add_submissions(submissions_query_res):
        for sub in submissions_query_res:
            if sub.id not in sub_ids_set:
                sub_ids_set.add(sub.id)
                subs_list.append({
                    "id": sub.id,
                    "exam_id": sub.exam_id,
                    "original_file_path": sub.original_file_path,
                    "canonical_pdf_path": sub.canonical_pdf_path,
                    "annotated_pdf_path": sub.annotated_pdf_path,
                })

    if exam_ids_list:
        _add_submissions(db.scalars(select(Submission).where(Submission.exam_id.in_(exam_ids_list))).all())

    if batch_ids:
        _add_submissions(db.scalars(select(Submission).where(Submission.batch_id.in_(batch_ids))).all())

    if student_ids:
        _add_submissions(db.scalars(select(Submission).where(Submission.student_id.in_(student_ids))).all())

    sub_ids_list = list(sub_ids_set)

    # 7. Collect User Accounts to delete (STRICTLY exclude ROOT_ADMIN)
    user_ids_to_delete = set()
    for u in db.scalars(select(User).where(User.institute_id == institute_id)).all():
        if u.role != "ROOT_ADMIN":
            user_ids_to_delete.add(u.id)

    if branch_ids:
        for u in db.scalars(select(User).where(User.branch_id.in_(branch_ids))).all():
            if u.role != "ROOT_ADMIN":
                user_ids_to_delete.add(u.id)

    if student_user_ids:
        stu_users = db.scalars(
            select(User.id).where(User.id.in_(student_user_ids), User.role != "ROOT_ADMIN")
        ).all()
        user_ids_to_delete.update(stu_users)

    user_ids_list = list(user_ids_to_delete)

    # 8. Technical report screenshots
    report_files_to_delete = []
    tr_conds = []
    if user_ids_list:
        tr_conds.append(TechnicalReport.user_id.in_(user_ids_list))
    if branch_ids:
        tr_conds.append(TechnicalReport.branch_id.in_(branch_ids))
    if tr_conds:
        for tr in db.scalars(select(TechnicalReport).where(or_(*tr_conds))).all():
            if tr.screenshots_json:
                try:
                    shots = json.loads(tr.screenshots_json)
                    for s_file in shots:
                        report_files_to_delete.append((tr.id, s_file))
                except Exception:
                    pass

    # Atomic bottom-up cascade deletion via ORM FIRST (release DB before WAN storage cleanup)
    if sub_ids_list:
        ans_ids = db.scalars(select(Answer.id).where(Answer.submission_id.in_(sub_ids_list))).all()
        if ans_ids:
            _chunked_delete_orm(db, CriterionScore, CriterionScore.answer_id, ans_ids)
            _chunked_delete_orm(db, AnswerRegion, AnswerRegion.answer_id, ans_ids)
        _chunked_delete_orm(db, Answer, Answer.submission_id, sub_ids_list)

    if sub_ids_list:
        _chunked_delete_orm(db, EvaluationQueue, EvaluationQueue.submission_id, sub_ids_list)
        _chunked_delete_orm(db, RevaluationRequest, RevaluationRequest.submission_id, sub_ids_list)
        _chunked_delete_orm(db, ExperimentBenchmark, ExperimentBenchmark.submission_id, sub_ids_list)
        _chunked_delete_orm(db, ApiUsageEvent, ApiUsageEvent.submission_id, sub_ids_list)
        _chunked_delete_orm(db, Submission, Submission.id, sub_ids_list)

    if exam_ids_list:
        _chunked_delete_orm(db, EvaluationQueue, EvaluationQueue.exam_id, exam_ids_list)
        _chunked_delete_orm(db, RevaluationRequest, RevaluationRequest.exam_id, exam_ids_list)
        _chunked_delete_orm(db, ExperimentBenchmark, ExperimentBenchmark.exam_id, exam_ids_list)
        _chunked_delete_orm(db, ApiUsageEvent, ApiUsageEvent.exam_id, exam_ids_list)
        _chunked_delete_orm(db, Submission, Submission.exam_id, exam_ids_list)
        _chunked_delete_orm(db, RubricVersion, RubricVersion.exam_id, exam_ids_list)
        _chunked_delete_orm(db, SubmissionWindow, SubmissionWindow.exam_id, exam_ids_list)
        _chunked_delete_orm(db, ExamBatch, ExamBatch.exam_id, exam_ids_list)
        _chunked_delete_orm(db, Exam, Exam.id, exam_ids_list)

    if branch_ids:
        _chunked_delete_orm(db, SubmissionWindow, SubmissionWindow.branch_id, branch_ids)
        _chunked_delete_orm(db, Exam, Exam.branch_id, branch_ids)

    if batch_ids:
        _chunked_delete_orm(db, ExamBatch, ExamBatch.batch_id, batch_ids)
        _chunked_delete_orm(db, ApiUsageEvent, ApiUsageEvent.batch_id, batch_ids)
        _chunked_delete_orm(db, Student, Student.batch_id, batch_ids)
        _chunked_delete_orm(db, BatchInviteLink, BatchInviteLink.batch_id, batch_ids)
        _chunked_delete_orm(db, Batch, Batch.id, batch_ids)

    if student_ids:
        _chunked_delete_orm(db, RevaluationRequest, RevaluationRequest.student_id, student_ids)
        _chunked_delete_orm(db, Student, Student.id, student_ids)

    if branch_ids:
        _chunked_delete_orm(db, BatchInviteLink, BatchInviteLink.branch_id, branch_ids)
    db.execute(delete(BatchInviteLink).where(BatchInviteLink.institute_id == institute_id))

    if user_ids_list:
        from backend.app.db.models.auth import PasswordResetRequest
        _chunked_delete_orm(db, PasswordResetRequest, PasswordResetRequest.user_id, user_ids_list)
        _chunked_delete_orm(db, PushSubscription, PushSubscription.user_id, user_ids_list)
        _chunked_delete_orm(db, Notification, Notification.user_id, user_ids_list)
        _chunked_delete_orm(db, TechnicalReport, TechnicalReport.user_id, user_ids_list)
        _chunked_delete_orm(db, AuditLog, AuditLog.user_id, user_ids_list)

    if branch_ids:
        _chunked_delete_orm(db, TechnicalReport, TechnicalReport.branch_id, branch_ids)

    # Detach ROOT_ADMIN references if tied to institute/branch
    db.execute(
        update(User)
        .where(User.institute_id == institute_id, User.role == "ROOT_ADMIN")
        .values(institute_id=None, branch_id=None)
    )
    if branch_ids:
        db.execute(
            update(User)
            .where(User.branch_id.in_(branch_ids), User.role == "ROOT_ADMIN")
            .values(institute_id=None, branch_id=None)
        )

    if user_ids_list:
        _chunked_delete_orm(db, User, User.id, user_ids_list)
        for uid in user_ids_list:
            invalidate_user_auth_cache(uid)

    db.execute(delete(Subject).where(Subject.institute_id == institute_id))
    if branch_ids:
        db.execute(delete(Subject).where(Subject.branch_id.in_(branch_ids)))
        db.execute(delete(Branch).where(Branch.id.in_(branch_ids)))

    # Collect & delete ONLY institute-private KB docs/chunks + grant rows (never GLOBAL or LIBRARY)
    kb_storage_keys = [
        k
        for k in db.scalars(
            select(KbDocument.storage_key).where(
                KbDocument.institute_id == institute_id,
                KbDocument.visibility == "INSTITUTE",
                KbDocument.storage_key.isnot(None),
            )
        ).all()
        if k
    ]
    db.execute(
        delete(KbDocumentInstitute).where(
            KbDocumentInstitute.institute_id == institute_id
        )
    )
    private_kb_doc_ids = list(
        db.scalars(
            select(KbDocument.id).where(
                KbDocument.institute_id == institute_id,
                KbDocument.visibility == "INSTITUTE",
            )
        ).all()
    )
    if private_kb_doc_ids:
        _chunked_delete_orm(db, KbFigure, KbFigure.document_id, private_kb_doc_ids)
        _chunked_delete_orm(db, KbChunk, KbChunk.document_id, private_kb_doc_ids)
        _chunked_delete_orm(db, KbDocument, KbDocument.id, private_kb_doc_ids)

    db.execute(delete(InstituteSettings).where(InstituteSettings.institute_id == institute_id))
    db.delete(inst)
    db.commit()

    # Delete storage assets strictly after DB commit
    storage = get_storage_service()
    deleted_files_count = 0
    for kb_key in kb_storage_keys:
        try:
            storage.delete_file(kb_key)
            deleted_files_count += 1
        except Exception as e:
            logger.warning(f"Failed to delete KB cloud file {kb_key}: {e}")
    try:
        deleted_files_count += storage.delete_prefix(f"kb/{institute_id}/")
    except Exception as e:
        logger.warning(f"Failed to delete institute KB prefix kb/{institute_id}/: {e}")
    for sub in subs_list:
        s_id = sub["id"]
        for path_key in [sub.get("original_file_path"), sub.get("canonical_pdf_path"), sub.get("annotated_pdf_path"), f"exports/{s_id}_annotated.pdf"]:
            if path_key:
                try:
                    storage.delete_file(path_key)
                    deleted_files_count += 1
                except Exception as e:
                    logger.warning(f"Failed to delete submission cloud file {path_key}: {e}")

        local_sub_dir = settings.DATA_DIR / "uploads" / "submissions" / s_id
        if local_sub_dir.exists():
            shutil.rmtree(local_sub_dir, ignore_errors=True)
        for render_sub_dir in (settings.RENDERS_DIR / s_id, settings.RENDERS_DIR / f"sub_{s_id}"):
            if render_sub_dir.exists():
                shutil.rmtree(render_sub_dir, ignore_errors=True)
        annotated_pdf = settings.EXPORTS_DIR / f"{s_id}_annotated.pdf"
        if annotated_pdf.exists():
            annotated_pdf.unlink(missing_ok=True)

    for ex in exams_list:
        ex_id = ex["id"]
        for art_key in [
            ex.get("question_paper_path"),
            ex.get("answer_key_path"),
            f"exams/{ex_id}/question_paper.pdf",
            f"exams/{ex_id}/answer_key.pdf",
        ]:
            if art_key:
                try:
                    storage.delete_file(art_key)
                    deleted_files_count += 1
                except Exception as e:
                    logger.warning(f"Failed to delete exam cloud file {art_key}: {e}")

        try:
            deleted_files_count += storage.delete_prefix(f"submissions/{ex_id}/")
            deleted_files_count += storage.delete_prefix(f"exams/{ex_id}/")
            deleted_files_count += storage.delete_prefix(f"renders/exam_{ex_id}_")
        except Exception as e:
            logger.warning(f"Failed to delete exam cloud prefixes {ex_id}: {e}")

        local_exam_dir = settings.UPLOADS_DIR / f"exam_{ex_id}"
        if local_exam_dir.exists():
            shutil.rmtree(local_exam_dir, ignore_errors=True)
        for clean_art in ["question-paper", "answer-key"]:
            r_dir = settings.RENDERS_DIR / f"exam_{ex_id}_{clean_art}"
            if r_dir.exists():
                shutil.rmtree(r_dir, ignore_errors=True)

    for rep_id, filename in report_files_to_delete:
        try:
            storage.delete_file(f"reports/{rep_id}/{filename}")
            deleted_files_count += 1
        except Exception:
            pass
        local_rep_file = settings.REPORTS_DIR / filename
        if local_rep_file.exists():
            local_rep_file.unlink(missing_ok=True)

    by_who = caller_email or "System/RetentionDaemon"
    logger.info(
        f"Institute '{inst_name}' ({institute_id}) and all cascaded entities permanently deleted by {by_who}."
    )

    return {
        "status": "success",
        "message": f"Institute '{inst_name}' ({inst_code}) and all associated branches, batches, exams, submissions, evaluation scores, and cloud files have been permanently deleted.",
        "institute_id": institute_id,
        "deleted_branches_count": len(branch_ids),
        "deleted_batches_count": len(batch_ids),
        "deleted_exams_count": len(exam_ids_list),
        "deleted_submissions_count": len(subs_list),
        "deleted_students_count": len(student_ids),
        "deleted_users_count": len(user_ids_list),
        "deleted_files_count": deleted_files_count,
    }


@router.delete("/institutes/{institute_id}")
def delete_institute(
    institute_id: str,
    permanent: bool = Query(False, description="Set to true to permanently delete immediately, bypassing 7-day recovery grace period"),
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db)
):
    """
    Delete an institute.
    By default (permanent=False), soft-deletes the institute for 7 days.
    If permanent=True, permanently purges the institute and all its cascaded entities.
    """
    if institute_id == PROD_INSTITUTE_ID:
        raise HTTPException(status_code=403, detail="Forbidden: Production institute CATCH 25 cannot be deleted.")

    inst = db.scalar(select(Institute).where(Institute.id == institute_id))
    if not inst:
        raise HTTPException(status_code=404, detail="Institute not found")
    if (inst.code or "").strip().upper() == "C25":
        raise HTTPException(status_code=403, detail="Forbidden: Production institute CATCH 25 cannot be deleted.")

    if permanent:
        res = purge_institute_cascade(db, institute_id, caller_email=current_user.get("email"))
        _invalidate_tenancy_caches()
        return res

    now = get_iso_now()
    inst.is_deleted = 1
    inst.deleted_at = now
    db.commit()
    _invalidate_tenancy_caches()

    logger.info(f"Institute '{inst.name}' ({institute_id}) soft-deleted by {current_user.get('email')} (7-day recovery grace period).")
    return {
        "status": "soft_deleted",
        "message": f"Institute '{inst.name}' ({inst.code}) has been soft-deleted. It can be recovered within 7 days, after which it will be permanently deleted.",
        "institute_id": institute_id,
        "deleted_at": now,
        "recovery_window_days": 7
    }


@router.post("/institutes/{institute_id}/restore")
def restore_institute(
    institute_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db)
):
    """Restore a soft-deleted institute within the 7-day recovery grace period."""
    inst = db.scalar(select(Institute).where(Institute.id == institute_id))
    if not inst:
        raise HTTPException(status_code=404, detail="Institute not found")

    if not inst.is_deleted:
        return {
            "status": "already_active",
            "message": f"Institute '{inst.name}' is already active.",
            "institute": _format_institute_dict(inst)
        }

    inst.is_deleted = 0
    inst.deleted_at = None
    db.commit()
    _invalidate_tenancy_caches()

    logger.info(f"Institute '{inst.name}' ({institute_id}) restored by {current_user.get('email')}.")
    return {
        "status": "restored",
        "message": f"Institute '{inst.name}' ({inst.code}) has been restored successfully.",
        "institute": _format_institute_dict(inst)
    }
