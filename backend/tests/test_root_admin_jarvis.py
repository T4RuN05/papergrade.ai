import pytest

from backend.app.chat.orchestrator import _system_prompt
from backend.app.chat.root_admin_tools import (
    ROOT_ADMIN_TOOL_NAMES,
    _validate_readonly_sql,
    execute_root_admin_tool,
)


def test_root_admin_tools_registered():
    assert "root_query_activity" in ROOT_ADMIN_TOOL_NAMES
    assert "root_run_sql" in ROOT_ADMIN_TOOL_NAMES
    assert "root_live_system_health" in ROOT_ADMIN_TOOL_NAMES
    assert "root_query_users" in ROOT_ADMIN_TOOL_NAMES


def test_validate_readonly_sql_allows_safe_queries():
    assert _validate_readonly_sql("SELECT id, name FROM institutes LIMIT 5;") == (
        "SELECT id, name FROM institutes LIMIT 5"
    )
    cte = "WITH c AS (SELECT id FROM exams LIMIT 5) SELECT id FROM c"
    assert _validate_readonly_sql(cte) == cte
    chat_meta = "SELECT id, session_id, user_id, sender, created_at FROM chat_messages LIMIT 5"
    assert _validate_readonly_sql(chat_meta) == chat_meta


@pytest.mark.parametrize(
    "bad_sql",
    [
        "",
        "DELETE FROM exams WHERE id = 'x'",
        "UPDATE users SET is_active = 0",
        "INSERT INTO institutes (id, name) VALUES ('a', 'b')",
        "DROP TABLE exams",
        "COPY users TO '/tmp/out'",
        "SELECT id FROM institutes; DROP TABLE exams",
        "SELECT id FROM institutes -- comment",
        "SELECT id /* comment */ FROM institutes",
        "SELECT * FROM users LIMIT 1",
        "SELECT u.* FROM users u LIMIT 1",
        "SELECT * FROM user_sessions LIMIT 1",
        "SELECT * FROM google_storage_connections LIMIT 1",
        "SELECT * FROM password_reset_requests LIMIT 1",
        "SELECT * FROM push_subscriptions LIMIT 1",
        "SELECT * FROM chat_messages LIMIT 1",
        "SELECT id, content FROM chat_messages LIMIT 1",
        "SELECT artifacts_json FROM chat_messages LIMIT 1",
        "SELECT id, password_hash FROM users LIMIT 1",
        "SELECT encrypted_refresh_token FROM google_storage_connections",
        "SELECT reset_token FROM password_reset_requests",
        "SELECT otp_hash FROM password_reset_requests",
        "SELECT token_hash FROM user_sessions",
        "SELECT p256dh FROM push_subscriptions",
        "SELECT ip_address FROM user_sessions",
        "SELECT pg_sleep(5)",
    ],
)
def test_validate_readonly_sql_blocks_unsafe_and_private_queries(bad_sql):
    with pytest.raises(ValueError):
        _validate_readonly_sql(bad_sql)


def test_root_run_sql_executes_and_redacts_defensively():
    res = execute_root_admin_tool(
        "root_run_sql",
        {"sql": "SELECT id, name, code FROM institutes LIMIT 5", "purpose": "smoke test"},
    )
    assert "error" not in res
    assert res["row_count"] <= 5
    assert "id" in res["columns"]
    assert isinstance(res["rows"], list)

    blocked = execute_root_admin_tool(
        "root_run_sql",
        {"sql": "SELECT id, password_hash FROM users LIMIT 1"},
    )
    assert "error" in blocked


def test_root_query_activity_resolves_test_institute():
    res = execute_root_admin_tool(
        "root_query_activity",
        {"institute": "TEST INSTITUTE", "hours": 720, "limit": 10},
    )
    assert "error" not in res
    assert res["window_hours"] == 720
    assert "recent_active_users" in res
    assert "recent_audit_actions" in res
    assert isinstance(res["counts_by_role"], dict)


def test_root_live_system_health_returns_runtime_sections():
    res = execute_root_admin_tool("root_live_system_health", {})
    assert "error" not in res
    for key in ("process", "db_pools", "workers", "gemini_key_pool", "ops_pulse"):
        assert key in res
    assert "main" in res["db_pools"]
    assert "chat" in res["db_pools"]
    assert "brevo_emails_24h" in res["ops_pulse"]
    assert "drive_connections" in res["ops_pulse"]


def test_root_admin_prompt_is_decoupled_jarvis():
    prompt = _system_prompt("ROOT_ADMIN")
    assert "never send a staff user to /analytics or /admin/reports" not in prompt
    assert "root_run_sql" in prompt
    assert "root_query_activity" in prompt
    assert "root_live_system_health" in prompt
    assert "PRIVACY & SAFETY INVARIANT" in prompt


def test_prompt_payload_includes_live_server_clock():
    from backend.app.chat.orchestrator import _build_prompt_payload

    payload = _build_prompt_payload("ROOT_ADMIN", {}, [], "what time is it")
    assert "CURRENT_SERVER_TIME:" in payload
    assert "IST (UTC+05:30)" in payload

    health = execute_root_admin_tool("root_live_system_health", {})
    assert "current_time_ist" in health["process"]
    assert "current_time_utc" in health["process"]
