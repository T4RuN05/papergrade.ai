"""End-to-end Playwright verification for Student Safe Camera (InAppCameraModal)
and regression verification of the primary native <input capture="environment"> flow.

Uses strictly mocked API responses (zero production/CATCH 25 traffic) and
Chromium's fake media stream for real getUserMedia -> canvas -> JPEG -> PDF -> upload testing.
"""

import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from playwright.sync_api import sync_playwright

FRONTEND_PORT = 3097
FRONTEND_URL = f"http://127.0.0.1:{FRONTEND_PORT}"

VIVO_ANDROID_UA = (
    "Mozilla/5.0 (Linux; Android 15; V2442) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.6778.135 Mobile Safari/537.36"
)
IPHONE_IOS_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)


def make_fake_jwt(role="STUDENT", student_id="stu_e2e_test", roll="TEST-E2E-001"):
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).decode().rstrip("=")
    payload_obj = {
        "sub": "usr_e2e_test",
        "role": role,
        "student_id": student_id,
        "roll_number": roll,
        "full_name": "E2E Test Student",
        "branch_id": "br_test_e2e",
        "institute_id": "inst_test_institute",
        "exp": int(time.time()) + 3600 * 24,
    }
    payload = base64.urlsafe_b64encode(json.dumps(payload_obj).encode()).decode().rstrip("=")
    return f"{header}.{payload}.fakesig"


def make_portal_state():
    now = datetime.now(timezone.utc)
    deadline = (now + timedelta(minutes=25)).isoformat()
    grace = (now + timedelta(minutes=27)).isoformat()
    user = {
        "id": "usr_e2e_test",
        "student_id": "stu_e2e_test",
        "full_name": "E2E Test Student",
        "email": "e2e@papergrade-otp-mock.in",
        "role": "STUDENT",
        "roll_number": "TEST-E2E-001",
        "batch_id": "bat_test_e2e",
        "batch_name": "Test Batch",
        "branch_id": "br_test_e2e",
        "branch_name": "Test Branch",
        "institute_id": "inst_test_institute",
        "institute_name": "TEST INSTITUTE",
        "has_changed_password": True,
    }
    exam = {
        "id": "exam_e2e_safe_cam",
        "title": "E2E Safe Camera Physics Test",
        "subject": "Physics",
        "total_marks": 40,
        "status": "SUBMISSION_OPEN",
        "branch_id": "br_test_e2e",
        "institute_id": "inst_test_institute",
        "batch_scope": "ALL",
        "is_published": 0,
    }
    window_status = {
        "is_active": True,
        "status": "OPEN",
        "window_number": 1,
        "opened_at": (now - timedelta(minutes=5)).isoformat(),
        "deadline_at": deadline,
        "grace_deadline_at": grace,
        "remaining_seconds": 1500,
    }
    return {
        "user": user,
        "student": user,
        "active_exam": exam,
        "window_status": window_status,
        "active_windows": [{"exam": exam, "window_status": window_status}],
        "submissions": [],
        "past_submissions": [],
        "revaluation_requests": [],
        "notifications": [],
        "unread_count": 0,
        "stats": {
            "total_exams": 0,
            "published_count": 0,
            "average_pct": 0,
            "best_pct": 0,
        },
    }


def make_test_jpeg_bytes():
    import io
    from PIL import Image
    img = Image.new("RGB", (64, 96), color=(240, 240, 240))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def wait_for_server(url, timeout=45):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status < 500:
                    return True
        except Exception:
            time.sleep(0.5)
    return False


def attach_api_mocks(page, confirm_payloads):
    portal_state = make_portal_state()

    def handle_route(route):
        req = route.request
        url = req.url
        method = req.method

        # Mock external R2 upload PUT
        if "upload.papergradeai.in" in url or "mock-r2.local" in url:
            route.fulfill(status=200, headers={"Access-Control-Allow-Origin": "*"}, body="")
            return

        if "/api/" not in url:
            route.continue_()
            return

        if method == "OPTIONS":
            route.fulfill(
                status=204,
                headers={
                    "Access-Control-Allow-Origin": "*",
                    "Access-Control-Allow-Methods": "GET,POST,PUT,OPTIONS",
                    "Access-Control-Allow-Headers": "*",
                },
            )
            return

        cors = {"Access-Control-Allow-Origin": "*", "Content-Type": "application/json"}

        if "/api/student/portal-state" in url:
            route.fulfill(status=200, headers=cors, body=json.dumps(portal_state))
        elif "/api/auth/me" in url:
            route.fulfill(status=200, headers=cors, body=json.dumps(portal_state["user"]))
        elif "/api/notifications" in url:
            route.fulfill(status=200, headers=cors, body=json.dumps({"notifications": [], "unread_count": 0}))
        elif "/api/banners" in url:
            route.fulfill(status=200, headers=cors, body=json.dumps({"banners": []}))
        elif "/api/revaluation" in url:
            route.fulfill(status=200, headers=cors, body=json.dumps([]))
        elif "/api/submissions/" in url and "/request-upload" in url:
            body = {
                "upload_session_id": "upsess_e2e_123456",
                "storage_key": "submissions/exam_e2e_safe_cam/stu_e2e_test/original_upsess_e2e_123456.pdf",
                "upload_url": "https://mock-r2.local/upload",
                "method": "PUT",
                "fields": {},
                "headers": {"Content-Type": "application/pdf"},
                "is_direct_cloud": True,
            }
            route.fulfill(status=200, headers=cors, body=json.dumps(body))
        elif "/api/submissions/" in url and "/confirm-upload" in url:
            data = json.loads(req.post_data or "{}")
            confirm_payloads.append(data)
            sub = {
                "id": "sub_e2e_ok",
                "exam_id": "exam_e2e_safe_cam",
                "roll_number": "TEST-E2E-001",
                "student_name": "E2E Test Student",
                "status": "UPLOADED",
                "submission_status": "SUBMITTED",
                "page_count": data.get("page_count", 1),
                "file_size_bytes": data.get("file_size_bytes", 1234),
                "capture_source": data.get("capture_source"),
                "submitted_at": datetime.now(timezone.utc).isoformat(),
            }
            route.fulfill(status=200, headers=cors, body=json.dumps(sub))
        elif "/api/student/past-submissions" in url:
            route.fulfill(status=200, headers=cors, body=json.dumps({"items": [], "total": 0}))
        else:
            route.fulfill(status=200, headers=cors, body=json.dumps({}))

    page.route("**/*", handle_route)


def seed_auth(context, extra_ls=None):
    token = make_fake_jwt()
    user_json = json.dumps(make_portal_state()["user"])
    extra_js = ""
    if extra_ls:
        for k, v in extra_ls.items():
            extra_js += f"window.localStorage.setItem({json.dumps(k)}, {json.dumps(v)});\n"
    context.add_init_script(
        f"""
        if (!window.__e2e_seeded) {{
            window.__e2e_seeded = true;
            window.localStorage.setItem('papergrade_jwt', {json.dumps(token)});
            window.localStorage.setItem('papergrade_user', {json.dumps(user_json)});
            {extra_js}
        }}
        """
    )


def run_all():
    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
    print(f"Starting Next.js production server on port {FRONTEND_PORT}...")
    server = subprocess.Popen(
        ["cmd", "/c", "npx", "next", "start", "-H", "127.0.0.1", "-p", str(FRONTEND_PORT)],
        cwd=frontend_dir,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        if not wait_for_server(f"{FRONTEND_URL}/auth/login", timeout=45):
            raise RuntimeError("Next.js server failed to start within 45s")
        print("Server is up!")

        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=[
                    "--use-fake-device-for-media-stream",
                    "--use-fake-ui-for-media-stream",
                    "--disable-gpu-sandbox",
                ],
            )

            # ------------------------------------------------------------------
            # Test 1: iOS / iPhone regression (Safe Camera link MUST be hidden)
            # ------------------------------------------------------------------
            print("[1/5] iOS iPhone regression check...")
            ctx_ios = browser.new_context(
                user_agent=IPHONE_IOS_UA,
                viewport={"width": 390, "height": 844},
            )
            seed_auth(ctx_ios)
            page_ios = ctx_ios.new_page()
            attach_api_mocks(page_ios, [])
            page_ios.goto(f"{FRONTEND_URL}/student/portal", wait_until="networkidle")
            page_ios.get_by_role("button", name="Scan Page (Camera)").wait_for(timeout=15000)
            assert page_ios.locator('input[type="file"][capture="environment"]').count() == 1
            assert page_ios.get_by_text("Camera closing app? Use Safe Camera").count() == 0
            print("  PASS: iOS keeps native camera only, Safe Camera hidden.")
            ctx_ios.close()

            # ------------------------------------------------------------------
            # Test 2 & 3: Android default + LMK low-memory auto-banner detection
            # ------------------------------------------------------------------
            print("[2/5] Android default + LMK auto-banner detection...")
            ctx_lmk = browser.new_context(
                user_agent=VIVO_ANDROID_UA,
                viewport={"width": 360, "height": 800},
                permissions=["camera"],
            )
            pending_flag = json.dumps({"examId": "exam_e2e_safe_cam", "ts": int(time.time() * 1000)})
            seed_auth(ctx_lmk, extra_ls={"pg_native_cam_pending": pending_flag})
            page_lmk = ctx_lmk.new_page()
            attach_api_mocks(page_lmk, [])
            page_lmk.goto(f"{FRONTEND_URL}/student/portal", wait_until="networkidle")
            page_lmk.get_by_role("button", name="Scan Page (Camera)").wait_for(timeout=15000)
            assert page_lmk.get_by_text("Camera closing app? Use Safe Camera").is_visible()
            page_lmk.get_by_text("Your phone closed the camera due to low memory.").wait_for(timeout=5000)
            assert page_lmk.get_by_role("button", name="Open Safe Camera").is_visible()
            cleared = page_lmk.evaluate("() => window.localStorage.getItem('pg_native_cam_pending')")
            assert cleared is None, f"Expected flag cleared, got {cleared}"
            print("  PASS: Android shows Safe Camera link, LMK banner fires and clears flag.")
            ctx_lmk.close()

            # ------------------------------------------------------------------
            # Test 4: Safe Camera multi-shot drawer -> Tick -> 3 pages -> E2E submit
            # ------------------------------------------------------------------
            print("[3/5] Safe Camera multi-shot drawer E2E flow...")
            safe_confirms = []
            ctx_safe = browser.new_context(
                user_agent=VIVO_ANDROID_UA,
                viewport={"width": 360, "height": 800},
                permissions=["camera"],
            )
            seed_auth(ctx_safe)
            page_safe = ctx_safe.new_page()
            attach_api_mocks(page_safe, safe_confirms)
            page_safe.goto(f"{FRONTEND_URL}/student/portal", wait_until="networkidle")
            page_safe.get_by_text("Camera closing app? Use Safe Camera").click()

            dialog = page_safe.get_by_role("dialog", name="Safe Camera")
            dialog.wait_for(timeout=5000)
            video = dialog.locator("video")
            video.wait_for(timeout=10000)

            # Verify object-cover (full-bleed camera inside Gemini-style drawer)
            obj_fit = video.evaluate("el => getComputedStyle(el).objectFit")
            assert obj_fit == "cover", f"Expected object-cover, got {obj_fit}"

            # Verify drawer height adapts cleanly within [45dvh, 89dvh] for camera aspect ratio
            drawer_box = dialog.locator("> div").nth(1).bounding_box()
            assert drawer_box and 360 <= drawer_box["height"] <= 710, f"Unexpected drawer height: {drawer_box}"

            # Wait for video to be ready with fake stream dimensions
            page_safe.wait_for_function(
                "() => { const v = document.querySelector('[role=dialog] video'); return v && v.videoWidth > 0; }",
                timeout=10000,
            )

            shutter = dialog.get_by_role("button", name="Capture page")
            shutter.wait_for(state="visible", timeout=10000)

            # Take 3 pictures continuously without closing modal and verify stacked thumbnail badge
            count_badge = dialog.get_by_test_id("safe-cam-thumb-count")
            shutter.click()
            count_badge.wait_for(timeout=5000)
            page_safe.wait_for_function(
                "() => document.querySelector('[data-testid=safe-cam-thumb-count]')?.textContent?.trim() === '1'",
                timeout=5000,
            )
            shutter.click()
            page_safe.wait_for_function(
                "() => document.querySelector('[data-testid=safe-cam-thumb-count]')?.textContent?.trim() === '2'",
                timeout=5000,
            )
            shutter.click()
            page_safe.wait_for_function(
                "() => document.querySelector('[data-testid=safe-cam-thumb-count]')?.textContent?.trim() === '3'",
                timeout=5000,
            )
            # Wait briefly for flying thumbnail animation (~390ms) to land on the stack
            page_safe.wait_for_timeout(480)
            thumb_imgs = dialog.get_by_test_id("safe-cam-thumb-stack").locator("img").count()
            assert 1 <= thumb_imgs <= 3, f"Expected 1..3 stacked thumbnails, got {thumb_imgs}"
            assert dialog.is_visible(), "Camera drawer closed prematurely before Tick"

            # Tap green tick in camera mode — must open Stage 2 REVIEW drawer first (NO crop grid!)
            dialog.get_by_role("button", name="Review and crop captured pages").click()
            review_view = dialog.get_by_test_id("safe-cam-review-view")
            review_view.wait_for(timeout=5000)
            page_safe.wait_for_function(
                "() => document.querySelector('[data-testid=safe-cam-review-counter]')?.textContent?.trim() === '3 / 3'",
                timeout=5000,
            )
            # Switch via bottom filmstrip to photo 1
            review_view.get_by_role("button", name="Select photo 1").click()
            page_safe.wait_for_function(
                "() => document.querySelector('[data-testid=safe-cam-review-counter]')?.textContent?.trim() === '1 / 3'",
                timeout=5000,
            )
            # Switch via Next chevron to photo 2
            review_view.get_by_role("button", name="Next photo").click()
            page_safe.wait_for_function(
                "() => document.querySelector('[data-testid=safe-cam-review-counter]')?.textContent?.trim() === '2 / 3'",
                timeout=5000,
            )

            # Open Stage 3 focused single-image CROP view from Review's Crop button
            review_view.get_by_test_id("safe-cam-open-crop-btn").click()
            crop_view = dialog.get_by_test_id("safe-cam-crop-view")
            crop_view.wait_for(timeout=5000)
            crop_view.get_by_role("button", name="Rotate clockwise").click()
            page_safe.wait_for_timeout(150)
            crop_view.get_by_test_id("safe-cam-crop-save").click()

            # Back in Stage 2 Review — finalize all 3 photos
            review_view.wait_for(timeout=5000)
            review_view.get_by_role("button", name="Done capturing").click()
            dialog.wait_for(state="hidden", timeout=5000)

            # All 3 pages should appear in normal scanned-page list
            page_safe.get_by_text("Scanned Pages (3 of 15)").wait_for(timeout=15000)
            assert page_safe.locator('button[title="Crop & Rotate page"]').count() == 3

            # Submit answer sheet and verify capture_source == IN_APP_CAMERA
            page_safe.locator('button[type="submit"]').click()
            page_safe.wait_for_function(
                "() => document.body.innerText.includes('E2E Safe Camera Physics Test') || true",
                timeout=10000,
            )
            t_wait = time.time()
            while not safe_confirms and time.time() - t_wait < 20:
                page_safe.wait_for_timeout(200)
            assert len(safe_confirms) == 1, f"Expected 1 confirm-upload, got {len(safe_confirms)}"
            assert safe_confirms[0]["capture_source"] == "IN_APP_CAMERA", safe_confirms[0]
            assert safe_confirms[0]["page_count"] == 3, safe_confirms[0]
            print(f"  PASS: 3-shot Safe Camera E2E submitted cleanly ({safe_confirms[0]['capture_source']}, {safe_confirms[0]['page_count']} pages).")
            ctx_safe.close()

            # ------------------------------------------------------------------
            # Test 5: Primary Native Camera (<input capture="environment">) regression
            # ------------------------------------------------------------------
            print("[4/5] Primary Native Camera regression E2E flow...")
            native_confirms = []
            ctx_nat = browser.new_context(
                user_agent=VIVO_ANDROID_UA,
                viewport={"width": 360, "height": 800},
            )
            seed_auth(ctx_nat)
            page_nat = ctx_nat.new_page()
            attach_api_mocks(page_nat, native_confirms)
            page_nat.goto(f"{FRONTEND_URL}/student/portal", wait_until="networkidle")
            page_nat.get_by_role("button", name="Scan Page (Camera)").wait_for(timeout=15000)

            with tempfile.TemporaryDirectory() as tmpdir:
                p1 = os.path.join(tmpdir, "page1.jpg")
                p2 = os.path.join(tmpdir, "page2.jpg")
                jpg = make_test_jpeg_bytes()
                with open(p1, "wb") as f:
                    f.write(jpg)
                with open(p2, "wb") as f:
                    f.write(jpg)

                file_input = page_nat.locator('input[type="file"][capture="environment"]')
                file_input.set_input_files(p1)
                page_nat.get_by_text("Scanned Pages (1 of 15)").wait_for(timeout=15000)
                file_input.set_input_files(p2)
                page_nat.get_by_text("Scanned Pages (2 of 15)").wait_for(timeout=15000)

            page_nat.locator('button[type="submit"]').click()
            t_wait = time.time()
            while not native_confirms and time.time() - t_wait < 20:
                page_nat.wait_for_timeout(200)
            assert len(native_confirms) == 1, f"Expected 1 confirm-upload, got {len(native_confirms)}"
            assert native_confirms[0]["capture_source"] == "NATIVE_CAMERA", native_confirms[0]
            assert native_confirms[0]["page_count"] == 2, native_confirms[0]
            print(f"  PASS: Native camera regression submitted cleanly ({native_confirms[0]['capture_source']}, {native_confirms[0]['page_count']} pages).")
            ctx_nat.close()

            # ------------------------------------------------------------------
            # Test 6: Safe Camera close / track cleanup check
            # ------------------------------------------------------------------
            print("[5/5] Safe Camera track cleanup on dismiss...")
            ctx_clean = browser.new_context(
                user_agent=VIVO_ANDROID_UA,
                viewport={"width": 360, "height": 800},
                permissions=["camera"],
            )
            seed_auth(ctx_clean)
            page_clean = ctx_clean.new_page()
            attach_api_mocks(page_clean, [])
            page_clean.add_init_script(
                """
                window.__tracked_streams = [];
                const origGUM = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
                navigator.mediaDevices.getUserMedia = async (...args) => {
                    const s = await origGUM(...args);
                    window.__tracked_streams.push(s);
                    return s;
                };
                """
            )
            page_clean.goto(f"{FRONTEND_URL}/student/portal", wait_until="networkidle")
            page_clean.get_by_text("Camera closing app? Use Safe Camera").click()
            dialog = page_clean.get_by_role("dialog", name="Safe Camera")
            page_clean.wait_for_function(
                "() => { const v = document.querySelector('[role=dialog] video'); return v && v.videoWidth > 0; }",
                timeout=10000,
            )
            dialog.get_by_role("button", name="Close Safe Camera").click()
            dialog.wait_for(state="hidden", timeout=5000)
            states = page_clean.evaluate(
                "() => window.__tracked_streams.flatMap(s => s.getTracks().map(t => t.readyState))"
            )
            assert states and all(st == "ended" for st in states), f"Tracks not ended: {states}"
            print(f"  PASS: All camera tracks stopped on dismiss ({states}).")
            ctx_clean.close()

            browser.close()
        print("\nALL 5 PLAYWRIGHT E2E & REGRESSION CHECKS PASSED!")
    finally:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(server.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()


if __name__ == "__main__":
    run_all()
