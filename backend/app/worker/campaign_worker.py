"""Campaign delivery worker.

A single lightweight daemon thread that owns broadcast sending. It claims one
SCHEDULED campaign at a time, drains it in bounded chunks, and releases the
campaign on completion. Mirrors the lease/claim pattern used by the grading
queue worker, but deliberately simpler: campaign volume is human-scale.

Memory note: the backend runs one uvicorn worker under an 1800 MB cgroup cap, so
chunks stay at 100 recipients and the thread sleeps between them.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select, update

from backend.app.db.base import get_iso_now
from backend.app.db.session import get_session
from backend.app.db.models import NotificationCampaign
from backend.app.services.campaign_service import (
    is_quiet_hours,
    next_quiet_end,
    send_campaign_chunk,
    to_iso,
)

CHUNK_SIZE = 100
LEASE_SECONDS = 300
POLL_SECONDS = 5.0
CHUNK_PAUSE_SECONDS = 1.0


class CampaignWorker:
    def __init__(self, poll_interval_sec: float = POLL_SECONDS):
        self.poll_interval_sec = poll_interval_sec
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._lock = threading.Lock()
        self._running = False

    # ---- lifecycle -----------------------------------------------------

    @property
    def running(self) -> bool:
        return self._running and self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            self._stop_event.clear()
            self._wake_event.clear()
            self._thread = threading.Thread(
                target=self._loop, daemon=True, name="CampaignWorker"
            )
            self._thread.start()
            self._running = True
            print("[CampaignWorker] Started (poll %.1fs, chunk %d)." % (self.poll_interval_sec, CHUNK_SIZE))

    def stop(self) -> None:
        with self._lock:
            if not self._running:
                return
            self._running = False
            self._stop_event.set()
            self._wake_event.set()
            thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=5.0)
        print("[CampaignWorker] Stopped.")

    def wake_up(self) -> None:
        """Ask the loop to run a tick immediately (called after approve/send-now)."""
        self._wake_event.set()

    # ---- loop ----------------------------------------------------------

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._tick()
            except Exception as exc:  # pragma: no cover - keep the daemon alive
                print(f"[CampaignWorker] Tick error: {exc}")
            # Sleep until woken or the poll interval elapses.
            self._wake_event.wait(timeout=self.poll_interval_sec)
            self._wake_event.clear()

    def _tick(self) -> None:
        now = datetime.now(timezone.utc)
        self._recover_stale_leases(now)
        campaign_id = self._claim_due_campaign(now)
        if not campaign_id:
            return

        with get_session() as db:
            campaign = db.scalar(select(NotificationCampaign).where(NotificationCampaign.id == campaign_id))
            if not campaign or campaign.status != "SENDING":
                return

            result = send_campaign_chunk(db, campaign, limit=CHUNK_SIZE)

            remaining = result.get("remaining", 0)
            if remaining <= 0:
                campaign.status = "SENT"
                campaign.completed_at = get_iso_now()
                campaign.locked_by = None
                campaign.locked_until = None
            else:
                campaign.locked_until = to_iso(now + timedelta(seconds=LEASE_SECONDS))

            db.commit()
            print(
                f"[CampaignWorker] {campaign.id} chunk: delivered={result['delivered']} "
                f"pushed={result['pushed']} skipped={result['skipped']} remaining={remaining}"
            )

        if remaining > 0:
            # Keep draining, but pause briefly so a large send stays polite.
            time.sleep(CHUNK_PAUSE_SECONDS)
            self._wake_event.set()

    # ---- helpers -------------------------------------------------------

    def _recover_stale_leases(self, now: datetime) -> None:
        """Return abandoned SENDING campaigns to SCHEDULED so a crash cannot wedge them."""
        now_iso = to_iso(now)
        with get_session() as db:
            stale = db.scalars(
                select(NotificationCampaign).where(
                    NotificationCampaign.status == "SENDING",
                    NotificationCampaign.locked_until.isnot(None),
                    NotificationCampaign.locked_until < now_iso,
                )
            ).all()
            for campaign in stale:
                campaign.status = "SCHEDULED"
                campaign.locked_by = None
                campaign.locked_until = None
                campaign.schedule_at = now_iso
            if stale:
                db.commit()
                print(f"[CampaignWorker] Recovered {len(stale)} stale campaign lease(s).")

    def _claim_due_campaign(self, now: datetime) -> Optional[str]:
        now_iso = to_iso(now)
        with get_session() as db:
            due = db.scalars(
                select(NotificationCampaign)
                .where(
                    NotificationCampaign.status == "SCHEDULED",
                    NotificationCampaign.schedule_at.isnot(None),
                    NotificationCampaign.schedule_at <= now_iso,
                )
                .order_by(NotificationCampaign.schedule_at.asc())
                .limit(5)
            ).all()

            for campaign in due:
                if (
                    campaign.tier == "BROADCAST"
                    and (getattr(campaign, "surface", None) or "STANDARD") == "STANDARD"
                    and is_quiet_hours(now)
                ):
                    campaign.schedule_at = next_quiet_end(now)
                    db.commit()
                    print(f"[CampaignWorker] {campaign.id} deferred out of quiet hours -> {campaign.schedule_at}")
                    continue

                claimed = db.execute(
                    update(NotificationCampaign)
                    .where(
                        NotificationCampaign.id == campaign.id,
                        NotificationCampaign.status == "SCHEDULED",
                    )
                    .values(
                        status="SENDING",
                        started_at=campaign.started_at or now_iso,
                        locked_by="campaign-worker",
                        locked_until=to_iso(now + timedelta(seconds=LEASE_SECONDS)),
                        updated_at=now_iso,
                    )
                )
                db.commit()
                if claimed.rowcount:
                    return campaign.id
            return None


campaign_worker = CampaignWorker()
