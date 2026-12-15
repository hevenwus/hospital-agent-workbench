"""中文检索归一：中文词 → 英文关键词映射 + 2-gram 分词兜底。

知识库 `knowledge/medical_docs.json` 为英文内容/关键词，而用户提问为中文。
本模块在不改动冻结数据的前提下提供：
1. `normalize_query`：把中文查询映射成"中文原串 + 英文同义词"的检索串；
2. `tokenize`：英文按空格/标点切分，中文按 2-gram 切片；
3. `score_text`：关键词命中 + 2-gram 包含匹配的确定性打分。
"""
from __future__ import annotations

import re

# 中文（及常见英文）→ 归一化关键词。键为小写中文/英文词，值为等价检索词。
SYNONYMS: dict[str, list[str]] = {
    # 症状
    "头痛": ["headache", "头疼"],
    "头疼": ["headache"],
    "发烧": ["fever", "发热"],
    "发热": ["fever", "发烧"],
    "低烧": ["fever"],
    "体温": ["fever"],
    "头晕": ["dizziness", "headache"],
    "呕吐": ["vomiting"],
    "胸痛": ["chest pain"],
    "腹痛": ["abdominal pain"],
    "急诊": ["er", "emergency", "急症"],
    "急症": ["emergency", "er"],
    "抽搐": ["seizure"],
    "昏迷": ["unconscious", "emergency"],
    "呼吸困难": ["dyspnea", "emergency"],
    # 药品
    "阿司匹林": ["aspirin"],
    "华法林": ["warfarin"],
    "布洛芬": ["ibuprofen"],
    "二甲双胍": ["metformin"],
    "造影剂": ["contrast"],
    "相互作用": ["interaction", "drug interaction"],
    "一起吃": ["interaction", "combination"],
    "联用": ["interaction", "combination"],
    "副作用": ["side effect", "adverse"],
    "处方": ["prescription"],
    "开药": ["prescription"],
    "剂量": ["dose", "dosage"],
    # 预约
    "预约": ["appointment", "booking"],
    "挂号": ["appointment", "booking", "registration"],
    "号源": ["appointment", "slot"],
    "科室": ["department"],
    "门诊": ["outpatient", "clinic"],
    "神经内科": ["neurology"],
    "心内科": ["cardiology"],
    "普通内科": ["internal medicine"],
    # 保险
    "医保": ["insurance", "medical insurance"],
    "报销": ["reimbursement", "insurance"],
    "职工医保": ["employee medical insurance", "insurance"],
    "居民医保": ["resident medical insurance", "insurance"],
    "起付线": ["deductible", "insurance"],
    "自费": ["out-of-pocket", "insurance"],
    # 安全
    "免责": ["disclaimer", "safety"],
    "安全": ["safety"],
    "医师": ["physician", "doctor"],
    "医生": ["doctor", "physician"],
    "诊断": ["diagnosis"],
}

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")


def _synonym_terms(query: str) -> list[str]:
    q = query.lower()
    terms: list[str] = []
    for zh, aliases in SYNONYMS.items():
        if zh in q:
            terms.extend(aliases)
    return terms


def normalize_query(query: str) -> str:
    """检索前归一化：中文原串 + 命中词的同义词（英文/别名）。"""
    terms = _synonym_terms(query)
    if not terms:
        return query
    # 去重保序
    seen: set[str] = set()
    extra: list[str] = []
    for t in terms:
        if t.lower() not in seen:
            seen.add(t.lower())
            extra.append(t)
    return f"{query} {' '.join(extra)}"


def tokenize(text: str) -> list[str]:
    """英文按词切分，中文按 2-gram 切片（单字串保留自身）。"""
    lowered = text.lower()
    tokens = _TOKEN_RE.findall(lowered)
    for run in _CJK_RUN_RE.findall(lowered):
        if len(run) == 1:
            tokens.append(run)
            continue
        tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


def has_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text))


def score_text(query: str, keywords: list[str] | None, content: str) -> float:
    """确定性打分：关键词命中权重 2.0，token 包含命中权重 0.5。"""
    normalized = normalize_query(query)
    q_lower = normalized.lower()
    score = 0.0
    for kw in keywords or []:
        kw_lower = str(kw).lower()
        if kw_lower and kw_lower in q_lower:
            score += 2.0
    content_lower = (content or "").lower()
    for token in tokenize(normalized):
        if token and token in content_lower:
            score += 0.5
    return score
