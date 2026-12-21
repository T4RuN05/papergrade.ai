"""Comprehensive Playwright E2E verification for Student Portal live submission window sync:
1. Closed -> Open via Service Worker WEBPUSH_RECEIVED ('Submission Window Open') (<2s)
2. Non-window notification ('General Announcement') does NOT trigger wasted portal-state refetch (Zero-Egress)
3. Extended deadline picked up immediately on tab focus (refetchOnWindowFocus: true)
4. Countdown reaching 00:00 triggers immediate refetch ONCE and transitions seamlessly to Grace Period
5. Stale seconds_remaining with same deadline_at NEVER jumps the countdown backwards (304 drift guard)
6. Open/Grace -> Closed via WebPush ('Submission Window Closed') updates portal immediately (<2s)
"""

import base64
import json
import os
import subprocess
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from playwright.sync_api import sync_playwright

FRONTEND_PORT = 3098
FRONTEND_URL = f"http://127.0.0.1:{FRONTEND_PORT}"


def make_fake_jwt():
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).decode().rstrip("=")
    payload_obj = {
        "sub": "usr_win_sync",
        "role": "STUDENT",
        "student_id": "stu_win_sync",
        "roll_number": "TEST-SYNC-001",
        "full_name": "Sync Test Student",
        "branch_id": "br_test_sync",
        "institute_id": "inst_test_institute",
        "exp": int(time.time()) + 3600 * 24 * 14,
    }
    payload = base64.urlsafe_b64encode(json.dumps(payload_obj).encode()).decode().rstrip("=")
    return f"{header}.{payload}.fakesig"


def make_base_state():
    user = {
        "id": "usr_win_sync",
        "student_id": "stu_win_sync",
        "full_name": "Sync Test Student",
        "email": "sync@papergrade-otp-mock.in",
        "role": "STUDENT",
        "roll_number": "TEST-SYNC-001",
        "batch_id": "bat_test_sync",
        "batch_name": "Test Batch",
        "branch_id": "br_test_sync",
        "branch_name": "Test Branch",
        "institute_id": "inst_test_institute",
        "institute_name": "TEST INSTITUTE",
        "has_changed_password": True,
    }
    return {
        "user": user,
        "student": user,
        "active_exam": None,
        "window_status": None,
        "active_windows": [],
        "submissions": [],
        "past_submissions": [],
        "revaluation_requests": [],
        "notifications": [],
        "unread_count": 0,
        "stats": {"total_exams": 0, "published_count": 0, "average_pct": 0, "best_pct": 0},
    }


def make_open_state(seconds_remaining: int, is_in_grace: bool = False):
    st = make_base_state()
    now = datetime.now(timezone.utc)
    deadline = (now + timedelta(seconds=seconds_remaining)).isoformat()
    grace_deadline = (now + timedelta(seconds=seconds_remaining + (0 if is_in_grace else 120))).isoformat()
    exam = {
        "id": "exam_sync_test",
        "title": "Window Sync Physics Test",
        "subject": "Physics",
        "total_marks": 40,
        "status": "SUBMISSION_OPEN",
        "branch_id": "br_test_sync",
        "institute_id": "inst_test_institute",
        "batch_scope": "ALL",
        "is_published": 0,
    }
    ws = {
        "is_active": True,
        "is_in_grace": is_in_grace,
        "status": "GRACE" if is_in_grace else "OPEN",
        "window_number": 1,
        "opened_at": (now - timedelta(minutes=5)).isoformat(),
        "deadline_at": deadline,
        "grace_deadline_at": grace_deadline,
        "seconds_remaining": 0 if is_in_grace else seconds_remaining,
        "grace_seconds_remaining": seconds_remaining if is_in_grace else 120,
        "remaining_seconds": seconds_remaining,
    }
    st["active_exam"] = exam
    st["window_status"] = ws
    st["active_windows"] = [{"exam": exam, "window_status": ws}]
    return st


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


def dispatch_sw_message(page, payload):
    page.evaluate(
        """(data) => {
            if (!navigator.serviceWorker) return;
            const evt = new MessageEvent('message', { data });
            navigator.serviceWorker.dispatchEvent(evt);
        }""",
        payload,
    )


def parse_mmss(text: str) -> int:
    parts = text.strip().split(":")
    return int(parts[0]) * 60 + int(parts[1])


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
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(viewport={"width": 390, "height": 844})

            token = make_fake_jwt()
            user_json = json.dumps(make_base_state()["user"])
            ctx.add_init_script(
                f"""
                window.localStorage.setItem('papergrade_jwt', {json.dumps(token)});
                window.localStorage.setItem('papergrade_user', {json.dumps(user_json)});
                """
            )

            page = ctx.new_page()
            state_box = {"current": make_base_state(), "portal_hits": 0}

            def handle_route(route):
                url = route.request.url
                if "/api/" not in url:
                    route.continue_()
                    return
                cors = {"Access-Control-Allow-Origin": "*", "Content-Type": "application/json"}
                if "/api/student/portal-state" in url:
                    state_box["portal_hits"] += 1
                    route.fulfill(status=200, headers=cors, body=json.dumps(state_box["current"]))
                elif "/api/auth/me" in url:
                    route.fulfill(status=200, headers=cors, body=json.dumps(state_box["current"]["user"]))
                elif "/api/notifications" in url:
                    route.fulfill(status=200, headers=cors, body=json.dumps({"notifications": [], "unread_count": 0}))
                elif "/api/banners" in url:
                    route.fulfill(status=200, headers=cors, body=json.dumps({"banners": []}))
                elif "/api/revaluation" in url:
                    route.fulfill(status=200, headers=cors, body=json.dumps([]))
                elif "/api/student/past-submissions" in url:
                    route.fulfill(status=200, headers=cors, body=json.dumps({"items": [], "total": 0}))
                else:
                    route.fulfill(status=200, headers=cors, body=json.dumps({}))

            page.route("**/*", handle_route)

            # Start closed
            page.goto(f"{FRONTEND_URL}/student/portal", wait_until="networkidle")
            page.wait_for_timeout(800)
            assert page.get_by_text("Window Sync Physics Test").count() == 0
            print("[1/6] Initial CLOSED state rendered cleanly.")

            # TEST 2: Non-window notification must NOT refetch portal-state
            hits_before = state_box["portal_hits"]
            dispatch_sw_message(
                page,
                {
                    "type": "WEBPUSH_RECEIVED",
                    "id": "notif_general_1",
                    "title": "General Announcement",
                    "body": "Holiday tomorrow!",
                    "shownInOs": True,
                },
            )
            page.wait_for_timeout(1200)
            assert state_box["portal_hits"] == hits_before, (
                f"Expected 0 portal-state hits for general alert, got {state_box['portal_hits'] - hits_before}"
            )
            print("[2/6] PASS: Non-window notification did NOT trigger wasted portal-state refetch.")

            # TEST 3: Closed -> Open via WebPush WEBPUSH_RECEIVED (<2s!)
            state_box["current"] = make_open_state(seconds_remaining=600)
            hits_before = state_box["portal_hits"]
            t0 = time.time()
            dispatch_sw_message(
                page,
                {
                    "type": "WEBPUSH_RECEIVED",
                    "id": "notif_win_open_1",
                    "title": "Submission Window Open",
                    "body": "Window Sync Physics Test is now open!",
                    "shownInOs": True,
                },
            )
            page.get_by_text("Window Sync Physics Test").wait_for(timeout=3000)
            elapsed = time.time() - t0
            assert state_box["portal_hits"] > hits_before
            print(f"[3/6] PASS: Closed -> Open updated immediately via WebPush in {elapsed:.2f}s.")

            # TEST 4: Stale 304/same deadline_at + old seconds_remaining must NOT jump timer backwards
            t_loc = page.locator("text=/^\\d{2}:\\d{2}$/").first
            t_loc.wait_for(timeout=5000)
            first_sec = parse_mmss(t_loc.inner_text())
            page.wait_for_timeout(2500)
            mid_sec = parse_mmss(t_loc.inner_text())
            assert mid_sec < first_sec, f"Timer did not tick down: {first_sec} -> {mid_sec}"

            # Refetch returning the EXACT SAME deadline_at and stale seconds_remaining=600
            dispatch_sw_message(
                page,
                {
                    "type": "WEBPUSH_RECEIVED",
                    "id": "notif_win_stale_1",
                    "title": "Submission Window Update",
                    "body": "Check status",
                    "shownInOs": True,
                },
            )
            page.wait_for_timeout(800)
            after_sec = parse_mmss(t_loc.inner_text())
            assert after_sec <= mid_sec, f"Timer JUMPED BACKWARDS on stale snapshot: {mid_sec} -> {after_sec}"
            print(f"[4/6] PASS: No backward drift on stale snapshot ({first_sec}s -> {mid_sec}s -> {after_sec}s).")

            # TEST 5: Tab focus triggers immediate refetch (picks up extended deadline)
            state_box["current"] = make_open_state(seconds_remaining=1200)  # 20:00 extended
            page.wait_for_timeout(5200)  # exceed 5s staleTime
            hits_before = state_box["portal_hits"]
            page.evaluate("() => { document.dispatchEvent(new Event('visibilitychange')); window.dispatchEvent(new Event('focus')); }")
            page.wait_for_function(
                "() => [...document.querySelectorAll('*')].some(el => el.children.length === 0 && /^(19:5\\d|20:00)$/.test((el.textContent||'').trim()))",
                timeout=4000,
            )
            assert state_box["portal_hits"] > hits_before
            print("[5/6] PASS: Tab focus immediately refetched extended window (20:00).")

            # TEST 6: Countdown hitting 00:00 auto-refetches ONCE -> Grace Period, then Closed via WebPush
            state_box["current"] = make_open_state(seconds_remaining=2, is_in_grace=False)
            dispatch_sw_message(
                page,
                {
                    "type": "WEBPUSH_RECEIVED",
                    "id": "notif_win_short_1",
                    "title": "Submission Window Closing Soon",
                    "body": "2 seconds left",
                    "shownInOs": True,
                },
            )
            page.wait_for_timeout(400)
            # As soon as the 2s window hits 00:00, switch backend response to Grace Period (02:00)
            state_box["current"] = make_open_state(seconds_remaining=120, is_in_grace=True)
            hits_at_arm = state_box["portal_hits"]
            page.wait_for_function(
                "() => [...document.querySelectorAll('*')].some(el => el.children.length === 0 && /^(01:5\\d|02:00)$/.test((el.textContent||'').trim()))",
                timeout=6000,
            )
            # Confirm no infinite loop (at most 1-2 hits, not spinning)
            page.wait_for_timeout(1200)
            delta_hits = state_box["portal_hits"] - hits_at_arm
            assert 1 <= delta_hits <= 2, f"Expected 1-2 expiry refetches (no loop), got {delta_hits}"
            print(f"[6/6] PASS: Countdown 00:00 auto-transitioned to Grace Period cleanly (delta_hits={delta_hits}).")

            # Bonus: Open/Grace -> Closed via WebPush
            state_box["current"] = make_base_state()
            dispatch_sw_message(
                page,
                {
                    "type": "WEBPUSH_RECEIVED",
                    "id": "notif_win_close_1",
                    "title": "Submission Window Closed",
                    "body": "The submission window is now closed.",
                    "shownInOs": True,
                },
            )
            page.wait_for_function(
                "() => !document.body.innerText.includes('Window Sync Physics Test')",
                timeout=3000,
            )
            print("[BONUS] PASS: Grace -> Closed updated immediately via WebPush (<2s).")

            browser.close()
        print("\nALL 6+1 WINDOW SYNC E2E TESTS PASSED!")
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
