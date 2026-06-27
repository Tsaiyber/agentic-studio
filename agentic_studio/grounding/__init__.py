"""grounding —— 确定性可信交付的核验原语（护城河）。

`pcn`：Proof-Carrying Numbers 核验器（显示值按策略对源真值机检），供 writing 数字护栏
与 plotting/交付物的"逐数对源核验 + verified/unverified 标记"复用。
"""

from .pcn import Claim, compare_by_policy, matches_any, verify_number

__all__ = ["Claim", "compare_by_policy", "matches_any", "verify_number"]
