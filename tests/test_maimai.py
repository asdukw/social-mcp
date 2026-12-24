"""脉脉适配器的离线测试。"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from social_mcp.platforms import maimai


class FakeEvalPage:
    def __init__(self, result: Any) -> None:
        self.result = result

    async def evaluate(self, _: str) -> Any:
        return self.result


def test_search_url_encodes_query() -> None:
    url = maimai._search_url("AI 招聘")
    assert url.startswith("https://maimai.cn/web/search_center?")
    assert "highlight=true" in url
    assert "type=feed" in url
    assert "query=AI+%E6%8B%9B%E8%81%98" in url


def test_extract_search_posts_parses_structured_items() -> None:
    payload = [
        {
            "id": "1936715389",
            "url": "https://maimai.cn/community/feed-detail/1936715389?fid=1936715389&efid=tok",
            "author": "陈韡",
            "title": "分享一个 offer 选择",
            "text": "分享一个 offer 选择\n第二行",
            "metrics": {"likes": "1", "shares": "1", "comments": "10"},
            "media": ["https://example.com/a.jpg"],
        }
    ]
    posts = asyncio.run(maimai._extract_search_posts(FakeEvalPage(json.dumps(payload))))
    assert len(posts) == 1
    post = posts[0]
    assert post.platform == "maimai"
    assert post.post_id == "1936715389"
    assert post.url.endswith("efid=tok")
    assert post.author == "陈韡"
    assert post.title == "分享一个 offer 选择"
    assert post.text.endswith("第二行")
    assert post.metrics == {"likes": "1", "shares": "1", "comments": "10"}
    assert post.media == ["https://example.com/a.jpg"]


def test_extract_search_posts_returns_empty_on_invalid_payload() -> None:
    assert asyncio.run(maimai._extract_search_posts(FakeEvalPage(""))) == []
    assert asyncio.run(maimai._extract_search_posts(FakeEvalPage("not-json"))) == []
    assert asyncio.run(maimai._extract_search_posts(FakeEvalPage("{}"))) == []
