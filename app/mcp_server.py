"""MCP 서버 (stdio). 연결한 AI가 답변을 쓰므로 Anthropic API 크레딧을 쓰지 않는다.

모두 읽기 전용이다. 제보에 보내는 답변은 관리자 화면에서 사람이 작성한다.
"""
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from app import schools, service

server = MCPServer("sugang", title="대구경북 수강신청 길잡이", instructions=(
    "대구·경북 대학생의 수강신청이 어디서 막혔는지 찾는다. 학생의 학교를 먼저 확인하고 search_rules로 그 학교의 규정만 찾아 답한다. "
    "규정에 없는 숫자나 날짜는 지어내지 않고 학교에 확인하라고 말한다. 다른 학교의 규정을 대신 쓰지 않는다. "
    "답변에 출처 링크(source)와 기준 시점(answered_on)을 함께 적는다."))
READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


@server.tool(annotations=READ)
def list_schools() -> list[dict]:
    """대구·경북 4년제 대학 목록과 학교별로 확인된 규정 수, 수강신청 일정을 보여준다. 규정이 비어 있으면 아직 확인하지 못한 학교다."""
    return [{"name": s["name"], "city": s["city"], "url": s["url"], "contact": s["contact"], "rules": s["rules"], "schedule": s["schedule"]}
            for s in service.school_list()]


@server.tool(annotations=READ)
def search_rules(
    school: Annotated[str, Field(description="학교 이름. '경북대', '대가대' 같은 줄임말도 된다", min_length=1, max_length=50)],
    query: Annotated[str, Field(description="막힌 상황. 후속 질문이면 앞 내용을 포함한 완전한 문장", min_length=1, max_length=1000)],
    limit: Annotated[int, Field(description="최대 결과 수", ge=1, le=20)] = 5,
) -> list[dict]:
    """한 학교의 공식 수강신청 규정에서 상황에 맞는 내용을 찾는다. 관련도 순이며, 무관한 규정이 섞일 수 있다."""
    found = schools.find(school)
    if not found:
        raise ToolError(f"'{school}'을(를) 하나로 찾지 못했습니다. list_schools로 정식 이름을 확인해 주세요.")
    try:
        return service.search(found, query, limit)
    except service.NoRecords as e:
        raise ToolError(str(e))


@server.tool(annotations=READ)
def list_open_requests() -> list[dict]:
    """운영자의 답변을 기다리는 규정 추가 요청과 오류 제보를 오래된 순으로 보여준다."""
    return service.open_requests()


@server.tool(annotations=READ)
def usage_summary() -> dict:
    """웹과 CLI 챗봇의 누적 질문 수, 토큰, 비용(USD)을 보여준다. MCP로 한 검색은 포함되지 않는다."""
    return service.usage_totals()


def main():
    server.run()


if __name__ == "__main__":
    main()
