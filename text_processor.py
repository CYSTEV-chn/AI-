"""
文本处理工具模块
提供文本清洗、字数统计、智能拼接等基础功能
"""

import re
from typing import Tuple


def remove_think_tags(text: str) -> str:
    """移除 <think>...</think> 标签及其内部全部内容"""
    cleaned = re.sub(r'<think>[\s\S]*?</think>', '', text, flags=re.IGNORECASE)
    return cleaned.strip()


def count_chinese_chars(text: str) -> int:
    """
    统计中文字符数量（CJK统一表意文字）
    排除英文、数字、标点、空白等非中文字符
    """
    chinese_pattern = re.compile(r'[一-鿿㐀-䶿]')
    return len(chinese_pattern.findall(text))


def count_total_chars(text: str) -> int:
    """统计文本总字符数（含所有字符，用于粗略估算）"""
    return len(text.replace('\n', '').replace('\r', '').replace(' ', ''))


def truncate_by_ratio(text: str, ratio: float = 0.95) -> str:
    """
    按比例截取文本前 ratio 部分的内容
    尽量在句号、问号、感叹号等句子边界处截断
    """
    if ratio >= 1.0:
        return text
    if ratio <= 0:
        return ""

    total_len = len(text)
    cut_pos = int(total_len * ratio)

    sentence_endings = ['。', '！', '？', '…', '」', '"', '”', '\n']
    search_start = max(0, cut_pos - 50)
    search_text = text[search_start:cut_pos]

    best_pos = cut_pos
    for i in range(len(search_text) - 1, -1, -1):
        if search_text[i] in sentence_endings:
            best_pos = search_start + i + 1
            break

    return text[:best_pos]


def find_overlap(prefix: str, suffix: str, min_match: int = 5, max_search: int = 200) -> int:
    """
    寻找 prefix 尾部与 suffix 头部的重叠字符数
    从 suffix 头部 max_search 字符范围中搜索
    返回重叠的字符数（在prefix尾部的位置）
    """
    search_suffix = suffix[:max_search]
    best_overlap = 0

    for overlap_len in range(min(len(prefix), len(search_suffix), max_search),
                             max(min_match - 1, 0), -1):
        prefix_tail = prefix[-overlap_len:]
        suffix_head = search_suffix[:overlap_len]
        if prefix_tail == suffix_head:
            best_overlap = overlap_len
            break

    return best_overlap


def smart_merge(prefix: str, suffix: str) -> str:
    """
    智能拼接两段文本，自动检测并去除重叠部分
    确保拼接处自然流畅
    """
    if not prefix:
        return suffix
    if not suffix:
        return prefix

    overlap = find_overlap(prefix, suffix)

    if overlap > 0:
        merged = prefix + suffix[overlap:]
    else:
        merged = prefix + '\n' + suffix

    return merged


def extract_after_think(text: str) -> str:
    """
    提取 </think> 标签之后的内容
    若没有 </think> 标签则返回原文本
    """
    match = re.search(r'</think>\s*', text, re.IGNORECASE)
    if match:
        return text[match.end():].strip()
    return text


def clean_model_output(text: str) -> str:
    """
    完整清洗模型输出:
    1. 移除 <think>...</think> 标签及内容
    2. 移除残留的单独 <think> 或 </think> 标签
    3. 清理多余的空白行
    """
    text = remove_think_tags(text)
    text = re.sub(r'</?think>', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\n{4,}', '\n\n\n', text)
    return text.strip()


def format_chapter_header(chapter_number: int, chapter_title: str) -> str:
    """格式化章节标题"""
    return f"**第{chapter_number:03d}章：{chapter_title}**"


def count_words_in_file(filepath: str) -> int:
    """统计文件中的中文字数"""
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            content = f.read()
        return count_chinese_chars(content)
    except FileNotFoundError:
        return 0
