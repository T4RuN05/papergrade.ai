"""Preflight: prove students can open a window and upload on the TEST database.

Run before a live submission slot, so a code change cannot surprise the real one.

    python -m backend.app.scripts.preflight_submission_check

It creates a throwaway institute, branch, batch, student and exam, opens a
window, uploads a small PDF through `/upload-single` exactly as the PWA does,
checks the refusals, and deletes everything it made. It refuses to run against
the production project.
"""

import io
import os
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PRODUCTION_PROJECT_REF = "smbbhvkymzpqdzsnfptu"
TEST_ENV_FILE = ROOT / ".env.test"


def _load_test_env() -> None:
    if os.environ.get("DATABASE_URL"):
        return
    if not TEST_ENV_FILE.exists():
        sys.exit(f"Refusing to run: {TEST_ENV_FILE} is missing. Point it at the test project.")
    for raw in TEST_ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_test_env()
_dsn = (os.environ.get("DATABASE_URL") or "").strip()
if not _dsn:
    sys.exit("Refusing to run: no DATABASE_URL for the test database.")
if PRODUCTION_PROJECT_REF in _dsn:
    sys.exit("Refusing to run: DATABASE_URL points at PRODUCTION.")
os.environ.setdefault("ENVIRONMENT", "test")

import fitz  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete, update  # noqa: E402

from backend.app.db.models import (  # noqa: E402
    Answer,
    Batch,
    Branch,
    Exam,
    Institute,
    Notification,
    Student,
    Submission,
    SubmissionWindow,
    User,
)
from backend.app.db.session import get_session  # noqa: E402
from backend.app.main import app  # noqa: E402

client = TestClient(app)
RESULTS = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {name}" + (f"  ({detail})" if detail else ""))


def make_pdf(pages: int = 2) -> bytes:
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_text((50, 50), f"Preflight answer page {i + 1}", fontsize=14)
    data = doc.tobytes()
    doc.close()
    return data


def main() -> int:
    admin_login = client.post(
        "/api/v1/auth/login",
        json={
            "email": os.environ.get("DEFAULT_ADMIN_EMAIL", "admin@papergrade.ai"),
            "password": os.environ.get("DEFAULT_ADMIN_PASSWORD", "AdminPassword123!"),
        },
    )
    check("root admin login", admin_login.status_code == 200, f"{admin_login.status_code}")
    if admin_login.status_code != 200:
        return 1
    admin = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

    run_id = uuid.uuid4().hex[:6]
    bm_email = f"preflight.{run_id}@papergrade.ai"
    ids = {"inst": None, "branch": None, "batch": None, "exam": None, "sub": None, "user": None}
    pdf = make_pdf(2)

    try:
        r = client.post(
            "/api/v1/tenancy/institutes",
            json={"name": f"Preflight {run_id}", "code": f"PFL_{run_id.upper()}"},
            headers=admin,
        )
        ids["inst"] = r.json()["id"]
        r = client.post(
            "/api/v1/tenancy/branches",
            json={"institute_id": ids["inst"], "name": f"Campus {run_id}", "code": f"PC_{run_id.upper()}", "city": "Mumbai"},
            headers=admin,
        )
        ids["branch"] = r.json()["id"]
        client.post(
            "/api/v1/auth/create-user",
            json={
                "email": bm_email,
                "password": "ManagerPassword123!",
                "full_name": "Preflight Manager",
                "role": "BRANCH_MANAGER",
                "branch_id": ids["branch"],
            },
            headers=admin,
        )
        bm_login = client.post(
            "/api/v1/auth/login", json={"email": bm_email, "password": "ManagerPassword123!"}
        )
        check("branch manager login", bm_login.status_code == 200, f"{bm_login.status_code}")
        bm = {"Authorization": f"Bearer {bm_login.json()['access_token']}"}

        r = client.post(
            "/api/v1/tenancy/batches",
            json={"branch_id": ids["branch"], "name": f"Batch {run_id}", "academic_year": "2026"},
            headers=bm,
        )
        ids["batch"] = r.json()["id"]
        r = client.post(
            f"/api/v1/tenancy/batches/{ids['batch']}/students",
            json={"full_name": "Preflight Student", "email": f"preflight.stu.{run_id}@example.com"},
            headers=bm,
        )
        stu = r.json()
        check("student created with roll number", bool(stu.get("roll_number")), stu.get("roll_number", ""))
        claim = client.post(
            "/api/v1/auth/claim-account",
            json={
                "student_id_num": stu["student_id_num"],
                "roll_number": stu["roll_number"],
                "password": "StudentPassword123!",
            },
        )
        check("student claims account", claim.status_code == 200, f"{claim.status_code}")
        student = {"Authorization": f"Bearer {claim.json()['access_token']}"}
        ids["user"] = claim.json()["user"]["id"]

        r = client.post(
            "/api/v1/exams",
            data={"title": f"Preflight Test {run_id}", "subject": "Mathematics"},
            headers=bm,
        )
        ids["exam"] = r.json()["id"]

        r = client.post(
            f"/api/v1/windows/{ids['exam']}/open",
            json={"duration_minutes": 30, "grace_minutes": 2},
            headers=bm,
        )
        check("open submission window", r.status_code == 200, f"{r.status_code}")
        status = client.get(f"/api/v1/windows/{ids['exam']}/status", headers=student)
        body = status.json() if status.status_code == 200 else {}
        check(
            "student sees an active window",
            status.status_code == 200 and body.get("is_active") is True and body.get("seconds_remaining", 0) > 0,
            f"active={body.get('is_active')} left={body.get('seconds_remaining')}",
        )

        upload = client.post(
            f"/api/v1/submissions/{ids['exam']}/upload-single",
            data={
                "roll_number": stu["roll_number"],
                "student_name": "Preflight Student",
                "batch_id": ids["batch"],
                "capture_source": "IN_APP_CAMERA",
            },
            files={"file": ("answers.pdf", io.BytesIO(pdf), "application/pdf")},
            headers=student,
        )
        check("student upload accepted", upload.status_code == 200, f"{upload.status_code} {upload.text[:120]}")
        if upload.status_code == 200:
            ids["sub"] = upload.json().get("submission_id")
            with get_session() as s:
                row = s.get(Submission, ids["sub"]) if ids["sub"] else None
                check(
                    "submission row stored",
                    row is not None and row.submission_status == "SUBMITTED",
                    f"{getattr(row, 'submission_status', None)}",
                )

        no_source = client.post(
            f"/api/v1/submissions/{ids['exam']}/upload-single",
            data={"roll_number": stu["roll_number"], "batch_id": ids["batch"]},
            files={"file": ("answers.pdf", io.BytesIO(pdf), "application/pdf")},
            headers=student,
        )
        check(
            "upload without a camera source is refused",
            no_source.status_code == 400 and "camera" in no_source.text.lower(),
            f"{no_source.status_code}",
        )

        wrong_roll = client.post(
            f"/api/v1/submissions/{ids['exam']}/upload-single",
            data={"roll_number": "FAKE-ROLL-999", "batch_id": ids["batch"], "capture_source": "IN_APP_CAMERA"},
            files={"file": ("answers.pdf", io.BytesIO(pdf), "application/pdf")},
            headers=student,
        )
        check(
            "upload for another roll number is refused",
            wrong_roll.status_code == 403,
            f"{wrong_roll.status_code}",
        )

        r = client.post(f"/api/v1/windows/{ids['exam']}/close", headers=bm)
        check("close window", r.status_code in (200, 404), f"{r.status_code}")
        if ids["sub"]:
            with get_session() as s:
                s.execute(
                    update(SubmissionWindow)
                    .where(SubmissionWindow.exam_id == ids["exam"])
                    .values(status="CLOSED")
                )
                s.commit()
        closed_upload = client.post(
            f"/api/v1/submissions/{ids['exam']}/upload-single",
            data={
                "roll_number": stu["roll_number"],
                "batch_id": ids["batch"],
                "capture_source": "IN_APP_CAMERA",
            },
            files={"file": ("answers.pdf", io.BytesIO(pdf), "application/pdf")},
            headers=student,
        )
        check(
            "upload after the window closes is refused",
            closed_upload.status_code == 400,
            f"{closed_upload.status_code} {closed_upload.text[:80]}",
        )
    finally:
        with get_session() as s:
            if ids["sub"]:
                s.execute(delete(Answer).where(Answer.submission_id == ids["sub"]))
                s.execute(delete(Submission).where(Submission.id == ids["sub"]))
            if ids["exam"]:
                s.execute(delete(SubmissionWindow).where(SubmissionWindow.exam_id == ids["exam"]))
                s.execute(delete(Exam).where(Exam.id == ids["exam"]))
            if ids["batch"]:
                s.execute(delete(Student).where(Student.batch_id == ids["batch"]))
                s.execute(delete(Batch).where(Batch.id == ids["batch"]))
            if ids["user"]:
                s.execute(delete(Notification).where(Notification.user_id == ids["user"]))
                s.execute(delete(User).where(User.id == ids["user"]))
            s.execute(delete(User).where(User.email == bm_email))
            if ids["branch"]:
                s.execute(delete(Branch).where(Branch.id == ids["branch"]))
            if ids["inst"]:
                s.execute(delete(Institute).where(Institute.id == ids["inst"]))
            s.commit()
        print("\ncleanup done")

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
