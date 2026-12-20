"""跨平台结构化数据模型。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True, slots=True)
class PostRecord:
    """一条帖子/笔记的结构化记录。"""

    platform: str
    url: str
    author: str = ""
    title: str = ""
    text: str = ""
    post_id: str = ""
    published_at: str = ""
    metrics: dict[str, str] = field(default_factory=dict)
    media: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)
