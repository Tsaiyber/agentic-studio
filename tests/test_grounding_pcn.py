"""PCN 核验器单测：显示值按策略对源真值机检（少误报、抓真错）。"""

from agentic_studio.grounding import Claim, compare_by_policy, matches_any, verify_number


def test_exact_strips_thousands_and_percent():
    # 千分位 / 百分号差异不算错（exact 去掉它们后相等）
    assert compare_by_policy("1,234", Claim("1234"), {"type": "exact"})
    assert compare_by_policy("1234", Claim("1,234"), {"type": "exact"})
    assert compare_by_policy("5.7%", Claim("5.7"), {"type": "exact"})
    assert not compare_by_policy("1235", Claim("1234"), {"type": "exact"})


def test_percent_form():
    assert verify_number("5.7%", 0.057, {"type": "percent"})
    assert not verify_number("5.7%", 0.06, {"type": "percent"})


def test_abbr_form():
    assert verify_number("1.2M", 1_200_000, {"type": "abbr"})
    assert verify_number("3k", 3000, {"type": "abbr"})
    assert not verify_number("1.2M", 1_300_000, {"type": "abbr"})


def test_rounded_and_tolerance():
    assert verify_number("5.7", 5.74, {"type": "rounded", "decimals": 1})
    assert not verify_number("5.7", 5.74, {"type": "exact"})
    assert verify_number("100", 102, {"type": "tolerance", "tolerance": 0.05})
    assert not verify_number("100", 102, {"type": "tolerance", "tolerance": 0.01})


def test_ratio_range_year():
    # ratio policy = 比率串对比率串（3/4 与 6/8 同为 0.75）
    assert compare_by_policy("3 in 4", Claim("6/8"), {"type": "ratio"})
    assert not compare_by_policy("3/4", Claim("2/3"), {"type": "ratio"})
    assert verify_number("3/4", 0.75)   # 比率 vs float → 走 auto 命中
    assert compare_by_policy("between 10 and 20", Claim(15), {"type": "range"})
    assert not compare_by_policy("between 10 and 20", Claim(25), {"type": "range"})
    assert compare_by_policy("in 2024", Claim("2024"), {"type": "year"})


def test_auto_tries_everything():
    # auto 默认：放过格式差异，2% 容差兜底
    assert verify_number("1,200,000", 1_200_000)          # 千分位
    assert verify_number("1.2M", 1_200_000)               # 缩写
    assert verify_number("5.7%", 5.7)                     # % 经 exact 去号
    assert verify_number("5.7", 5.74)                     # rounded(0)? 6 vs 6 → True
    assert verify_number("100", 101)                      # 2% 容差内
    assert not verify_number("100", 110)                  # 超 2% → 抓


def test_catches_real_hallucination():
    # 真错必须抓：83.0 对不上源真值 73.9
    assert not verify_number("83.0", 73.9)
    assert not verify_number("540", 399)


def test_matches_any_is_number_check_usecase():
    # 数字护栏：正文数字 vs 本节证据数字集——格式不同也认（旧 number_check 会误杀）
    ev = [1234, 5678, 0.057, 399]
    assert matches_any("1,234", ev)        # 千分位
    assert matches_any("5.7%", ev)         # 5.7% → 0.057
    assert matches_any("399", ev)
    assert not matches_any("999", ev)      # 编造 → 抓
