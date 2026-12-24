import json
import os
import subprocess
import sys
from pathlib import Path

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters, stdio_client

from app import cli, db
from tests.test_app import OVER, RECORDS, fake_claude

ROOT = Path(__file__).parent.parent


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("CHATBOT_DB", str(tmp_path / "t.db"))
    monkeypatch.delenv("CHATBOT_MODE", raising=False)
    db.replace_records(RECORDS)


def test_search_json(store, capsys):
    assert cli.main(["search", "-s", "대가대", "재수강", "조건", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["category"] == "재수강"


def test_ask_logs_usage(store, capsys, monkeypatch):
    client = fake_claude({"status": "answered", "answer": "18학점입니다.", "source_ids": [OVER]})
    monkeypatch.setattr("anthropic.Anthropic", lambda **k: client)
    assert cli.main(["ask", "-s", "대구가톨릭대", "20231234 최대 몇 학점?"]) == 0
    assert "18학점입니다." in capsys.readouterr().out
    [turn] = db.rows("SELECT * FROM turns")
    assert "20231234" not in turn["question"] and turn["cost_usd"] > 0


def test_unknown_or_unverified_school(store, capsys):
    assert cli.main(["search", "-s", "영신대", "재수강"]) == 1
    assert "https://www.ytus.ac.kr" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(["search", "-s", "서울대", "재수강"])


def test_forwarded_options(store, capsys):
    assert cli.main(["cost", "--per-month", "10", "--input", "1", "--output", "1"]) == 0
    assert "claude-opus-5-6" in capsys.readouterr().out


def test_piped_output_is_utf8(store):
    out = subprocess.run([sys.executable, "-m", "app.cli", "search", "-s", "knu", "재수강"], cwd=ROOT, capture_output=True,
                         env={k: v for k, v in os.environ.items() if k != "PYTHONUTF8"}, check=True).stdout
    assert "재수강" in out.decode("utf-8")


def test_mcp_over_stdio(store):
    async def run():
        params = StdioServerParameters(command=sys.executable, args=["-m", "app.mcp_server"], cwd=ROOT, env=dict(os.environ))
        with anyio.fail_after(30):
            async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
                await s.initialize()
                tools = {t.name for t in (await s.list_tools()).tools}
                found = await s.call_tool("search_rules", {"school": "계명대", "query": "정원이 찬 과목", "limit": 2})
                bad = await s.call_tool("search_rules", {"school": "영신대", "query": "정원"})
                return tools, found, bad
    tools, found, bad = anyio.run(run)
    assert tools == {"list_schools", "search_rules", "list_open_requests", "usage_summary"}
    assert "증원" in str(found.content) and "ytus" in str(bad.content)
    assert "is_error=True" in repr(bad) or "isError=True" in repr(bad)
