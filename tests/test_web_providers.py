"""web provider 选择与 Cloudflare/Kitesurf 接线 —— hermetic，零网络。

只测**我们这层**能测的：provider 解析、缺 key 的退回、请求形状（URL/参数/鉴权头）、
DDG 结果解析。真实端点行为由联网冒烟负责（见 scripts/smoke_live.py 的思路）。
"""

import pytest

from agentic_studio.infra import web

_CF_ENV = ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("AS_WEB_PROVIDER", "JINA_API_KEY", "TAVILY_API_KEY", *_CF_ENV):
        monkeypatch.delenv(k, raising=False)


def _set_cf(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct123")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok456")


# ── provider 解析 ──


def test_default_is_jina():
    assert web.resolve_provider() == "jina"


def test_off_switches(monkeypatch):
    for off in ("none", "off", "disabled", "0"):
        monkeypatch.setenv("AS_WEB_PROVIDER", off)
        assert web.resolve_provider() == "none"
        assert web.make_web_tools() == []


def test_kitesurf_is_alias_of_cloudflare(monkeypatch):
    _set_cf(monkeypatch)
    monkeypatch.setenv("AS_WEB_PROVIDER", "kitesurf")
    assert web.resolve_provider() == "cloudflare"


def test_cloudflare_without_creds_falls_back_to_jina(monkeypatch):
    monkeypatch.setenv("AS_WEB_PROVIDER", "cloudflare")
    assert web.resolve_provider() == "jina"  # 缺 key 不该静默发出去挨 401


def test_web_ready_per_provider(monkeypatch):
    assert web.web_ready() is False  # jina 无 key：搜索端点已强制鉴权
    monkeypatch.setenv("JINA_API_KEY", "j")
    assert web.web_ready() is True
    monkeypatch.delenv("JINA_API_KEY")
    monkeypatch.setenv("AS_WEB_PROVIDER", "cloudflare")
    assert web.web_ready() is False
    _set_cf(monkeypatch)
    assert web.web_ready() is True


# ── DDG 结果解析（搜索槽靠它，值得钉死）──


def test_unwrap_ddg_redirect():
    raw = "//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa%3Fb%3D1&rut=x"
    assert web._unwrap_ddg(raw) == "https://example.com/a?b=1"
    assert web._unwrap_ddg("https://plain.example/x") == "https://plain.example/x"


def test_parse_ddg_markdown_filters_and_dedups():
    md = """
[Settings](https://duckduckgo.com/settings)
[真实结果一](//duckduckgo.com/l/?uddg=https%3A%2F%2Fa.example%2F1)
[真实结果二](https://b.example/2)
[重复](https://b.example/2)
[x](https://c.example/3)
[结果三](https://c.example/4)
"""
    hits = web._parse_ddg_markdown(md, top_k=5)
    assert [u for _, u in hits] == [
        "https://a.example/1", "https://b.example/2", "https://c.example/4",
    ]  # 站内链接滤掉、重复 URL 去掉、过短标题 'x' 跳过
    assert hits[0][0] == "真实结果一"


def test_parse_ddg_markdown_respects_top_k():
    md = "\n".join(f"[结果{i}](https://e{i}.example/)" for i in range(10))
    assert len(web._parse_ddg_markdown(md, top_k=3)) == 3


# ── 请求形状：URL / ?browser=kitesurf / 鉴权头 ──


def test_cf_post_shapes_request(monkeypatch):
    _set_cf(monkeypatch)
    seen = {}

    class _Resp:
        status_code = 200

        @staticmethod
        def json():
            return {"success": True, "result": "# hi"}

    def _fake_post(url, **kw):
        seen.update(url=url, **kw)
        return _Resp()

    import httpx

    monkeypatch.setattr(httpx, "post", _fake_post)
    ok, res = web._cf_post("markdown", {"url": "https://x.example"})
    assert ok and res == "# hi"
    assert seen["url"].endswith("/accounts/acct123/browser-run/markdown")
    assert seen["params"] == {"browser": "kitesurf"}          # 必须 opt-in 到 Kitesurf
    assert seen["headers"]["Authorization"] == "Bearer tok456"
    assert seen["json"] == {"url": "https://x.example"}


def test_cf_post_surfaces_http_error_instead_of_raising(monkeypatch):
    _set_cf(monkeypatch)

    class _Resp:
        status_code = 403
        text = '{"errors":[{"message":"bad token"}]}'

    import httpx

    monkeypatch.setattr(httpx, "post", lambda url, **kw: _Resp())
    ok, res = web._cf_post("markdown", {"url": "u"})
    assert ok is False and "403" in res and "bad token" in res


def test_cf_post_without_creds_is_graceful(monkeypatch):
    ok, res = web._cf_post("markdown", {"url": "u"})
    assert ok is False and "CLOUDFLARE_ACCOUNT_ID" in res


def test_cloudflare_toolset_names(monkeypatch):
    pytest.importorskip("langchain_core")
    _set_cf(monkeypatch)
    monkeypatch.setenv("AS_WEB_PROVIDER", "kitesurf")
    names = {t.name for t in web.make_web_tools()}
    assert names == {"web_search", "web_read", "web_extract"}  # extract 是 Kitesurf 独有增量
