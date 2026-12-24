"""DB_BACKEND=turso로 실행하면 같은 테스트를 가짜 Turso 위에서 돌린다."""
import os

import httpx2
import pytest

from app import db, turso
from tests.fake_turso import FakeTurso


@pytest.fixture
def fake_turso(tmp_path, monkeypatch):
    server = FakeTurso(tmp_path / "remote.db")
    client = httpx2.Client(transport=httpx2.MockTransport(server), headers={"Authorization": "Bearer tok"})
    monkeypatch.setattr(turso, "_http", lambda: client)
    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://fake.turso.io")
    monkeypatch.setenv("APP_SECRET", "test-secret")
    db._prepare_remote.cache_clear()
    yield server
    assert not server.open, "닫지 않은 연결이 있다"
    db._prepare_remote.cache_clear()


@pytest.fixture(autouse=True)
def backend(request):
    local_only = {"test_old_tickets_are_migrated", "test_old_users_table_gets_columns", "test_vercel_settings", "test_limiter_window",
                  "test_piped_output_is_utf8", "test_mcp_over_stdio"}  # 파일 DB의 이전, 별도 프로세스, 메모리 계산을 다루는 테스트
    if os.environ.get("DB_BACKEND") == "turso" and request.node.originalname not in local_only:
        request.getfixturevalue("fake_turso")
