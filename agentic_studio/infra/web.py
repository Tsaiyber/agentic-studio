"""网络搜索 / 读取工具 —— 可换 provider，联网可开关（架构 §9 / §5.5）。

provider 选择：显式参数 > env `AS_WEB_PROVIDER` > 默认 `"jina"`。
- **jina（默认）**：`s.jina.ai` 搜索 + `r.jina.ai` 读取。**2026-08 实测：搜索端点已改为强制
  鉴权，无 `JINA_API_KEY` 会 401**（此前无 key 可用，该说法已过时）；读取端点仍可无 key 用。
- **cloudflare / kitesurf（需 `CLOUDFLARE_ACCOUNT_ID` + `CLOUDFLARE_API_TOKEN`）**：
  Cloudflare Browser Run 的 REST 快捷动作，`?browser=kitesurf` opt-in 到 Kitesurf 引擎
  （2026-08 发布的 agent 专用浏览器：Rust 写、跑在 Workers 的 V8 isolate 里、不带 Chromium）。
  与前两者的本质区别：**它是真浏览器**，能跑 JS 渲染页、能结构化抽取，
  而 jina reader 只能取静态正文。
  搜索槽 CF 不直接提供索引——本 provider 让浏览器去**浏览 DuckDuckGo 的无 JS 结果页**再解析，
  故一个 token 同时补上搜索与读取两个槽。
- **tavily（需 `TAVILY_API_KEY`）**：`TavilySearch` + `TavilyExtract`。缺 key 自动退回 jina。
- **none / off / disabled**：返回空表（关闭联网）。

`web_ready()` 供上层在**装配前**判断联网是否真能用——各 provider 现在都要 key，不该等到
agent 跑到一半才吃 401。

"联网开关"在两处：① 本文件 provider=none；② 上层 `build_session(enable_web=...)`
（CLI `--web/--no-web`）。仅 infra 可 import langchain / 发网络请求。
"""

from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_PROVIDER = "jina"
_JINA_SEARCH = "https://s.jina.ai/"
_JINA_READ = "https://r.jina.ai/"
_MAX_READ_CHARS = 20_000
_OFF = {"", "none", "off", "disabled", "false", "0"}

# —— Cloudflare Browser Run（Kitesurf 引擎）——
_CF_API = "https://api.cloudflare.com/client/v4/accounts/{acct}/browser-run/{action}"
_CF_ENGINE = "kitesurf"  # ?browser=kitesurf 才走 Kitesurf；不传则用默认 Chromium
# DDG 的无 JS 结果页：Kitesurf 拿它当"搜索索引"。lite 版最省 token 且结构最稳。
_DDG_LITE = "https://lite.duckduckgo.com/lite/?q="


def _cf_creds() -> tuple[str, str] | None:
    """Cloudflare Browser Run 需要 account id + 带 `Browser Rendering - Edit` 权限的 token。"""
    acct = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    token = os.environ.get("CLOUDFLARE_API_TOKEN")
    return (acct, token) if acct and token else None


def resolve_provider(provider: str | None = None) -> str:
    """显式参数 > env AS_WEB_PROVIDER > 'jina'；缺 key 的 provider 退回 jina。"""
    p = (provider or os.environ.get("AS_WEB_PROVIDER") or DEFAULT_PROVIDER).strip().lower()
    if p in _OFF:
        return "none"
    if p == "kitesurf":
        p = "cloudflare"  # 引擎名当 provider 别名，少一个记忆负担
    if p == "tavily" and not os.environ.get("TAVILY_API_KEY"):
        logger.warning("web provider=tavily 但 TAVILY_API_KEY 未设置 → 退回 jina。")
        return "jina"
    if p == "cloudflare" and _cf_creds() is None:
        logger.warning(
            "web provider=cloudflare 但 CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN 未设置 "
            "→ 退回 jina。"
        )
        return "jina"
    return p


def web_ready(provider: str | None = None) -> bool:
    """联网检索现在是否真的可用（有对应 key）。各 provider 现在都要鉴权。"""
    p = resolve_provider(provider)
    if p == "none":
        return False
    if p == "tavily":
        return bool(os.environ.get("TAVILY_API_KEY"))
    if p == "cloudflare":
        return _cf_creds() is not None
    # jina：读取端点无 key 仍可用，但搜索端点已强制鉴权 → 无 key 视为「不可用」
    return bool(os.environ.get("JINA_API_KEY"))


def make_web_tools(provider: str | None = None, *, max_results: int = 5) -> list[Any]:
    """返回 web 工具（[web_search, web_read] 或 Tavily 等价物）。none / 失败 → 空表。"""
    p = resolve_provider(provider)
    if p == "none":
        return []
    if p == "tavily":
        return _tavily_tools(max_results)
    if p == "cloudflare":
        return _cloudflare_tools(max_results)
    if p != "jina":
        logger.warning("未知 web provider '%s' → 退回 jina。", p)
    if not os.environ.get("JINA_API_KEY"):
        logger.warning(
            "web provider=jina 但 JINA_API_KEY 未设置 —— s.jina.ai 已强制鉴权，"
            "web_search 会返回 401（jina.ai 可免费申请 key）。"
        )
    return _jina_tools(max_results)


def _jina_headers(*, json_accept: bool) -> dict[str, str]:
    h: dict[str, str] = {}
    if json_accept:
        h["Accept"] = "application/json"
    key = os.environ.get("JINA_API_KEY")
    if key:
        h["Authorization"] = f"Bearer {key}"
    return h


def _jina_tools(max_results: int) -> list[Any]:
    try:
        import httpx
        from langchain_core.tools import tool
    except Exception as exc:  # noqa: BLE001
        logger.warning("jina web 工具不可用（缺 httpx / langchain_core）：%s", exc)
        return []

    @tool
    def web_search(query: str, top_k: int = max_results) -> str:
        """互联网搜索（Jina s.jina.ai，免费）。返回前若干结果（标题 / URL / 摘要）。

        query 要短而具体（1–4 个关键短语）。拿到 URL 后用 web_read 抓全文再存档。
        """
        try:
            resp = httpx.get(
                _JINA_SEARCH,
                params={"q": query},
                headers={**_jina_headers(json_accept=True), "X-Respond-With": "no-content"},
                timeout=httpx.Timeout(30.0),
            )
            resp.raise_for_status()
            data = resp.json().get("data") or []
        except Exception as exc:  # noqa: BLE001
            return f"搜索失败（{type(exc).__name__}）：{exc}"
        if not data:
            return f"无结果：{query}"
        out: list[str] = []
        for i, item in enumerate(data[: int(top_k)], 1):
            title = item.get("title") or ""
            url = item.get("url") or ""
            snippet = (item.get("description") or item.get("content") or "")[:300]
            out.append(f"[{i}] {title}\n{url}\n{snippet}".rstrip())
        return "\n\n".join(out)

    @tool
    def web_read(url: str) -> str:
        """抓取一个 URL 的正文（Jina r.jina.ai，免费），返回 markdown。

        archive-first：把返回内容用 write_file 存到 knowledge_base/sources/<slug>.md 后再做笔记。
        """
        try:
            resp = httpx.get(
                _JINA_READ + url,
                headers=_jina_headers(json_accept=False),
                timeout=httpx.Timeout(60.0),
                follow_redirects=True,
            )
            resp.raise_for_status()
            text = resp.text
        except Exception as exc:  # noqa: BLE001
            return f"读取失败 {url}（{type(exc).__name__}）：{exc}"
        if len(text) > _MAX_READ_CHARS:
            text = text[:_MAX_READ_CHARS] + "\n…(已截断；如需更多，读更具体的子页)"
        return text

    return [web_search, web_read]


def _cf_post(action: str, payload: dict, *, timeout: float = 90.0) -> tuple[bool, Any]:
    """调一个 Browser Run 快捷动作。返回 (ok, result 或错误说明)，不抛异常。"""
    creds = _cf_creds()
    if creds is None:
        return False, "未配置 CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN"
    acct, token = creds
    try:
        import httpx

        resp = httpx.post(
            _CF_API.format(acct=acct, action=action),
            params={"browser": _CF_ENGINE},
            headers={"Authorization": f"Bearer {token}"},
            json=payload,
            timeout=httpx.Timeout(timeout),
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"
    if resp.status_code >= 400:
        # CF 的错误体是 {"errors":[{"code":..,"message":..}]}，直接透出比 raise 更好定位
        return False, f"HTTP {resp.status_code}: {resp.text[:300]}"
    try:
        body = resp.json()
    except Exception:  # noqa: BLE001 —— /markdown 等可能直接返回纯文本
        return True, resp.text
    if isinstance(body, dict) and not body.get("success", True):
        return False, f"CF 返回 success=false: {str(body.get('errors') or body)[:300]}"
    return True, body.get("result", body) if isinstance(body, dict) else body


def _unwrap_ddg(url: str) -> str:
    """DDG 结果页的外链是 `//duckduckgo.com/l/?uddg=<被编码的真实 URL>`，还原成真实 URL。"""
    if "duckduckgo.com/l/" not in url:
        return url
    from urllib.parse import parse_qs, unquote, urlparse

    q = parse_qs(urlparse(url if "//" not in url[:2] else "https:" + url).query)
    target = (q.get("uddg") or [""])[0]
    return unquote(target) if target else url


def _parse_ddg_markdown(md: str, top_k: int) -> list[tuple[str, str]]:
    """从 DDG 结果页的 markdown 里抽 (标题, URL)，滤掉 DDG 自身的导航链接。"""
    import re

    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for title, raw in re.findall(r"\[([^\]]+)\]\(([^)]+)\)", md):
        url = _unwrap_ddg(raw.strip())
        title = title.strip()
        if not url.startswith("http") or "duckduckgo.com" in url:
            continue  # 导航/设置/翻页等站内链接
        if len(title) < 3 or url in seen:
            continue
        seen.add(url)
        out.append((title, url))
        if len(out) >= top_k:
            break
    return out


def _cloudflare_tools(max_results: int) -> list[Any]:
    """Cloudflare Browser Run（Kitesurf 引擎）：真浏览器，故读取/抽取比 jina reader 强。

    搜索：CF 不提供搜索索引，故让浏览器去浏览 DDG 无 JS 结果页再解析——一个 token 两个槽。
    """
    try:
        from langchain_core.tools import tool
    except Exception as exc:  # noqa: BLE001
        logger.warning("cloudflare web 工具不可用（缺 langchain_core）：%s", exc)
        return []

    @tool
    def web_search(query: str, top_k: int = max_results) -> str:
        """互联网搜索（Kitesurf 浏览 DuckDuckGo）。返回前若干结果（标题 / URL）。

        query 要短而具体（1–4 个关键短语）。拿到 URL 后用 web_read 抓正文再存档。
        """
        from urllib.parse import quote_plus

        ok, res = _cf_post("markdown", {"url": _DDG_LITE + quote_plus(query)})
        if not ok:
            return f"搜索失败：{res}"
        md = res if isinstance(res, str) else str(res)
        hits = _parse_ddg_markdown(md, int(top_k))
        if not hits:
            return f"无结果：{query}"
        return "\n\n".join(f"[{i}] {t}\n{u}" for i, (t, u) in enumerate(hits, 1))

    @tool
    def web_read(url: str) -> str:
        """抓取一个 URL 的正文（Kitesurf 渲染后转 markdown），返回 markdown。

        与 jina reader 的区别：这是真浏览器，**JS 渲染后**的页面也能拿到正文。
        archive-first：把返回内容用 write_file 存到 knowledge_base/sources/<slug>.md 后再做笔记。
        """
        ok, res = _cf_post("markdown", {"url": url})
        if not ok:
            return f"读取失败 {url}：{res}"
        text = res if isinstance(res, str) else str(res)
        if len(text) > _MAX_READ_CHARS:
            text = text[:_MAX_READ_CHARS] + "\n…(已截断；如需更多，读更具体的子页)"
        return text

    @tool
    def web_extract(url: str, instruction: str) -> str:
        """从网页**结构化抽取**字段（Kitesurf `/json`，由 CF 侧模型按 instruction 抽）。

        用于"把这页的价格/日期/表格抽成 JSON"这类需求——比先 web_read 再让本会话解析省 token。
        instruction 写清要抽哪些字段，例如"抽出公司名、发布日期、营收数字，返回 JSON"。
        """
        ok, res = _cf_post("json", {"url": url, "prompt": instruction})
        if not ok:
            return f"抽取失败 {url}：{res}"
        import json as _json

        try:
            return _json.dumps(res, ensure_ascii=False, indent=2)[:_MAX_READ_CHARS]
        except Exception:  # noqa: BLE001
            return str(res)[:_MAX_READ_CHARS]

    return [web_search, web_read, web_extract]


def _tavily_tools(max_results: int) -> list[Any]:
    tools: list[Any] = []
    try:
        from langchain_tavily import TavilySearch

        tools.append(TavilySearch(max_results=max_results))
    except Exception as exc:  # noqa: BLE001
        logger.warning("TavilySearch 构造失败（%s）→ 退回 jina。", exc)
        return _jina_tools(max_results)
    try:
        from langchain_tavily import TavilyExtract

        tools.append(TavilyExtract())
    except Exception:  # extract 可选
        pass
    return tools
