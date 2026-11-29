import math
from typing import Dict, Any, List, Optional
from sqlalchemy import select, func, case, or_

from backend.app.config import settings
from backend.app.db.session import get_session
from backend.app.db.base import get_iso_now
from backend.app.db.models import UserQuotaSetting, ApiUsageEvent
from backend.app.schemas import QuotaSettingsUpdateRequest


class UsageService:
    @staticmethod
    def get_quota_settings() -> Dict[str, Any]:
        with get_session() as session:
            setting = session.scalar(select(UserQuotaSetting).where(UserQuotaSetting.id == 'default'))
            if setting:
                return {
                    "id": setting.id,
                    "rpm_limit": setting.rpm_limit,
                    "tpm_limit": setting.tpm_limit,
                    "rpd_limit": setting.rpd_limit,
                    "updated_at": setting.updated_at,
                }
            return {
                "id": "default",
                "rpm_limit": settings.DEFAULT_RPM_LIMIT,
                "tpm_limit": settings.DEFAULT_TPM_LIMIT,
                "rpd_limit": settings.DEFAULT_RPD_LIMIT,
                "updated_at": get_iso_now()
            }

    @staticmethod
    def update_quota_settings(update_data: QuotaSettingsUpdateRequest) -> Dict[str, Any]:
        now = get_iso_now()
        with get_session() as session:
            setting = session.scalar(select(UserQuotaSetting).where(UserQuotaSetting.id == 'default'))
            if not setting:
                setting = UserQuotaSetting(
                    id='default',
                    rpm_limit=update_data.rpm_limit,
                    tpm_limit=update_data.tpm_limit,
                    rpd_limit=update_data.rpd_limit,
                    updated_at=now,
                )
                session.add(setting)
            else:
                setting.rpm_limit = update_data.rpm_limit
                setting.tpm_limit = update_data.tpm_limit
                setting.rpd_limit = update_data.rpd_limit
                setting.updated_at = now
            session.commit()
        return UsageService.get_quota_settings()

    @staticmethod
    def get_usage_metrics(exam_id: Optional[str] = None, batch_id: Optional[str] = None) -> Dict[str, Any]:
        with get_session() as session:
            # D-23: Aggregate counts and totals directly in SQL
            agg_stmt = select(
                func.count(ApiUsageEvent.id),
                func.coalesce(func.sum(case((ApiUsageEvent.success == 1, 1), else_=0)), 0),
                func.coalesce(func.sum(case((ApiUsageEvent.success == 0, 1), else_=0)), 0),
                func.coalesce(func.sum(case((ApiUsageEvent.retry_attempt > 0, 1), else_=0)), 0),
                func.coalesce(func.sum(ApiUsageEvent.estimated_cost_usd), 0.0),
                func.coalesce(
                    func.sum(
                        case((ApiUsageEvent.estimated_cost_usd.is_not(None), 1), else_=0)
                    ),
                    0,
                ),
            )
            if exam_id:
                agg_stmt = agg_stmt.where(ApiUsageEvent.exam_id == exam_id)
            if batch_id:
                agg_stmt = agg_stmt.where(ApiUsageEvent.batch_id == batch_id)

            (
                total_requests,
                succ_count,
                fail_count,
                retry_count,
                total_spent,
                priced_request_count,
            ) = session.execute(agg_stmt).fetchone()

            if total_requests == 0:
                return UsageService._get_empty_metrics()

            # Bound event retrieval to the latest 500 events for latency/percentile calculations and UI tables
            stmt = select(ApiUsageEvent)
            if exam_id:
                stmt = stmt.where(ApiUsageEvent.exam_id == exam_id)
            if batch_id:
                stmt = stmt.where(ApiUsageEvent.batch_id == batch_id)
            stmt = stmt.order_by(ApiUsageEvent.timestamp.desc()).limit(500)

            event_objs = session.scalars(stmt).all()

            # SQL aggregate for GCP Paid Account metrics
            gcp_filter = or_(ApiUsageEvent.is_paid_tier == 1, ApiUsageEvent.api_key_masked.like("%GCP Paid%"))
            gcp_agg_stmt = select(
                func.count(ApiUsageEvent.id),
                func.coalesce(func.sum(case((ApiUsageEvent.success == 1, 1), else_=0)), 0),
                func.coalesce(func.sum(case((ApiUsageEvent.success == 0, 1), else_=0)), 0),
                func.coalesce(func.sum(ApiUsageEvent.estimated_cost_usd), 0.0),
                func.coalesce(func.sum(ApiUsageEvent.input_tokens), 0),
                func.coalesce(func.sum(ApiUsageEvent.output_tokens), 0),
                func.coalesce(func.sum(ApiUsageEvent.thinking_tokens), 0),
                func.coalesce(func.sum(ApiUsageEvent.cached_tokens), 0),
                func.coalesce(
                    func.avg(
                        case(
                            (
                                ApiUsageEvent.request_purpose != "STUDENT_GRADING_BATCH",
                                ApiUsageEvent.duration_ms,
                            ),
                            else_=None,
                        )
                    ),
                    0.0,
                ),
                func.coalesce(
                    func.sum(
                        case((ApiUsageEvent.estimated_cost_usd.is_not(None), 1), else_=0)
                    ),
                    0,
                ),
            ).where(gcp_filter)
            if exam_id:
                gcp_agg_stmt = gcp_agg_stmt.where(ApiUsageEvent.exam_id == exam_id)
            if batch_id:
                gcp_agg_stmt = gcp_agg_stmt.where(ApiUsageEvent.batch_id == batch_id)

            gcp_row = session.execute(gcp_agg_stmt).fetchone()
            (
                gcp_total,
                gcp_succ,
                gcp_fail,
                gcp_spent,
                gcp_in_tokens,
                gcp_out_tokens,
                gcp_think_tokens,
                gcp_cache_tokens,
                gcp_avg_latency,
                gcp_priced_request_count,
            ) = gcp_row

            # SQL aggregates for full-dataset averages (not truncated at 500 events)
            grading_purposes = (
                "STUDENT_GRADING",
                "STUDENT_GRADING_BATCH",
                "SUBMISSION_GRADING",
                "STAGE2_BATCH_GRADE",
                "STAGE1_BLIND_OCR",
            )
            overall_avg_duration = session.scalar(
                select(func.coalesce(func.avg(ApiUsageEvent.duration_ms), 0.0)).where(
                    *([ApiUsageEvent.exam_id == exam_id] if exam_id else []),
                    *([ApiUsageEvent.batch_id == batch_id] if batch_id else []),
                    ApiUsageEvent.request_purpose != "STUDENT_GRADING_BATCH",
                )
            ) or 0.0

            grade_agg_stmt = select(
                func.count(
                    case(
                        (
                            ApiUsageEvent.input_tokens.is_not(None)
                            & ApiUsageEvent.output_tokens.is_not(None),
                            ApiUsageEvent.id,
                        ),
                        else_=None,
                    )
                ),
                func.avg(ApiUsageEvent.input_tokens),
                func.avg(ApiUsageEvent.output_tokens),
                func.avg(ApiUsageEvent.total_tokens),
                func.avg(ApiUsageEvent.estimated_cost_usd),
            ).where(
                ApiUsageEvent.request_purpose.in_(grading_purposes),
                ApiUsageEvent.success == 1,
            )
            if exam_id:
                grade_agg_stmt = grade_agg_stmt.where(ApiUsageEvent.exam_id == exam_id)
            if batch_id:
                grade_agg_stmt = grade_agg_stmt.where(ApiUsageEvent.batch_id == batch_id)
            grade_sample_total, sql_avg_in, sql_avg_out, sql_avg_tot, sql_avg_cost = session.execute(grade_agg_stmt).fetchone()

            # Batch inference is priced at 50% of real-time rates, so averaging the two
            # purposes together hides which rate card actually produced the cost.
            def _grading_bucket(purposes):
                bucket_stmt = select(
                    func.count(ApiUsageEvent.id),
                    func.avg(ApiUsageEvent.input_tokens),
                    func.avg(ApiUsageEvent.output_tokens),
                    func.avg(ApiUsageEvent.total_tokens),
                    func.avg(ApiUsageEvent.estimated_cost_usd),
                ).where(
                    ApiUsageEvent.request_purpose.in_(purposes),
                    ApiUsageEvent.success == 1,
                )
                if exam_id:
                    bucket_stmt = bucket_stmt.where(ApiUsageEvent.exam_id == exam_id)
                if batch_id:
                    bucket_stmt = bucket_stmt.where(ApiUsageEvent.batch_id == batch_id)
                return session.execute(bucket_stmt).fetchone()

            realtime_bucket_row = _grading_bucket(
                tuple(p for p in grading_purposes if p != "STUDENT_GRADING_BATCH")
            )
            batch_bucket_row = _grading_bucket(("STUDENT_GRADING_BATCH",))

            pricing_versions_stmt = select(ApiUsageEvent.pricing_version).distinct()
            if exam_id:
                pricing_versions_stmt = pricing_versions_stmt.where(ApiUsageEvent.exam_id == exam_id)
            if batch_id:
                pricing_versions_stmt = pricing_versions_stmt.where(ApiUsageEvent.batch_id == batch_id)
            recorded_pricing_versions = sorted(
                version for version in session.scalars(pricing_versions_stmt).all() if version
            )

        events = [
            {
                "id": e.id,
                "timestamp": e.timestamp,
                "exam_id": e.exam_id,
                "batch_id": e.batch_id,
                "submission_id": e.submission_id,
                "provider_job_name": e.provider_job_name,
                "provider_request_key": e.provider_request_key,
                "provider_location": e.provider_location,
                "request_purpose": e.request_purpose,
                "model_name": e.model_name,
                "api_key_masked": getattr(e, "api_key_masked", None),
                "input_tokens": e.input_tokens,
                "output_tokens": e.output_tokens,
                "total_tokens": e.total_tokens,
                "thinking_tokens": e.thinking_tokens,
                "cached_tokens": e.cached_tokens,
                "duration_ms": (
                    None
                    if e.request_purpose == "STUDENT_GRADING_BATCH"
                    else e.duration_ms
                ),
                "page_count": e.page_count,
                "file_size_bytes": e.file_size_bytes,
                "success": e.success,
                "http_status": e.http_status,
                "error_code": e.error_code,
                "retry_attempt": e.retry_attempt,
                "estimated_cost_usd": e.estimated_cost_usd,
                "pricing_version": e.pricing_version,
                "is_mock": e.is_mock,
                "is_paid_tier": getattr(e, "is_paid_tier", 0),
            }
            for e in event_objs
        ]

        grading_events = [
            e for e in events
            if e["request_purpose"] in grading_purposes and e["success"] == 1
        ]
        setup_events = [e for e in events if e["request_purpose"] == "EXAM_SETUP"]

        durations = sorted(
            [
                e["duration_ms"]
                for e in events
                if e["duration_ms"] is not None
                and e["request_purpose"] != "STUDENT_GRADING_BATCH"
            ]
        )
        input_tokens = [e["input_tokens"] for e in grading_events if e["input_tokens"] is not None]
        output_tokens = [e["output_tokens"] for e in grading_events if e["output_tokens"] is not None]
        total_tokens = [e["total_tokens"] for e in grading_events if e["total_tokens"] is not None]
        costs = [e["estimated_cost_usd"] for e in grading_events if e["estimated_cost_usd"] is not None]

        avg_duration = float(overall_avg_duration) if total_requests else 0
        median_duration = UsageService._percentile(durations, 50) if durations else 0
        p95_duration = UsageService._percentile(durations, 95) if durations else 0

        avg_in_tokens = float(sql_avg_in) if sql_avg_in is not None else (
            sum(input_tokens) / len(input_tokens) if input_tokens else None
        )
        median_in_tokens = UsageService._percentile(input_tokens, 50) if input_tokens else None
        p90_in_tokens = UsageService._percentile(input_tokens, 90) if input_tokens else None

        avg_out_tokens = float(sql_avg_out) if sql_avg_out is not None else (
            sum(output_tokens) / len(output_tokens) if output_tokens else None
        )
        median_out_tokens = UsageService._percentile(output_tokens, 50) if output_tokens else None
        p90_out_tokens = UsageService._percentile(output_tokens, 90) if output_tokens else None

        avg_tot_tokens = float(sql_avg_tot) if sql_avg_tot is not None else (
            sum(total_tokens) / len(total_tokens) if total_tokens else None
        )
        median_tot_tokens = UsageService._percentile(total_tokens, 50) if total_tokens else None
        p90_tot_tokens = UsageService._percentile(total_tokens, 90) if total_tokens else None

        avg_cost = float(sql_avg_cost) if sql_avg_cost is not None else (
            sum(costs) / len(costs) if costs else None
        )
        p90_cost = (
            max(avg_cost, UsageService._percentile(costs, 90) if costs else avg_cost)
            if avg_cost is not None
            else None
        )

        projection_avg_in = avg_in_tokens if avg_in_tokens is not None else 2400
        projection_avg_out = avg_out_tokens if avg_out_tokens is not None else 650
        projection_avg_total = (
            avg_tot_tokens
            if avg_tot_tokens is not None
            else projection_avg_in + projection_avg_out
        )
        projection_avg_cost = avg_cost if avg_cost is not None else 0.00038
        projection_p90_in = (
            p90_in_tokens if p90_in_tokens is not None else projection_avg_in * 1.3
        )
        projection_p90_out = (
            p90_out_tokens if p90_out_tokens is not None else projection_avg_out * 1.3
        )
        projection_p90_total = (
            p90_tot_tokens
            if p90_tot_tokens is not None
            else projection_avg_total * 1.3
        )
        projection_p90_cost = (
            p90_cost if p90_cost is not None else projection_avg_cost * 1.3
        )

        def _bucket_metrics(row):
            count, bucket_in, bucket_out, bucket_tot, bucket_cost = row
            return {
                "sample_count": int(count or 0),
                "avg_input_tokens": round(float(bucket_in), 1) if bucket_in is not None else None,
                "avg_output_tokens": round(float(bucket_out), 1) if bucket_out is not None else None,
                "avg_total_tokens": round(float(bucket_tot), 1) if bucket_tot is not None else None,
                "avg_cost_usd": round(float(bucket_cost), 6) if bucket_cost is not None else None,
            }

        retry_rate = (retry_count / total_requests) * 100 if total_requests > 0 else 0.0
        failure_rate = (fail_count / total_requests) * 100 if total_requests > 0 else 0.0

        quotas = UsageService.get_quota_settings()
        rpm = quotas["rpm_limit"]
        tpm = quotas["tpm_limit"]
        rpd = quotas["rpd_limit"]

        projections_40 = UsageService._calculate_batch_projection(
            batch_size=40,
            avg_in_tok=projection_avg_in,
            avg_out_tok=projection_avg_out,
            avg_tot_tok=projection_avg_total,
            avg_cost=projection_avg_cost,
            p90_in_tok=projection_p90_in,
            p90_out_tok=projection_p90_out,
            p90_tot_tok=projection_p90_total,
            p90_cost=projection_p90_cost,
            retry_rate_pct=retry_rate,
            rpm=rpm,
            tpm=tpm,
            rpd=rpd
        )

        projections_50 = UsageService._calculate_batch_projection(
            batch_size=50,
            avg_in_tok=projection_avg_in,
            avg_out_tok=projection_avg_out,
            avg_tot_tok=projection_avg_total,
            avg_cost=projection_avg_cost,
            p90_in_tok=projection_p90_in,
            p90_out_tok=projection_p90_out,
            p90_tot_tok=projection_p90_total,
            p90_cost=projection_p90_cost,
            retry_rate_pct=retry_rate,
            rpm=rpm,
            tpm=tpm,
            rpd=rpd
        )

        # Partition recent events into GCP Paid vs AI Studio Pool for error breakdown and table
        gcp_paid_events = [
            e for e in events
            if bool(e.get("is_paid_tier")) or (e.get("api_key_masked") and "GCP Paid" in e["api_key_masked"])
        ]
        gcp_paid_fail = [e for e in gcp_paid_events if e["success"] == 0]

        err_counts: Dict[str, int] = {}
        for e in gcp_paid_fail:
            code = e.get("error_code") or f"HTTP {e.get('http_status', 500)}"
            short_code = code.split(":")[0].strip() if ":" in code else code
            err_counts[short_code] = err_counts.get(short_code, 0) + 1

        gcp_metrics = {
            "is_configured": settings.is_gcp_paid_configured,
            "project_id": settings.GCP_PROJECT_ID,
            "location": settings.GCP_LOCATION,
            "service_account_email": settings.GCP_SERVICE_ACCOUNT_EMAIL,
            "total_requests": gcp_total,
            "successful_requests": gcp_succ,
            "failed_requests": gcp_fail,
            "success_rate_pct": round((gcp_succ / gcp_total) * 100, 1) if gcp_total else 0.0,
            "total_spent_usd": round(gcp_spent, 6),
            "total_estimated_cost_usd": round(gcp_spent, 6),
            "priced_request_count": int(gcp_priced_request_count or 0),
            "unpriced_request_count": int(gcp_total - gcp_priced_request_count),
            "total_input_tokens": gcp_in_tokens,
            "total_output_tokens": gcp_out_tokens,
            "total_thinking_tokens": gcp_think_tokens,
            "total_cached_tokens": gcp_cache_tokens,
            "avg_latency_ms": round(gcp_avg_latency, 1),
            "error_breakdown": err_counts,
            "recent_events": gcp_paid_events[:50]
        }

        return {
            "summary": {
                "total_requests": total_requests,
                "successful_requests": succ_count,
                "failed_requests": fail_count,
                "retry_count": retry_count,
                "retry_rate_pct": round(retry_rate, 2),
                "failure_rate_pct": round(failure_rate, 2),
                "total_estimated_cost_usd": round(total_spent, 6),
                "priced_request_count": int(priced_request_count or 0),
                "unpriced_request_count": int(total_requests - priced_request_count),
                "pricing_version": settings.PRICING_VERSION,
                "pricing_versions_recorded": recorded_pricing_versions
            },
            "latency": {
                "average_ms": round(avg_duration, 1),
                "median_ms": round(median_duration, 1),
                "p95_ms": round(p95_duration, 1)
            },
            "per_paper_metrics": {
                "sample_count": int(grade_sample_total or 0),
                "avg_input_tokens": round(avg_in_tokens, 1) if avg_in_tokens is not None else None,
                "median_input_tokens": round(median_in_tokens, 1) if median_in_tokens is not None else None,
                "avg_output_tokens": round(avg_out_tokens, 1) if avg_out_tokens is not None else None,
                "median_output_tokens": round(median_out_tokens, 1) if median_out_tokens is not None else None,
                "avg_total_tokens": round(avg_tot_tokens, 1) if avg_tot_tokens is not None else None,
                "median_total_tokens": round(median_tot_tokens, 1) if median_tot_tokens is not None else None,
                "avg_cost_usd": round(avg_cost, 6) if avg_cost is not None else None,
                "p90_cost_usd": round(p90_cost, 6) if p90_cost is not None else None,
                "realtime": _bucket_metrics(realtime_bucket_row),
                "batch": _bucket_metrics(batch_bucket_row)
            },
            "quota_settings": quotas,
            "projections": {
                "batch_40": projections_40,
                "batch_50": projections_50
            },
            "active_key_count": len(settings.configured_api_keys),
            "recent_events": events[:30],
            "gcp_paid": gcp_metrics
        }

    @staticmethod
    def _calculate_batch_projection(
        batch_size: int,
        avg_in_tok: float,
        avg_out_tok: float,
        avg_tot_tok: float,
        avg_cost: float,
        p90_in_tok: float,
        p90_out_tok: float,
        p90_tot_tok: float,
        p90_cost: float,
        retry_rate_pct: float,
        rpm: int,
        tpm: int,
        rpd: int
    ) -> Dict[str, Any]:
        expected_retries = math.ceil(batch_size * (retry_rate_pct / 100.0))
        total_requests_expected = batch_size + 1 + expected_retries

        avg_total_in = round((batch_size * avg_in_tok) + (expected_retries * avg_in_tok) + 2000)
        avg_total_out = round((batch_size * avg_out_tok) + (expected_retries * avg_out_tok) + 500)
        avg_total_tokens = avg_total_in + avg_total_out
        avg_total_cost = round((batch_size * avg_cost) + (expected_retries * avg_cost) + 0.0003, 5)

        p90_total_in = round((batch_size * p90_in_tok) + (expected_retries * p90_in_tok) + 2500)
        p90_total_out = round((batch_size * p90_out_tok) + (expected_retries * p90_out_tok) + 700)
        p90_total_tokens = p90_total_in + p90_total_out
        p90_total_cost = round((batch_size * p90_cost) + (expected_retries * p90_cost) + 0.0004, 5)

        min_minutes_for_rpm = math.ceil(total_requests_expected / max(1, rpm))
        safe_delay_per_submission_sec = math.ceil(60.0 / max(1, rpm))

        exceeds_rpd = total_requests_expected > rpd
        rpd_pct = round((total_requests_expected / max(1, rpd)) * 100, 1)

        feasibility_status = "FEASIBLE"
        bottlenecks = []
        if exceeds_rpd:
            feasibility_status = "EXCEEDS_DAILY_LIMIT"
            bottlenecks.append(f"Expected {total_requests_expected} calls exceeds RPD limit of {rpd}.")
        elif min_minutes_for_rpm > 1:
            bottlenecks.append(f"At {rpm} RPM, batch requires {min_minutes_for_rpm} minutes pacing to avoid HTTP 429.")

        return {
            "batch_size": batch_size,
            "total_calls_including_retries": total_requests_expected,
            "estimated_retries": expected_retries,
            "average_case": {
                "input_tokens": avg_total_in,
                "output_tokens": avg_total_out,
                "total_tokens": avg_total_tokens,
                "cost_usd": avg_total_cost
            },
            "conservative_case": {
                "input_tokens": p90_total_in,
                "output_tokens": p90_total_out,
                "total_tokens": p90_total_tokens,
                "cost_usd": p90_total_cost
            },
            "feasibility": {
                "status": feasibility_status,
                "min_pacing_minutes": min_minutes_for_rpm,
                "recommended_delay_sec": safe_delay_per_submission_sec,
                "daily_quota_consumed_pct": rpd_pct,
                "bottlenecks": bottlenecks
            }
        }

    @staticmethod
    def _percentile(data: List[float], p: float) -> float:
        if not data:
            return 0.0
        k = (len(data) - 1) * (p / 100.0)
        f = math.floor(k)
        c = math.ceil(k)
        if f == c:
            return float(data[int(k)])
        d0 = data[int(f)] * (c - k)
        d1 = data[int(c)] * (k - f)
        return float(d0 + d1)

    @staticmethod
    def _get_empty_metrics() -> Dict[str, Any]:
        quotas = UsageService.get_quota_settings()
        proj_40 = UsageService._calculate_batch_projection(
            batch_size=40, avg_in_tok=2400, avg_out_tok=650, avg_tot_tok=3050,
            avg_cost=0.00038, p90_in_tok=3100, p90_out_tok=850, p90_tot_tok=3950,
            p90_cost=0.00049, retry_rate_pct=5.0, rpm=quotas["rpm_limit"],
            tpm=quotas["tpm_limit"], rpd=quotas["rpd_limit"]
        )
        proj_50 = UsageService._calculate_batch_projection(
            batch_size=50, avg_in_tok=2400, avg_out_tok=650, avg_tot_tok=3050,
            avg_cost=0.00038, p90_in_tok=3100, p90_out_tok=850, p90_tot_tok=3950,
            p90_cost=0.00049, retry_rate_pct=5.0, rpm=quotas["rpm_limit"],
            tpm=quotas["tpm_limit"], rpd=quotas["rpd_limit"]
        )
        return {
            "summary": {
                "total_requests": 0, "successful_requests": 0, "failed_requests": 0,
                "retry_count": 0, "retry_rate_pct": 0.0, "failure_rate_pct": 0.0,
                "total_estimated_cost_usd": 0.0,
                "priced_request_count": 0,
                "unpriced_request_count": 0,
                "pricing_version": settings.PRICING_VERSION,
                "pricing_versions_recorded": []
            },
            "latency": {"average_ms": 0, "median_ms": 0, "p95_ms": 0},
            "per_paper_metrics": {
                "sample_count": 0, "avg_input_tokens": 0, "median_input_tokens": 0,
                "avg_output_tokens": 0, "median_output_tokens": 0, "avg_total_tokens": 0,
                "median_total_tokens": 0, "avg_cost_usd": 0.0, "p90_cost_usd": 0.0,
                "realtime": {
                    "sample_count": 0, "avg_input_tokens": 0, "avg_output_tokens": 0,
                    "avg_total_tokens": 0, "avg_cost_usd": 0.0
                },
                "batch": {
                    "sample_count": 0, "avg_input_tokens": 0, "avg_output_tokens": 0,
                    "avg_total_tokens": 0, "avg_cost_usd": 0.0
                }
            },
            "quota_settings": quotas,
            "projections": {"batch_40": proj_40, "batch_50": proj_50},
            "active_key_count": len(settings.configured_api_keys),
            "recent_events": [],
            "gcp_paid": {
                "is_configured": settings.is_gcp_paid_configured,
                "project_id": settings.GCP_PROJECT_ID,
                "location": settings.GCP_LOCATION,
                "service_account_email": settings.GCP_SERVICE_ACCOUNT_EMAIL,
                "total_requests": 0,
                "successful_requests": 0,
                "failed_requests": 0,
                "success_rate_pct": 0.0,
                "total_spent_usd": 0.0,
                "total_estimated_cost_usd": 0.0,
                "priced_request_count": 0,
                "unpriced_request_count": 0,
                "total_input_tokens": 0,
                "total_output_tokens": 0,
                "total_thinking_tokens": 0,
                "total_cached_tokens": 0,
                "avg_latency_ms": 0,
                "error_breakdown": {},
                "recent_events": []
            }
        }

usage_service = UsageService()
