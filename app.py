"""
Gradio UI — 分步工作流模式
严格步骤控制：每步必须保存后才能进入下一步
"""

import asyncio
import json
import logging
import os
import tkinter.filedialog
from typing import Optional

import gradio as gr

from config_manager import GenerationConfig
from api_client import APIClient
from novel_generator import NovelGenerator
from file_manager import FileManager
from prompt_templates import get_all_prompts_dict
from text_processor import count_chinese_chars

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ============================================================
# 全局状态
# ============================================================
_generator: Optional[NovelGenerator] = None
_file_manager = FileManager()
_current_step: int = 0  # 0=未开始, 1~6对应各步骤

# 各步骤完成状态 (True=已生成)
_step_done: dict = {1: False, 2: False, 3: False, 4: False, 5: False, 6: False}
# 各步骤保存状态 (True=已保存)  — 步骤3(大纲)和步骤6(摘要)自动保存视为已保存
_step_saved: dict = {1: False, 2: False, 3: False, 4: False, 5: False, 6: False}

STEP_LABELS = {
    0: "等待开始",
    1: "情节主线",
    2: "角色体系",
    3: "章节大纲",
    4: "写作指导",
    5: "章节正文",
    6: "累积摘要",
}

STEP_BTN_LABELS = {
    1: "生成情节主线",
    2: "生成角色体系",
    3: "生成大纲",
    4: "生成写作指导",
    5: "生成章节正文",
    6: "生成摘要",
}

SAVE_LABELS = {
    1: "保存情节主线",
    2: "保存角色体系",
    3: "保存大纲",
    4: "保存写作指导",
    5: "保存章节正文",
    6: "保存摘要",
}


def _ensure_step_keys(d: dict) -> dict:
    """确保步骤字典包含全部6个键，缺失的填False"""
    for i in range(1, 7):
        if i not in d:
            d[i] = False
    return d


def _reset_step_state():
    """重置步骤状态"""
    global _step_done, _step_saved
    _step_done = {1: False, 2: False, 3: False, 4: False, 5: False, 6: False}
    _step_saved = {1: False, 2: False, 3: False, 4: False, 5: False, 6: False}


def _format_outline_text(outline_dict: dict) -> str:
    if not outline_dict:
        return ""
    lines = []
    for num in sorted(outline_dict.keys()):
        info = outline_dict[num]
        lines.append(f"第{num:03d}章《{info['title']}》：{info['brief']}")
    return "\n".join(lines)


def _ensure_project(message_if_missing: str = "请先设置工程目录！"):
    if not _file_manager.has_project():
        raise gr.Error(message_if_missing)


def _ensure_generator():
    if _generator is None:
        raise gr.Error("请先初始化生成器 (先执行「生成情节主线」)")


def _init_generator_from_ui(
    api_url, api_key, writer_model, editor_model, temperature,
    chapter_count, min_words, target_words,
    summary_min, summary_max, character_count,
) -> GenerationConfig:
    return GenerationConfig(
        api_base_url=api_url.strip(),
        api_key=api_key.strip(),
        writer_model_id=writer_model.strip(),
        editor_model_id=editor_model.strip(),
        model_temperature=temperature,
        chapter_count=int(chapter_count),
        chapter_min_words=int(min_words),
        chapter_target_words=int(target_words),
        summary_min_words=int(summary_min),
        summary_max_words=int(summary_max),
        character_count=int(character_count),
    )


# ============================================================
# 按钮可用性计算
# ============================================================

def _btn_states():
    """根据当前步骤和保存状态，返回6个步骤按钮的 interactive 状态"""
    global _step_done, _step_saved
    _step_done = _ensure_step_keys(_step_done)
    _step_saved = _ensure_step_keys(_step_saved)
    states = {}
    # 步骤1: 情节主线 — 只要工程目录已设置就可用
    states["step1"] = gr.update(interactive=_file_manager.has_project())
    # 步骤2: 角色体系 — 步骤1已完成且已保存
    states["step2"] = gr.update(interactive=_step_done[1] and _step_saved[1])
    # 步骤3: 大纲 — 步骤2已完成且已保存
    states["step3"] = gr.update(interactive=_step_done[2] and _step_saved[2])
    # 步骤4: 写作指导 — 步骤3已完成且已保存
    states["step4"] = gr.update(interactive=_step_done[3] and _step_saved[3])
    # 步骤5: 章节正文 — 步骤4已完成且已保存
    states["step5"] = gr.update(interactive=_step_done[4] and _step_saved[4])
    # 步骤6: 摘要 — 步骤5已完成且已保存
    states["step6"] = gr.update(interactive=_step_done[5] and _step_saved[5])
    # 下一步按钮 — 当前步骤已完成即可使用
    can_next = _current_step >= 1 and _step_done.get(_current_step, False)
    states["next"] = gr.update(interactive=can_next)
    return states


# ============================================================
# 工程管理
# ============================================================

def set_project_dir_click() -> tuple:
    """弹出目录选择对话框并设置为工程目录"""
    global _generator, _current_step
    _reset_step_state()
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    path = tkinter.filedialog.askdirectory(title="选择工程根目录")
    root.destroy()
    if not path:
        return _build_output("未选择目录") + ("",)
    try:
        _file_manager.set_project_dir(path)
        _generator = None
        _current_step = 0
        return _build_output(f"工程目录已设置: {path}", outline_text="", outline_count=0,
                            plot_mainline="", character_system="", writing_guide="",
                            chapter_content="", summary="") + (path,)
    except Exception as e:
        return _build_output(f"设置失败: {e}") + ("",)


def about_click():
    """显示关于对话框"""
    gr.Info("AI长篇小说生成系统\n软件版本 v0.0.1\nby - 变玩boy", duration=10)


def save_project_click(chapter_save_path: str,
                       summary_min_val, summary_max_val) -> str:
    """保存工程状态（含UI参数）"""
    _ensure_project()
    if _generator is None:
        return "没有可保存的工程状态"
    try:
        state = _generator.to_state_dict()
        state["current_step"] = _current_step
        state["step_done"] = dict(_step_done)
        state["step_saved"] = dict(_step_saved)
        # 保存UI专属参数（不在生成器config中的）
        state["chapter_save_path"] = chapter_save_path.strip() if chapter_save_path else ""
        # 保存当前UI滑块值（可能已修改，覆盖config中的旧值）
        state["ui_summary_min"] = int(summary_min_val) if summary_min_val is not None else 100
        state["ui_summary_max"] = int(summary_max_val) if summary_max_val is not None else 300
        _file_manager.save_project_state(state)
        return f"工程已保存到 {_file_manager.project_dir}/project_state.json"
    except Exception as e:
        return f"保存失败: {e}"


def load_project_click() -> tuple:
    """打开文件对话框选择 project_state.json 并加载"""
    global _generator, _current_step, _step_done, _step_saved

    # 空状态回退值
    empty_api = ("", "", "", "", 0.6)
    empty_gen = (100, 2000, 2500, 100, 300, 8)
    empty_path = ""

    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    filepath = tkinter.filedialog.askopenfilename(
        title="选择工程文件 project_state.json",
        filetypes=[("JSON 文件", "*.json"), ("所有文件", "*.*")],
    )
    root.destroy()

    if not filepath:
        base = _build_output("未选择文件，加载已取消")
        return base + ("",) + empty_api + empty_gen + ("",) + (empty_path,)

    project_dir = os.path.dirname(filepath)
    if not project_dir:
        base = _build_output("无法确定工程目录")
        return base + (project_dir,) + empty_api + empty_gen + ("",) + (empty_path,)

    try:
        _file_manager.set_project_dir(project_dir)
        state = _file_manager.load_project_state()
        if state is None:
            api_cfg = _file_manager.load_api_config()
            api_vals = _extract_api_values(api_cfg)
            base = _build_output(f"目录中未找到 project_state.json: {project_dir}")
            return base + (project_dir,) + api_vals + empty_gen + ("",) + (empty_path,)

        # 恢复生成器状态
        _generator = NovelGenerator.from_state_dict(state)
        _generator.init_api()
        _current_step = int(state.get("current_step", 0))

        # JSON整数键→字符串键，需转换回整数，并确保6个键俱全
        raw_done = state.get("step_done") or {}
        _step_done = _ensure_step_keys({int(k): bool(v) for k, v in raw_done.items()})
        raw_saved = state.get("step_saved") or {}
        _step_saved = _ensure_step_keys({int(k): bool(v) for k, v in raw_saved.items()})

        # 自动加载 API 配置
        api_cfg = _file_manager.load_api_config()
        api_vals = _extract_api_values(api_cfg)

        # 提取生成参数，用保存的UI值覆盖摘要参数
        cfg = _generator.get_config()
        ui_summary_min = state.get("ui_summary_min")
        ui_summary_max = state.get("ui_summary_max")
        if ui_summary_min is not None:
            cfg.summary_min_words = int(ui_summary_min)
        if ui_summary_max is not None:
            cfg.summary_max_words = int(ui_summary_max)
        gen_params = _extract_gen_params(cfg)

        # 提取章节保存路径
        chapter_save_path_val = state.get("chapter_save_path", "")

        ch = _generator.current_chapter
        direction_val = _generator.direction
        info = _generator.outline.get(ch, {})
        chapter_title = info.get("title", "")

        # 显式传递所有加载内容，不依赖全局变量回退
        base = _build_output(
            f"工程已加载 ({os.path.basename(filepath)}) — 当前: 第{ch}章 {STEP_LABELS.get(_current_step, '')}",
            plot_mainline=_generator.plot_mainline,
            character_system=_generator.character_system,
            outline_text=_format_outline_text(_generator.outline),
            outline_count=len(_generator.outline),
            writing_guide=_generator.get_writing_guide(ch),
            chapter_title=chapter_title,
            chapter_content=_generator.get_chapter_content(ch),
            chapter_word_count=count_chinese_chars(_generator.get_chapter_content(ch)),
            summary=_generator.get_chapter_summary(ch),
            chapter=ch,
        )
        return base + (project_dir,) + api_vals + gen_params + (direction_val,) + (chapter_save_path_val,)

    except Exception as e:
        base = _build_output(f"加载失败: {e}")
        return base + (project_dir,) + empty_api + empty_gen + ("",) + (empty_path,)


def _extract_api_values(api_cfg: dict) -> tuple:
    """从API配置字典提取UI字段值（始终返回5个值）"""
    if not api_cfg:
        return ("", "", "", "", 0.6)
    return (
        api_cfg.get("api_base_url", ""),
        api_cfg.get("api_key", ""),
        api_cfg.get("writer_model_id", ""),
        api_cfg.get("editor_model_id", ""),
        api_cfg.get("model_temperature", 0.6),
    )


def _extract_gen_params(config) -> tuple:
    """从GenerationConfig提取生成参数值（始终返回6个值，钳制到滑块合法范围）"""
    try:
        return (
            max(1, min(500, int(config.chapter_count))),
            max(500, min(10000, int(config.chapter_min_words))),
            max(1000, min(15000, int(config.chapter_target_words))),
            max(50, min(5000, int(config.summary_min_words))),
            max(100, min(20000, int(config.summary_max_words))),
            max(3, min(30, int(config.character_count))),
        )
    except Exception:
        return (100, 2000, 2500, 100, 300, 8)


# ============================================================
# JSON 保存
# ============================================================

def save_api_config_click(
    api_url, api_key, writer_model, editor_model, temperature,
    chapter_count, min_words, target_words,
    summary_min, summary_max, character_count,
):
    _ensure_project()
    config = _init_generator_from_ui(
        api_url, api_key, writer_model, editor_model, temperature,
        chapter_count, min_words, target_words,
        summary_min, summary_max, character_count,
    )
    try:
        _file_manager.save_api_config(config.to_dict())
        return "API配置已保存到 api_config.json"
    except Exception as e:
        return f"保存失败: {e}"


def save_prompts_click() -> str:
    _ensure_project()
    try:
        _file_manager.save_system_prompts(get_all_prompts_dict())
        return "系统提示词已保存到 system_prompts.json"
    except Exception as e:
        return f"保存失败: {e}"


# ============================================================
# API 连通性检测
# ============================================================

async def check_api_health(api_url: str, api_key: str, model_id: str) -> str:
    try:
        client = APIClient(base_url=api_url.strip(), api_key=api_key.strip(),
                           timeout=30, max_retries=1)
        ok = await client.health_check(model_id.strip())
        return f"连接成功 ({model_id})" if ok else f"连接失败 ({model_id})"
    except Exception as exc:
        return f"连接异常: {exc}"


# ============================================================
# 步骤1: 生成情节主线 (始终可用)
# ============================================================

async def step_generate_plot(
    project_dir, direction,
    api_url, api_key, writer_model, editor_model, temperature,
    chapter_count, min_words, target_words,
    summary_min, summary_max, character_count,
) -> tuple:
    global _generator, _current_step, _step_done, _step_saved
    try:
        _ensure_project()
        direction = str(direction or "").strip()
        if not direction:
            return _build_output("请先输入小说创作方向！")

        config = _init_generator_from_ui(
            api_url, api_key, writer_model, editor_model, temperature,
            chapter_count, min_words, target_words,
            summary_min, summary_max, character_count,
        )
        _generator = NovelGenerator(config)
        _generator.init_api()
        result = await _generator.step_expand_plot(direction)
        _file_manager.save_plot_mainline(result)
        _step_done[1] = True
        _step_saved[1] = True
        _current_step = 1

        return _build_output(
            f"情节主线生成完成 ({count_chinese_chars(result)}字) — 请检查内容，修改后点击「保存情节主线」",
            plot_mainline=result,
        )
    except Exception as e:
        logger.error("step_generate_plot 异常: %s", e, exc_info=True)
        return _build_output(f"生成情节主线失败: {e}")


# ============================================================
# 步骤2: 角色体系 (需步骤1完成并保存后可用)
# ============================================================

async def step_generate_characters() -> tuple:
    global _current_step, _step_done, _step_saved
    try:
        _ensure_generator()
        if not _step_done[1] or not _step_saved[1]:
            return _build_output("请先完成情节主线并保存后再点击！")
        result = await _generator.step_design_characters()
        _file_manager.save_character_system(result)
        _step_done[2] = True
        _step_saved[2] = False
        _current_step = 2
        return _build_output(
            f"角色体系生成完成 ({count_chinese_chars(result)}字) — 请检查内容，修改后点击「保存角色体系」解锁下一步",
            character_system=result,
        )
    except Exception as e:
        logger.error("step_generate_characters 异常: %s", e, exc_info=True)
        return _build_output(f"生成角色体系失败: {e}")


# ============================================================
# 步骤3: 大纲 (需步骤2完成并保存后可用)
# ============================================================

async def step_generate_outline_async() -> tuple:
    global _current_step, _step_done, _step_saved
    try:
        _ensure_generator()
        if not _step_done[2] or not _step_saved[2]:
            return _build_output("请先完成角色体系并保存后再点击！")
        outline = await _generator.step_generate_outline()
        _file_manager.save_outline_all(outline)
        _generator.build_novel_setting()
        _file_manager.save_full_setting(_generator.novel_setting)
        _step_done[3] = True
        _step_saved[3] = False
        _current_step = 3
        outline_text = _format_outline_text(outline)
        return _build_output(
            f"大纲生成完成 (共{len(outline)}章) — 请检查内容，修改后点击「保存大纲」解锁下一步",
            outline_text=outline_text,
            outline_count=len(outline),
        )
    except Exception as e:
        logger.error("step_generate_outline 异常: %s", e, exc_info=True)
        return _build_output(f"生成大纲失败: {e}")


# ============================================================
# 步骤4: 写作指导 (需步骤3完成后可用)
# ============================================================

async def step_generate_guide(chapter_num: int) -> tuple:
    global _current_step, _step_done, _step_saved
    try:
        _ensure_generator()
        if not _step_done[3] or not _step_saved[3]:
            return _build_output("请先生成并保存大纲！")
        chapter_num = int(chapter_num or _generator.current_chapter)
        if chapter_num < 1 or chapter_num > _generator.get_config().chapter_count:
            chapter_num = _generator.current_chapter
        _generator.set_current_chapter(chapter_num)
        if chapter_num not in _generator.outline:
            return _build_output(f"第{chapter_num}章大纲不存在！")
        guide = await _generator.step_generate_writing_guide(chapter_num)
        info = _generator.outline.get(chapter_num, {})
        title = info.get("title", f"第{chapter_num}章")
        _step_done[4] = True
        _step_saved[4] = False
        _current_step = 4
        return _build_output(
            f"第{chapter_num:03d}章写作指导已生成 — 请检查内容，修改后点击「保存写作指导」",
            writing_guide=guide,
            chapter_title=title,
            chapter=chapter_num,
        )
    except Exception as e:
        logger.error("step_generate_guide 异常: %s", e, exc_info=True)
        return _build_output(f"生成写作指导失败: {e}")


# ============================================================
# 步骤5: 章节正文 (需步骤4完成并保存后可用)
# ============================================================

async def step_generate_chapter_content(chapter_num: int) -> tuple:
    global _current_step, _step_done, _step_saved
    try:
        _ensure_generator()
        if not _step_done[4] or not _step_saved[4]:
            return _build_output("请先完成写作指导并保存后再点击！")
        chapter_num = int(chapter_num or _generator.current_chapter)
        if chapter_num < 1 or chapter_num > _generator.get_config().chapter_count:
            chapter_num = _generator.current_chapter
        _generator.set_current_chapter(chapter_num)
        guide = _generator.get_writing_guide(chapter_num)
        if not guide:
            return _build_output(f"第{chapter_num:03d}章写作指导不存在，请先生成")
        content = await _generator.step_generate_chapter(chapter_num, guide)
        _generator.set_chapter_content(chapter_num, content)
        info = _generator.outline.get(chapter_num, {})
        title = info.get("title", f"第{chapter_num}章")
        _step_done[5] = True
        _step_saved[5] = False
        _current_step = 5
        wc = count_chinese_chars(content)
        return _build_output(
            f"第{chapter_num:03d}章正文完成 ({wc}字) — 请检查内容，修改后点击「保存章节正文」",
            chapter_content=content,
            chapter_title=title,
            chapter_word_count=wc,
            chapter=chapter_num,
        )
    except Exception as e:
        logger.error("step_generate_chapter 异常: %s", e, exc_info=True)
        return _build_output(f"生成章节正文失败: {e}")


# ============================================================
# 步骤6: 摘要 (需步骤5完成并保存后可用)
# ============================================================

async def step_generate_summary_content(chapter_num: int) -> tuple:
    global _current_step, _step_done, _step_saved
    try:
        _ensure_generator()
        if not _step_done[5] or not _step_saved[5]:
            return _build_output("请先完成章节正文并保存后再点击！")
        chapter_num = int(chapter_num or _generator.current_chapter)
        if chapter_num < 1 or chapter_num > _generator.get_config().chapter_count:
            chapter_num = _generator.current_chapter
        content = _generator.get_chapter_content(chapter_num)
        if not content:
            return _build_output(f"第{chapter_num:03d}章正文不存在，请先生成")
        summary = await _generator.step_generate_summary(chapter_num, content)
        _file_manager.save_summary(chapter_num, summary)
        _step_done[6] = True
        _step_saved[6] = True
        _current_step = 6
        return _build_output(
            f"第{chapter_num:03d}章摘要已生成 — 本章完成，点击「下一步」进入下一章",
            summary=summary,
        )
    except Exception as e:
        logger.error("step_generate_summary 异常: %s", e, exc_info=True)
        return _build_output(f"生成摘要失败: {e}")


# ============================================================
# 各模块保存 (设置 _step_saved)
# ============================================================

def save_plot_btn(plot_text: str) -> tuple:
    _ensure_project()
    global _step_saved
    if not plot_text.strip():
        return _build_output("情节主线为空，无可保存")
    _file_manager.save_plot_mainline(plot_text.strip())
    if _generator:
        _generator.set_plot_mainline(plot_text.strip())
    _step_saved[1] = True
    return _build_output("情节主线已保存 — 请点击「生成角色体系」")


def save_characters_btn(char_text: str) -> tuple:
    _ensure_project()
    global _step_saved
    if not char_text.strip():
        return _build_output("角色体系为空，无可保存")
    _file_manager.save_character_system(char_text.strip())
    if _generator:
        _generator.set_character_system(char_text.strip())
    _step_saved[2] = True
    return _build_output("角色体系已保存 — 请点击「生成大纲」")


def save_outline_btn(outline_text: str) -> tuple:
    _ensure_project()
    global _step_saved
    if not outline_text.strip():
        return _build_output("大纲为空，无可保存")
    _file_manager.save_any_text("大纲汇总.txt", outline_text.strip())
    _step_saved[3] = True
    return _build_output("大纲已保存 — 请点击「生成写作指导」")


def save_guide_btn(guide_text: str) -> tuple:
    _ensure_project()
    global _step_saved
    if not guide_text.strip():
        return _build_output("写作指导为空，无可保存")
    ch = _generator.current_chapter if _generator else 1
    info = _generator.outline.get(ch, {}) if _generator else {}
    title = info.get("title", f"第{ch}章")
    safe_title = title.replace("/", "_").replace("\\", "_")[:20]
    # 同时保存汇总和单章文件
    _file_manager._write_file("写作指导汇总.txt", guide_text.strip(), mode="a")
    _file_manager.save_any_text(
        f"guides/第{ch:03d}章_{safe_title}_写作指导.txt",
        f"第{ch:03d}章：{title}\n\n{guide_text.strip()}",
    )
    if _generator:
        _generator.set_writing_guide(ch, guide_text.strip())
    _step_saved[4] = True
    return _build_output(f"写作指导已保存 — 请点击「生成章节正文」", chapter=ch)


def save_chapter_btn(chapter_num: int, chapter_content: str, save_path: str) -> tuple:
    _ensure_project()
    global _step_saved
    if not chapter_content.strip():
        return _build_output("章节正文为空，无可保存")

    target_dir = save_path.strip() if save_path.strip() else _file_manager.project_dir
    info = {}
    if _generator and chapter_num in _generator.outline:
        info = _generator.outline[chapter_num]
    title = info.get("title", f"第{chapter_num}章")
    safe_title = title.replace("/", "_").replace("\\", "_")[:40]
    filename = f"第{chapter_num:03d}章_{safe_title}.txt"
    filepath = os.path.join(target_dir, filename)

    try:
        os.makedirs(target_dir, exist_ok=True)
        header = f"第{chapter_num:03d}章：{title}\n\n"
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(header)
            f.write(chapter_content.strip())
            if not chapter_content.endswith("\n"):
                f.write("\n")
        if _generator:
            _generator.set_chapter_content(chapter_num, chapter_content.strip())
        _step_saved[5] = True
        return _build_output(
            f"章节已保存到: {filepath}",
            chapter=chapter_num,
            chapter_title=title,
            chapter_content=chapter_content.strip(),
            chapter_word_count=count_chinese_chars(chapter_content.strip()),
        )
    except Exception as e:
        return _build_output(f"保存失败: {e}")


def save_summary_btn(summary_text: str) -> tuple:
    """保存累积摘要"""
    _ensure_project()
    global _step_saved
    if not summary_text.strip():
        return _build_output("摘要为空，无可保存")
    ch = _generator.current_chapter if _generator else 1
    info = _generator.outline.get(ch, {}) if _generator else {}
    title = info.get("title", f"第{ch}章")
    safe_title = title.replace("/", "_").replace("\\", "_")[:30]
    # 保存汇总文件（追加模式）
    header = f"--- 第{ch:03d}章摘要 ---"
    _file_manager._write_file("摘要汇总.txt", f"{header}\n{summary_text.strip()}\n\n", mode="a")
    # 保存单章摘要
    _file_manager.save_any_text(
        f"summaries/第{ch:03d}章_{safe_title}_摘要.txt",
        f"第{ch:03d}章：{title}\n\n{summary_text.strip()}",
    )
    if _generator:
        _generator.set_summary(ch, summary_text.strip())
    _step_saved[6] = True
    return _build_output(f"第{ch:03d}章摘要已保存", chapter=ch)


# ============================================================
# 下一步 — 核心流程控制
# ============================================================

def next_step_click() -> tuple:
    global _current_step, _step_done, _step_saved
    _ensure_generator()

    ch = _generator.current_chapter
    total = _generator.get_config().chapter_count

    # 根据当前步骤决定下一步行为
    if _current_step == 0:
        return _build_output("请点击「生成情节主线」开始")

    # 检查当前步骤是否已保存
    if not _step_saved.get(_current_step, False):
        save_name = SAVE_LABELS.get(_current_step, "当前模块")
        return _build_output(f"请先点击「{save_name}」保存当前内容后，再点击下一步")

    # 步骤1保存后 → 去步骤2
    if _current_step == 1:
        return _build_output("请点击「生成角色体系」")

    # 步骤2保存后 → 去步骤3
    if _current_step == 2:
        return _build_output("请点击「生成大纲」")

    # 步骤3保存后 → 去步骤4
    if _current_step == 3:
        return _build_output("请点击「生成写作指导」")

    # 步骤4保存后 → 去步骤5
    if _current_step == 4:
        return _build_output("请点击「生成章节正文」")

    # 步骤5保存后 → 去步骤6
    if _current_step == 5:
        return _build_output("请点击「生成摘要」")

    # 步骤6完成后 → 进入下一章步骤4
    if _current_step == 6:
        ch += 1
        if ch > total:
            return _build_output("全部章节已完成！", chapter=total)

        _generator.set_current_chapter(ch)
        _step_done = {1: True, 2: True, 3: True,
                       4: False, 5: False, 6: False}
        _step_saved = {1: True, 2: True, 3: True,
                        4: False, 5: False, 6: False}
        _current_step = 3  # 大纲已完成，等待写作指导

        info = _generator.outline.get(ch, {})
        old_guide = _generator.get_writing_guide(ch)
        old_content = _generator.get_chapter_content(ch)

        return _build_output(
            f"已进入第{ch:03d}章，请点击「生成写作指导」",
            chapter=ch,
            chapter_title=info.get("title", ""),
            writing_guide=old_guide if old_guide else "",
            chapter_content=old_content if old_content else "",
            chapter_word_count=0,
            summary="",
        )

    return _build_output(f"当前步骤: {STEP_LABELS.get(_current_step, '')}")


# ============================================================
# 章节跳转预览
# ============================================================

def goto_chapter_click(chapter_num: int) -> tuple:
    _ensure_generator()
    if chapter_num < 1:
        chapter_num = 1
    guide = _generator.get_writing_guide(chapter_num)
    content = _generator.get_chapter_content(chapter_num)
    summary = _generator.get_chapter_summary(chapter_num)
    info = _generator.outline.get(chapter_num, {})
    title = info.get("title", "")
    wc = count_chinese_chars(content) if content else 0
    return (
        guide if guide else "",
        content if content else "",
        summary if summary else "",
        title,
        wc,
        f"已跳转到第{chapter_num:03d}章",
    )


# ============================================================
# 输出构建
# ============================================================

def _build_output(
    status: str = "",
    plot_mainline: str = "",
    character_system: str = "",
    outline_text: str = "",
    outline_count: int = 0,
    writing_guide: str = "",
    chapter_title: str = "",
    chapter_word_count: int = 0,
    chapter_content: str = "",
    summary: str = "",
    chapter: int = 0,
) -> tuple:
    """构建完整输出元组，包括按钮状态"""
    g = _generator
    current_chapter = chapter if chapter > 0 else (g.current_chapter if g else 1)
    total = g.get_config().chapter_count if g else 100

    # 从生成器获取当前状态（确保类型安全）
    _plot = plot_mainline or (g.plot_mainline if g else "")
    _chars = character_system or (g.character_system if g else "")
    _outline = outline_text or (_format_outline_text(g.outline) if g else "")
    _out_cnt = outline_count if outline_count else (len(g.outline) if g else 0)
    _guide = writing_guide or (g.get_writing_guide(current_chapter) if g else "")
    _ctitle = chapter_title or ""
    _cwc = int(chapter_word_count) if chapter_word_count else 0
    _ccontent = chapter_content or (g.get_chapter_content(current_chapter) if g else "")
    _csummary = summary or (g.get_chapter_summary(current_chapter) if g else "")

    ds = {
        "plot_mainline": str(_plot) if _plot else "",
        "character_system": str(_chars) if _chars else "",
        "outline_text": str(_outline) if _outline else "",
        "outline_count": str(f"{_out_cnt}/{total}"),
        "writing_guide": str(_guide) if _guide else "",
        "chapter_title": str(_ctitle) if _ctitle else "—",
        "chapter_word_count": str(_cwc),
        "chapter_content": str(_ccontent) if _ccontent else "",
        "summary": str(_csummary) if _csummary else "",
    }

    # 进度
    if g is not None and total > 0:
        outline_prog = 0.05 + 0.15 * (len(g.outline) / total)
        ch_prog = 0.20 + 0.80 * (current_chapter / total)
        prog = max(outline_prog, ch_prog * 0.5)
    else:
        prog = 0.0

    step_label_text = f"📌 第{_current_step}步: {STEP_LABELS.get(_current_step, '等待')}"

    btn = _btn_states()

    return (
        status,                          # status_text
        prog,                            # progress_bar
        step_label_text,                 # step_label
        ds["plot_mainline"],             # plot_display
        ds["character_system"],          # character_display
        ds["outline_text"],              # outline_display
        ds["outline_count"],             # outline_count_label
        ds["writing_guide"],             # guide_display
        ds["chapter_title"],             # chapter_title_label
        ds["chapter_word_count"],        # chapter_word_count_label
        ds["chapter_content"],           # chapter_display
        ds["summary"],                   # summary_display
        "",                              # save_status
        btn["step1"],                    # step1_btn
        btn["step2"],                    # step2_btn
        btn["step3"],                    # step3_btn
        btn["step4"],                    # step4_btn
        btn["step5"],                    # step5_btn
        btn["step6"],                    # step6_btn
        btn["next"],                     # next_step_btn
        current_chapter,                 # chapter_num_input
    )


# ============================================================
# UI 构建
# ============================================================

def create_ui():
    google_fonts_html = """
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,400;0,500;0,600;0,700;1,400&family=Libre+Baskerville:ital,wght@0,400;0,700;1,400&family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
    """

    css = """
    .gradio-container {
        max-width: 100% !important;
        font-family: 'Inter', 'Libre Baskerville', 'PingFang SC', 'Microsoft YaHei', sans-serif;
        background: linear-gradient(180deg, #FFFBFD 0%, #FDF2F8 50%, #FFF5F5 100%);
        min-height: 100vh;
    }
    .main-title {
        text-align: center;
        font-family: 'Cormorant Garamond', 'STSong', serif;
        font-size: 2.2em !important;
        font-weight: 700 !important;
        letter-spacing: 0.06em;
        margin: 0.1em 0 0.3em 0 !important;
        padding: 0.15em 0;
        background: linear-gradient(135deg, #9D174D 0%, #DB2777 40%, #CA8A04 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        background-clip: text;
    }
    .main-title::after {
        content: '';
        display: block;
        width: 100px; height: 3px;
        margin: 0.1em auto 0;
        background: linear-gradient(90deg, transparent, #DB2777, #CA8A04, transparent);
        border-radius: 2px;
    }
    .preview-panel textarea {
        font-family: 'Libre Baskerville', 'PingFang SC', 'Microsoft YaHei', serif !important;
        font-size: 0.95em !important;
        line-height: 1.8 !important;
        color: #831843 !important;
        background: linear-gradient(180deg, #FFFBFD 0%, #FFF5F5 100%) !important;
        border: 1px solid #F9A8D4 !important;
        border-radius: 10px !important;
        padding: 1em !important;
        overflow-y: auto !important;
        box-shadow: 0 2px 12px rgba(219,39,119,0.06), inset 0 1px 0 rgba(255,255,255,0.9) !important;
    }
    .preview-panel textarea:focus {
        border-color: #DB2777 !important;
        box-shadow: 0 4px 20px rgba(219,39,119,0.12) !important;
    }
    .step-label p {
        font-family: 'Cormorant Garamond', serif !important;
        font-size: 1.1em !important;
        font-weight: 600 !important;
        color: #9D174D !important;
        text-align: center !important;
    }
    .gr-button-primary {
        background: linear-gradient(135deg, #DB2777, #BE185D) !important;
        border: none !important;
        border-radius: 10px !important;
        box-shadow: 0 4px 16px rgba(219,39,119,0.3) !important;
        transition: all 0.25s ease !important;
        cursor: pointer !important;
    }
    .gr-button-primary:hover {
        background: linear-gradient(135deg, #EC4899, #DB2777) !important;
        transform: translateY(-1px);
    }
    .gr-button-secondary {
        border-radius: 10px !important;
        cursor: pointer !important;
    }
    .gr-accordion {
        border: 1px solid #F9A8D4 !important;
        border-radius: 12px !important;
        background: rgba(255,255,255,0.75) !important;
        backdrop-filter: blur(8px);
    }
    .tabs {
        border: 1px solid #F9A8D4 !important;
        border-radius: 14px !important;
        box-shadow: 0 3px 16px rgba(219,39,119,0.07) !important;
    }
    .tab-nav {
        background: linear-gradient(180deg, #FFFBFD, #FDF2F8) !important;
        border-bottom: 2px solid #FBCFE8 !important;
    }
    .tab-nav button.selected {
        color: #DB2777 !important;
        border-bottom: 2px solid #DB2777 !important;
    }
    .progress-slider input[type="range"] {
        accent-color: #DB2777;
        height: 12px !important;
        cursor: default;
    }
    textarea, input[type="text"], input[type="password"] {
        border-radius: 10px !important;
        border: 1px solid #F9A8D4 !important;
        background: rgba(255,255,255,0.8) !important;
    }
    textarea:focus, input[type="text"]:focus {
        border-color: #DB2777 !important;
        box-shadow: 0 0 0 3px rgba(219,39,119,0.1) !important;
        outline: none !important;
    }
    footer { display: none !important; }
    @media (prefers-reduced-motion: reduce) {
        * { transition-duration: 0.01ms !important; animation-duration: 0.01ms !important; }
    }
    """

    custom_theme = gr.themes.Soft(
        primary_hue=gr.themes.colors.pink,
        secondary_hue=gr.themes.colors.rose,
        neutral_hue=gr.themes.colors.stone,
        font=gr.themes.GoogleFont("Inter"),
    )

    with gr.Blocks(title="AI长篇小说生成系统", analytics_enabled=False) as app:

        gr.HTML('<div class="main-title">AI 长篇小说生成系统</div>')

        with gr.Row():
            # ==================== 左栏 ====================
            with gr.Column(scale=1, min_width=300):
                with gr.Accordion("工程管理", open=True):
                    project_dir = gr.Textbox(
                        label="工程目录",
                        placeholder=r"例如: D:\桌面\NovelGen\我的小说",
                    )
                    set_project_btn = gr.Button("设置目录", size="sm")
                    with gr.Row():
                        save_project_btn = gr.Button("保存工程", size="sm")
                        load_project_btn = gr.Button("加载工程", size="sm")
                    about_btn = gr.Button("关于", size="sm")

                with gr.Accordion("API 配置", open=True):
                    api_url = gr.Textbox(label="API 地址",
                                         value="http://192.168.0.74:6006/v1/")
                    api_key = gr.Textbox(label="API Key", value="123ABC", type="password")
                    with gr.Row():
                        writer_model = gr.Textbox(label="作家模型ID", value="zuojia:latest")
                        editor_model = gr.Textbox(label="编辑模型ID", value="bianji:latest")
                    temperature = gr.Slider(label="模型温度", minimum=0.0, maximum=2.0,
                                            value=0.6, step=0.1)
                    with gr.Row():
                        check_writer_btn = gr.Button("检测作家", size="sm")
                        check_editor_btn = gr.Button("检测编辑", size="sm")
                    api_status = gr.Textbox(label="连接状态", value="未检测", interactive=False)
                    with gr.Row():
                        save_config_btn = gr.Button("保存API配置", size="sm")
                        save_prompts_btn = gr.Button("保存提示词", size="sm")

                with gr.Accordion("生成参数", open=True):
                    chapter_count = gr.Slider(label="总章节数", minimum=1, maximum=500,
                                              value=100, step=1)
                    with gr.Row():
                        min_words = gr.Slider(label="每章最低字数", minimum=500,
                                              maximum=10000, value=2000, step=100)
                        target_words = gr.Slider(label="每章目标字数", minimum=1000,
                                                 maximum=15000, value=2500, step=100)
                    with gr.Row():
                        summary_min = gr.Slider(label="摘要字数下限", minimum=50,
                                                maximum=5000, value=100, step=10)
                        summary_max = gr.Slider(label="摘要字数上限", minimum=100,
                                                maximum=20000, value=300, step=10)
                    character_count = gr.Slider(label="主要角色数量", minimum=3,
                                                maximum=30, value=8, step=1)

            # ==================== 中栏 ====================
            with gr.Column(scale=2, min_width=400):
                direction_input = gr.Textbox(
                    label="小说创作方向",
                    placeholder="请简要描述你想创作的小说方向...",
                    lines=4, max_lines=8,
                )

                step_label = gr.Markdown("📌 等待开始", elem_classes=["step-label"])

                # 步骤按钮 — 6个一排用两行
                with gr.Row():
                    step1_btn = gr.Button("生成情节主线", variant="primary", size="sm",
                                          interactive=True)
                    step2_btn = gr.Button("生成角色体系", variant="primary", size="sm",
                                          interactive=False)
                    step3_btn = gr.Button("生成大纲", variant="primary", size="sm",
                                          interactive=False)
                with gr.Row():
                    step4_btn = gr.Button("生成写作指导", variant="primary", size="sm",
                                          interactive=False)
                    step5_btn = gr.Button("生成章节正文", variant="primary", size="sm",
                                          interactive=False)
                    step6_btn = gr.Button("生成摘要", variant="primary", size="sm",
                                          interactive=False)

                with gr.Row():
                    chapter_num_input = gr.Number(
                        label="当前章节号", value=1, minimum=1, maximum=500, step=1, scale=2,
                    )
                    goto_chapter_btn = gr.Button("跳转预览", size="sm", scale=1)
                    next_step_btn = gr.Button("下一步", variant="secondary", size="sm", scale=1,
                                              interactive=False)

                progress_bar = gr.Slider(minimum=0.0, maximum=1.0, value=0.0,
                                         interactive=False, label="整体进度",
                                         elem_classes=["progress-slider"])
                status_text = gr.Textbox(label="状态信息",
                                         value="请先设置工程目录并输入创作方向",
                                         interactive=False, lines=3, elem_id="status_box")

                with gr.Row():
                    outline_count_label = gr.Textbox(label="大纲进度", value="0/0",
                                                     interactive=False)
                    chapter_title_label = gr.Textbox(label="当前章节", value="—",
                                                    interactive=False)
                    chapter_word_count_label = gr.Textbox(label="章节字数", value="0",
                                                          interactive=False)

                chapter_save_path = gr.Textbox(
                    label="章节保存路径（留空则使用工程目录/chapters/）",
                    placeholder="留空自动保存到工程目录",
                )
                save_status = gr.Textbox(label="操作反馈", value="", interactive=False, lines=2)

            # ==================== 右栏 ====================
            with gr.Column(scale=2, min_width=400):
                with gr.Tabs():
                    with gr.TabItem("情节主线"):
                        plot_display = gr.Textbox(
                            label="情节主线（可编辑）",
                            value="", interactive=True,
                            lines=12, max_lines=30,
                            elem_classes=["preview-panel"],
                        )
                        save_plot_btn_ui = gr.Button("保存情节主线", size="sm")

                    with gr.TabItem("角色体系"):
                        character_display = gr.Textbox(
                            label="角色体系（可编辑）",
                            value="", interactive=True,
                            lines=14, max_lines=35,
                            elem_classes=["preview-panel"],
                        )
                        save_char_btn_ui = gr.Button("保存角色体系", size="sm")

                    with gr.TabItem("章节大纲"):
                        outline_display = gr.Textbox(
                            label="章节大纲（可编辑）",
                            value="", interactive=True,
                            lines=16, max_lines=40,
                            elem_classes=["preview-panel"],
                        )
                        save_outline_btn_ui = gr.Button("保存大纲", size="sm")

                    with gr.TabItem("写作指导"):
                        guide_display = gr.Textbox(
                            label="写作指导（可编辑）",
                            value="", interactive=True,
                            lines=10, max_lines=25,
                            elem_classes=["preview-panel"],
                        )
                        save_guide_btn_ui = gr.Button("保存写作指导", size="sm")

                    with gr.TabItem("章节正文"):
                        chapter_display = gr.Textbox(
                            label="章节正文（可编辑）",
                            value="", interactive=True,
                            lines=22, max_lines=55,
                            elem_classes=["preview-panel"],
                        )
                        save_chapter_btn_ui = gr.Button("保存章节正文", size="sm")

                    with gr.TabItem("累积摘要"):
                        summary_display = gr.Textbox(
                            label="累积摘要（可编辑）",
                            value="", interactive=True,
                            lines=10, max_lines=25,
                            elem_classes=["preview-panel"],
                        )
                        save_summary_btn_ui = gr.Button("保存摘要", size="sm")

        # ============================================================
        # 事件绑定
        # ============================================================
        all_outputs = [
            status_text, progress_bar, step_label,
            plot_display, character_display, outline_display,
            outline_count_label, guide_display,
            chapter_title_label, chapter_word_count_label,
            chapter_display, summary_display, save_status,
            step1_btn, step2_btn, step3_btn,
            step4_btn, step5_btn, step6_btn,
            next_step_btn, chapter_num_input,
        ]

        # 工程管理
        set_project_btn.click(
            fn=set_project_dir_click,
            outputs=all_outputs + [project_dir],
        )
        save_project_btn.click(
            fn=save_project_click,
            inputs=[chapter_save_path, summary_min, summary_max],
            outputs=[save_status],
        )
        load_project_btn.click(
            fn=load_project_click,
            outputs=all_outputs + [
                project_dir, api_url, api_key,
                writer_model, editor_model, temperature,
                chapter_count, min_words, target_words,
                summary_min, summary_max, character_count,
                direction_input, chapter_save_path,
            ],
        )

        # API 检测
        check_writer_btn.click(
            fn=lambda u, k, m: asyncio.run(check_api_health(u, k, m)),
            inputs=[api_url, api_key, writer_model], outputs=[api_status],
        )
        check_editor_btn.click(
            fn=lambda u, k, m: asyncio.run(check_api_health(u, k, m)),
            inputs=[api_url, api_key, editor_model], outputs=[api_status],
        )

        # 保存 JSON
        save_config_btn.click(
            fn=save_api_config_click,
            inputs=[api_url, api_key, writer_model, editor_model, temperature,
                    chapter_count, min_words, target_words,
                    summary_min, summary_max, character_count],
            outputs=[save_status],
        )
        save_prompts_btn.click(fn=save_prompts_click, outputs=[save_status])
        about_btn.click(fn=about_click)

        # 步骤按钮
        step1_btn.click(
            fn=step_generate_plot,
            inputs=[project_dir, direction_input,
                    api_url, api_key, writer_model, editor_model, temperature,
                    chapter_count, min_words, target_words,
                    summary_min, summary_max, character_count],
            outputs=all_outputs,
        )
        step2_btn.click(fn=step_generate_characters, outputs=all_outputs)
        step3_btn.click(fn=step_generate_outline_async, outputs=all_outputs)
        step4_btn.click(fn=step_generate_guide,
                        inputs=[chapter_num_input], outputs=all_outputs)
        step5_btn.click(fn=step_generate_chapter_content,
                        inputs=[chapter_num_input], outputs=all_outputs)
        step6_btn.click(fn=step_generate_summary_content,
                        inputs=[chapter_num_input], outputs=all_outputs)

        # 下一步
        next_step_btn.click(fn=next_step_click, outputs=all_outputs)

        # 章节跳转
        goto_chapter_btn.click(
            fn=goto_chapter_click,
            inputs=[chapter_num_input],
            outputs=[guide_display, chapter_display, summary_display,
                     chapter_title_label, chapter_word_count_label, save_status],
        )

        # 各模块保存
        save_plot_btn_ui.click(
            fn=save_plot_btn, inputs=[plot_display], outputs=all_outputs,
        )
        save_char_btn_ui.click(
            fn=save_characters_btn, inputs=[character_display], outputs=all_outputs,
        )
        save_outline_btn_ui.click(
            fn=save_outline_btn, inputs=[outline_display], outputs=all_outputs,
        )
        save_guide_btn_ui.click(
            fn=save_guide_btn, inputs=[guide_display], outputs=all_outputs,
        )
        save_chapter_btn_ui.click(
            fn=save_chapter_btn,
            inputs=[chapter_num_input, chapter_display, chapter_save_path],
            outputs=all_outputs,
        )
        save_summary_btn_ui.click(
            fn=save_summary_btn,
            inputs=[summary_display],
            outputs=all_outputs,
        )

    launch_kwargs = {
        "css": css,
        "head": google_fonts_html,
        "theme": custom_theme,
    }
    return app, launch_kwargs


if __name__ == "__main__":
    app, launch_kwargs = create_ui()
    app.launch(
        server_name="127.0.0.1",
        server_port=7860,
        share=False,
        show_error=True,
        inbrowser=True,
        **launch_kwargs,
    )
