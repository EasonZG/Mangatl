from __future__ import annotations

import re
import unicodedata


def _normalize(text: str) -> str:
    # NFKC 会把全角数字、全角逗号/连字符转换到 ASCII。
    value = unicodedata.normalize("NFKC", text)
    value = value.replace("~", "-").replace("–", "-").replace("—", "-")
    value = re.sub(r"[\s、;；]+", ",", value)
    return value.strip()


def parse_page_ranges(text: str, total: int) -> list[int]:
    """把打印式页码表达式解析为 0 基索引列表。

    支持 ``1-5, 8, 10-12``、全角数字/逗号/连字符、空格、``全部``/``all``。
    反向范围按 min/max 规范化；结果去重并升序。非法输入抛 ValueError。
    """

    total = int(total)
    if total <= 0:
        raise ValueError("没有可选择的页面。")

    raw = _normalize(text)
    if not raw:
        raise ValueError("请输入页码，例如 1-5, 8。")
    if raw.lower() in {"全部", "all", "all pages", "everything"}:
        return list(range(total))

    indices: set[int] = set()
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        if token.lower() in {"全部", "all"}:
            indices.update(range(total))
            continue
        match = re.fullmatch(r"(\d+)\s*(?:-\s*(\d+))?", token)
        if match is None:
            raise ValueError(f"无法识别的页码或范围：{part.strip() or token}")
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) is not None else start
        low, high = min(start, end), max(start, end)
        if low < 1 or high > total:
            raise ValueError(f"页码超出范围：{token}（共 {total} 页）")
        indices.update(range(low - 1, high))

    if not indices:
        raise ValueError("没有选中任何页面。")
    return sorted(indices)
