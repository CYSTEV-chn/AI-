"""
核心生成引擎模块
提供分步骤的小说生成方法，支持状态持久化
"""

import asyncio
import logging
import traceback
from typing import Optional, Callable, Any

from config_manager import GenerationConfig, ProjectState
from api_client import APIClient
from prompt_templates import (
    PLOT_EXPAND_PROMPT,
    CHARACTER_DESIGN_PROMPT,
    OUTLINE_FIRST_CHAPTER_PROMPT,
    OUTLINE_NEXT_CHAPTER_PROMPT,
    WRITING_GUIDE_PROMPT,
    CHAPTER_WRITING_PROMPT,
    CHAPTER_CONTINUATION_PROMPT,
    SUMMARY_PROMPT,
)
from text_processor import (
    count_chinese_chars,
    truncate_by_ratio,
    smart_merge,
)

logger = logging.getLogger(__name__)


class NovelGenerator:
    """小说生成引擎 — 分步骤执行模式"""

    def __init__(self, config: GenerationConfig):
        self._config = config
        self._api: Optional[APIClient] = None
        self._stop_requested = False

        # 生成状态
        self._direction: str = ""
        self._plot_mainline: str = ""
        self._character_system: str = ""
        self._outline: dict = {}
        self._novel_setting: str = ""
        self._current_chapter: int = 1
        self._previous_summary: str = ""
        self._previous_chapter_content: str = ""
        # 各章的写作指导缓存 {num: guide_text}
        self._writing_guides: dict = {}
        # 各章正文缓存 {num: content_text}
        self._chapter_contents: dict = {}
        # 各章摘要缓存 {num: summary_text}
        self._chapter_summaries: dict = {}

    # ================================================================
    # 属性
    # ================================================================

    @property
    def direction(self) -> str:
        return self._direction

    @property
    def plot_mainline(self) -> str:
        return self._plot_mainline

    @property
    def character_system(self) -> str:
        return self._character_system

    @property
    def outline(self) -> dict:
        return self._outline

    @property
    def novel_setting(self) -> str:
        return self._novel_setting

    @property
    def current_chapter(self) -> int:
        return self._current_chapter

    @property
    def previous_summary(self) -> str:
        return self._previous_summary

    @property
    def previous_chapter_content(self) -> str:
        return self._previous_chapter_content

    def get_writing_guide(self, chapter_num: int) -> str:
        return self._writing_guides.get(chapter_num, "")

    def get_chapter_content(self, chapter_num: int) -> str:
        return self._chapter_contents.get(chapter_num, "")

    def get_chapter_summary(self, chapter_num: int) -> str:
        return self._chapter_summaries.get(chapter_num, "")

    def get_config(self) -> GenerationConfig:
        return self._config

    def request_stop(self):
        self._stop_requested = True

    # ================================================================
    # API 初始化
    # ================================================================

    def init_api(self):
        """初始化API客户端（在首次调用步骤方法前调用）"""
        self._api = APIClient(
            base_url=self._config.api_base_url,
            api_key=self._config.api_key,
            timeout=self._config.api_timeout,
            max_retries=self._config.max_retries,
        )

    # ================================================================
    # 状态读写 (供外部使用)
    # ================================================================

    def set_direction(self, value: str):
        self._direction = value

    def set_plot_mainline(self, value: str):
        self._plot_mainline = value

    def set_character_system(self, value: str):
        self._character_system = value
        self._build_novel_setting()

    def set_outline(self, value: dict):
        self._outline = value
        self._build_novel_setting()

    def set_outline_chapter(self, chapter_num: int, title: str, brief: str):
        self._outline[chapter_num] = {"title": title, "brief": brief}
        self._build_novel_setting()

    def set_current_chapter(self, value: int):
        self._current_chapter = value

    def set_writing_guide(self, chapter_num: int, guide: str):
        self._writing_guides[chapter_num] = guide

    def set_chapter_content(self, chapter_num: int, content: str):
        self._chapter_contents[chapter_num] = content
        if chapter_num == self._current_chapter:
            self._previous_chapter_content = content

    def set_summary(self, chapter_num: int, summary: str):
        self._chapter_summaries[chapter_num] = summary
        if chapter_num == self._current_chapter:
            self._previous_summary = summary

    def advance_chapter(self):
        """前进到下一章"""
        self._current_chapter += 1

    # ================================================================
    # 步骤1: 方向 → 情节主线
    # ================================================================

    async def step_expand_plot(self, direction: str) -> str:
        """扩展创作方向为情节主线"""
        self._direction = direction
        user_prompt = PLOT_EXPAND_PROMPT.format(
            plot_words=self._config.plot_mainline_words,
            direction=direction,
        )
        result = await self._call_editor(user_prompt)
        self._plot_mainline = result
        return result

    # ================================================================
    # 步骤2: 情节主线 → 角色体系
    # ================================================================

    async def step_design_characters(self) -> str:
        """根据情节主线设计角色体系"""
        if not self._plot_mainline:
            raise RuntimeError("请先生成情节主线")
        user_prompt = CHARACTER_DESIGN_PROMPT.format(
            plot_mainline=self._plot_mainline,
            char_count=self._config.character_count,
        )
        result = await self._call_editor(user_prompt)
        self._character_system = result
        self._build_novel_setting()
        return result

    # ================================================================
    # 步骤3: B+C → 逐章大纲
    # ================================================================

    async def step_generate_outline(self, progress_callback=None) -> dict:
        """生成全部章节大纲（逐章迭代）"""
        if not self._plot_mainline or not self._character_system:
            raise RuntimeError("请先生成情节主线和角色体系")

        self._outline = {}
        total = self._config.chapter_count

        for chapter_num in range(1, total + 1):
            if self._stop_requested:
                break

            if progress_callback:
                progress_callback("outline_progress", {
                    "current_chapter": chapter_num,
                    "total_chapters": total,
                    "message": f"正在生成第{chapter_num}章大纲... ({chapter_num}/{total})",
                })

            if chapter_num == 1:
                user_prompt = OUTLINE_FIRST_CHAPTER_PROMPT.format(
                    plot_mainline=self._plot_mainline,
                    character_system=self._character_system,
                )
            else:
                prev_outlines = self._format_previous_outlines(chapter_num - 1)
                user_prompt = OUTLINE_NEXT_CHAPTER_PROMPT.format(
                    chapter_num=chapter_num,
                    plot_mainline=self._plot_mainline,
                    character_system=self._character_system,
                    previous_outlines=prev_outlines,
                )

            result = await self._call_editor(user_prompt)
            title, brief = self._parse_outline_response(result, chapter_num)
            self._outline[chapter_num] = {"title": title, "brief": brief}

            if progress_callback:
                progress_callback("outline_chapter_done", {
                    "current_chapter": chapter_num,
                    "total_chapters": total,
                    "title": title,
                    "brief": brief,
                    "outline": dict(self._outline),
                })

        self._build_novel_setting()
        return self._outline

    # ================================================================
    # 步骤4: BJ → 写作指导 (单章)
    # ================================================================

    async def step_generate_writing_guide(self, chapter_num: int) -> str:
        """为指定章节生成写作指导"""
        if chapter_num not in self._outline:
            raise RuntimeError(f"第{chapter_num}章大纲不存在")

        chapter_info = self._outline[chapter_num]
        title = chapter_info["title"]
        brief = chapter_info["brief"]

        context_parts = []
        if chapter_num > 1 and self._previous_summary:
            context_parts.append(f"前情摘要：{self._previous_summary}")
        if chapter_num > 1 and self._previous_chapter_content:
            prev_end = self._previous_chapter_content[-300:]
            context_parts.append(f"上一章结尾内容：{prev_end}")
        context_info = "\n\n".join(context_parts) if context_parts else ""

        user_prompt = WRITING_GUIDE_PROMPT.format(
            novel_setting=self._novel_setting,
            chapter_num=chapter_num,
            chapter_title=title,
            chapter_brief=brief,
            context_info=context_info,
            guide_words=self._config.writing_guide_words,
        )

        result = await self._call_editor(user_prompt)
        self._writing_guides[chapter_num] = result
        return result

    # ================================================================
    # 步骤5: 写作指导 → 章节正文（含续写循环）
    # ================================================================

    async def step_generate_chapter(
        self, chapter_num: int, guide: str, progress_callback=None
    ) -> str:
        """生成指定章节的正文（含自动续写循环）"""
        self._current_chapter = chapter_num
        is_first_chapter = (chapter_num == 1)
        target_words = self._config.chapter_target_words
        min_words = self._config.chapter_min_words

        # 首次生成
        if progress_callback:
            progress_callback("writing_first", {
                "message": f"正在创作第{chapter_num:03d}章正文...",
            })

        current_content = await self._generate_chapter_first(
            chapter_num, guide, is_first_chapter, target_words
        )

        word_count = count_chinese_chars(current_content)

        if progress_callback:
            progress_callback("writing_first_done", {
                "message": f"第{chapter_num:03d}章初稿完成，字数：{word_count}",
            })

        # 续写循环
        continuation_round = 0

        while continuation_round < self._config.max_continuation_rounds:
            word_count = count_chinese_chars(current_content)

            if word_count >= self._config.chapter_max_words:
                current_content = current_content[:int(
                    len(current_content) * self._config.chapter_max_words / word_count
                )]
                break

            if word_count >= min_words:
                break

            if word_count < 400:
                if continuation_round < self._config.retry_on_short:
                    if progress_callback:
                        progress_callback("writing_retry", {
                            "message": f"字数不足({word_count}字)，重新生成...",
                        })
                    current_content = await self._generate_chapter_first(
                        chapter_num, guide, is_first_chapter, target_words
                    )
                    continuation_round += 1
                    continue
                else:
                    break

            continuation_round += 1
            truncated = truncate_by_ratio(
                current_content, self._config.continuation_truncate_ratio
            )
            words_needed = target_words - word_count

            if progress_callback:
                progress_callback("writing_continue", {
                    "message": f"字数不足({word_count}字)，续写中(第{continuation_round}轮)...",
                })

            continuation = await self._generate_chapter_continuation(
                chapter_num, guide, truncated, words_needed
            )
            current_content = smart_merge(current_content, continuation)

        self._chapter_contents[chapter_num] = current_content
        self._previous_chapter_content = current_content
        return current_content

    # ================================================================
    # 步骤6: 章节正文 → 累积摘要
    # ================================================================

    async def step_generate_summary(self, chapter_num: int, content: str) -> str:
        """为章节正文生成累积摘要"""
        summary_words = self._calc_summary_words(chapter_num)

        if chapter_num == 1:
            content_to_summarize = content
        else:
            content_to_summarize = (
                f"之前的累积摘要：\n{self._previous_summary}\n\n"
                f"本章新内容：\n{content}"
            )

        user_prompt = SUMMARY_PROMPT.format(
            novel_setting=self._novel_setting,
            content_to_summarize=content_to_summarize,
            summary_words=summary_words,
        )

        result = await self._call_editor(user_prompt, temperature=0.5)
        self._chapter_summaries[chapter_num] = result
        self._previous_summary = result
        return result

    # ================================================================
    # BJ构建（公开，供保存时使用）
    # ================================================================

    def build_novel_setting(self) -> str:
        """构建完整小说设定文本（公开方法）"""
        self._build_novel_setting()
        return self._novel_setting

    # ================================================================
    # 序列化 / 反序列化
    # ================================================================

    def to_state_dict(self) -> dict:
        """导出完整状态的字典"""
        return {
            "config": self._config.to_dict(),
            "direction": self._direction,
            "plot_mainline": self._plot_mainline,
            "character_system": self._character_system,
            "narrative_setting": self._novel_setting,
            "outline": self._outline,
            "current_chapter": self._current_chapter,
            "previous_summary": self._previous_summary,
            "previous_chapter_content": self._previous_chapter_content,
            "writing_guides": self._writing_guides,
            "chapter_contents": self._chapter_contents,
            "chapter_summaries": self._chapter_summaries,
        }

    @classmethod
    def from_state_dict(cls, data: dict) -> "NovelGenerator":
        """从状态字典恢复生成器实例（自动处理JSON整数键→字符串键问题）"""
        config = GenerationConfig.from_dict(data.get("config", {}))
        gen = cls(config)
        gen.init_api()
        gen._direction = data.get("direction", "")
        gen._plot_mainline = data.get("plot_mainline", "")
        gen._character_system = data.get("character_system", "")
        gen._novel_setting = data.get("narrative_setting", "")

        # JSON会将整数键变成字符串，统一转换回整数键
        gen._outline = {int(k): v for k, v in data.get("outline", {}).items()}
        gen._current_chapter = int(data.get("current_chapter", 1))
        gen._previous_summary = data.get("previous_summary", "")
        gen._previous_chapter_content = data.get("previous_chapter_content", "")
        gen._writing_guides = {int(k): v for k, v in data.get("writing_guides", {}).items()}
        gen._chapter_contents = {int(k): v for k, v in data.get("chapter_contents", {}).items()}
        gen._chapter_summaries = {int(k): v for k, v in data.get("chapter_summaries", {}).items()}
        return gen

    # ================================================================
    # 内部方法
    # ================================================================

    def _build_novel_setting(self):
        """合并B+C+D为小说整体设定BJ"""
        outline_text_parts = []
        for num in sorted(self._outline.keys()):
            info = self._outline[num]
            outline_text_parts.append(
                f"第{num:03d}章《{info['title']}》：{info['brief']}"
            )
        outline_text = "\n".join(outline_text_parts)

        self._novel_setting = (
            f"【情节主线】\n{self._plot_mainline}\n\n"
            f"【角色体系】\n{self._character_system}\n\n"
            f"【章节大纲】\n{outline_text}"
        )

    async def _call_editor(self, user_prompt: str, temperature: float = None) -> str:
        if self._api is None:
            raise RuntimeError("API未初始化，请先调用 init_api()")
        return await self._api.call_model(
            model_id=self._config.editor_model_id,
            system_prompt="",
            user_prompt=user_prompt,
            temperature=temperature or self._config.model_temperature,
        )

    async def _call_writer(self, user_prompt: str) -> str:
        if self._api is None:
            raise RuntimeError("API未初始化，请先调用 init_api()")
        return await self._api.call_model(
            model_id=self._config.writer_model_id,
            system_prompt="",
            user_prompt=user_prompt,
            temperature=self._config.model_temperature,
        )

    def _format_previous_outlines(self, up_to_chapter: int) -> str:
        lines = []
        for num in range(1, up_to_chapter + 1):
            if num in self._outline:
                info = self._outline[num]
                lines.append(f"第{num:03d}章：{info['title']} — {info['brief']}")
        return "\n".join(lines[-20:])

    def _parse_outline_response(self, response: str, chapter_num: int) -> tuple:
        title = f"第{chapter_num}章"
        brief = ""
        for line in response.split("\n"):
            line = line.strip()
            if line.startswith("章节名：") or line.startswith("章节名:"):
                title = line.replace("章节名：", "").replace("章节名:", "").strip()
            elif line.startswith("简介：") or line.startswith("简介:"):
                brief = line.replace("简介：", "").replace("简介:", "").strip()
        if not title or title == f"第{chapter_num}章":
            for line in response.split("\n"):
                line = line.strip()
                if line and len(line) < 30:
                    title = line
                    break
        if not brief:
            paragraphs = response.split("\n\n")
            if len(paragraphs) >= 2:
                brief = paragraphs[1].strip()[:150]
            else:
                brief = response.strip()[:150]
        return title, brief

    async def _generate_chapter_first(
        self, chapter_num: int, guide: str, is_first_chapter: bool, target_words: int
    ) -> str:
        if is_first_chapter:
            continuation_instruction = "这是小说第一章，请直接开始创作，为整个故事奠定基础。"
            context_for_continuation = ""
        else:
            continuation_instruction = (
                "请紧密承接上一章的结尾继续创作。"
                f"上一章结尾内容如下（你必须从这之后接着写）：\n"
                f"{self._previous_chapter_content[-500:]}"
            )
            context_for_continuation = (
                f"前情摘要：{self._previous_summary}\n"
                f"上一章结尾：{self._previous_chapter_content[-300:]}"
            )

        prompt = CHAPTER_WRITING_PROMPT.format(
            novel_setting=self._novel_setting,
            writing_guide=guide,
            target_words=target_words,
            context_for_continuation=context_for_continuation,
            continuation_instruction=continuation_instruction,
        )
        return await self._call_writer(prompt)

    async def _generate_chapter_continuation(
        self, chapter_num: int, guide: str, previous_end: str, words_needed: int
    ) -> str:
        prompt = CHAPTER_CONTINUATION_PROMPT.format(
            novel_setting=self._novel_setting,
            writing_guide=guide,
            previous_end=previous_end[-800:],
            target_words=words_needed + 100,
        )
        return await self._call_writer(prompt)

    def _calc_summary_words(self, chapter_num: int) -> int:
        total = self._config.chapter_count
        min_w = self._config.summary_min_words
        max_w = self._config.summary_max_words
        if total <= 1:
            return min_w
        ratio = (chapter_num - 1) / (total - 1)
        return int(min_w + (max_w - min_w) * ratio)
