"""
文件管理模块
基于工程路径模式：所有文件保存在用户指定的项目目录下
"""

import json
import os
import threading
from typing import Optional

_write_lock = threading.Lock()


class FileManager:
    """小说文件管理器 — 工程路径模式"""

    def __init__(self):
        self._project_dir: Optional[str] = None

    @property
    def project_dir(self) -> str:
        if self._project_dir is None:
            raise RuntimeError("工程目录未设置，请先调用 set_project_dir()")
        return self._project_dir

    @property
    def chapters_dir(self) -> str:
        """章节单独保存目录"""
        p = os.path.join(self.project_dir, "chapters")
        os.makedirs(p, exist_ok=True)
        return p

    def set_project_dir(self, path: str) -> str:
        """设置工程根目录（不存在则自动创建）"""
        self._project_dir = path
        os.makedirs(path, exist_ok=True)
        os.makedirs(os.path.join(path, "chapters"), exist_ok=True)
        os.makedirs(os.path.join(path, "guides"), exist_ok=True)
        os.makedirs(os.path.join(path, "summaries"), exist_ok=True)
        return path

    def has_project(self) -> bool:
        """是否已设置工程目录"""
        return self._project_dir is not None

    # ---------- 通用读写 ----------

    def _write_file(self, rel_path: str, content: str, mode: str = "w") -> str:
        """线程安全地写入文件（相对工程目录的路径）"""
        filepath = os.path.join(self.project_dir, rel_path)
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with _write_lock:
            with open(filepath, mode, encoding="utf-8") as f:
                f.write(content)
                if mode == "w" and not content.endswith("\n"):
                    f.write("\n")
        return filepath

    def _read_file(self, rel_path: str) -> Optional[str]:
        """读取工程目录下的文件"""
        filepath = os.path.join(self.project_dir, rel_path)
        if not os.path.exists(filepath):
            return None
        with open(filepath, "r", encoding="utf-8") as f:
            return f.read()

    def _write_json(self, rel_path: str, data: dict) -> str:
        """保存JSON文件"""
        content = json.dumps(data, ensure_ascii=False, indent=2)
        return self._write_file(rel_path, content)

    def _read_json(self, rel_path: str) -> Optional[dict]:
        """读取JSON文件"""
        raw = self._read_file(rel_path)
        if raw is None:
            return None
        return json.loads(raw)

    def save_any_text(self, filename: str, content: str) -> str:
        """通用文本保存"""
        return self._write_file(filename, content)

    def read_any_text(self, filename: str) -> Optional[str]:
        """通用文本读取"""
        return self._read_file(filename)

    # ---------- 各模块单独保存 ----------

    def save_plot_mainline(self, content: str) -> str:
        return self._write_file("情节主线.txt", content)

    def save_character_system(self, content: str) -> str:
        return self._write_file("角色体系.txt", content)

    def save_outline_all(self, outline_dict: dict) -> str:
        lines = []
        for num in sorted(outline_dict.keys()):
            info = outline_dict[num]
            lines.append(f"第{num:03d}章：{info['title']}")
            lines.append(f"简介：{info['brief']}")
            lines.append("")
        return self._write_file("大纲汇总.txt", "\n".join(lines))

    def save_outline_chapter(self, chapter_number: int, title: str, brief: str) -> str:
        header = f"第{chapter_number:03d}章：{title}"
        line = f"{header}\n简介：{brief}\n\n"
        return self._write_file("大纲汇总.txt", line, mode="a")

    def save_writing_guide(self, chapter_number: int, title: str, guide: str) -> str:
        header = f"{'=' * 40}\n第{chapter_number:03d}章：{title}\n{'=' * 40}"
        content = f"{header}\n{guide}\n\n"
        return self._write_file("写作指导汇总.txt", content, mode="a")

    def save_full_setting(self, setting: str) -> str:
        return self._write_file("完整设定.txt", setting)

    def save_summary(self, chapter_number: int, summary: str) -> str:
        header = f"--- 第{chapter_number:03d}章摘要 ---"
        content = f"{header}\n{summary}\n\n"
        return self._write_file("摘要汇总.txt", content, mode="a")

    # ---------- 章节单独保存 ----------

    def save_chapter_individual(
        self, chapter_number: int, title: str, content: str
    ) -> str:
        """每章正文保存为单独的TXT文件"""
        safe_title = title.replace("/", "_").replace("\\", "_").replace(":", "_")[:40]
        filename = f"第{chapter_number:03d}章_{safe_title}.txt"
        filepath = os.path.join(self.chapters_dir, filename)
        header = f"第{chapter_number:03d}章：{title}\n\n"
        with _write_lock:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(header)
                f.write(content)
                if not content.endswith("\n"):
                    f.write("\n")
        return filepath

    def read_chapter_individual(self, chapter_number: int) -> Optional[str]:
        """读取指定章节的单独文件"""
        chapters_dir = self.chapters_dir
        prefix = f"第{chapter_number:03d}章_"
        if not os.path.exists(chapters_dir):
            return None
        for fname in os.listdir(chapters_dir):
            if fname.startswith(prefix) and fname.endswith(".txt"):
                with open(os.path.join(chapters_dir, fname), "r", encoding="utf-8") as f:
                    return f.read()
        return None

    def list_chapter_files(self) -> list:
        """列出所有已保存的章节文件"""
        if not os.path.exists(self.chapters_dir):
            return []
        files = []
        for fname in sorted(os.listdir(self.chapters_dir)):
            if fname.endswith(".txt"):
                files.append(os.path.join(self.chapters_dir, fname))
        return files

    # ---------- JSON 配置/状态 ----------

    def save_api_config(self, config_dict: dict) -> str:
        return self._write_json("api_config.json", config_dict)

    def load_api_config(self) -> Optional[dict]:
        return self._read_json("api_config.json")

    def save_system_prompts(self, prompts_dict: dict) -> str:
        return self._write_json("system_prompts.json", prompts_dict)

    def load_system_prompts(self) -> Optional[dict]:
        return self._read_json("system_prompts.json")

    def save_project_state(self, state_dict: dict) -> str:
        return self._write_json("project_state.json", state_dict)

    def load_project_state(self) -> Optional[dict]:
        return self._read_json("project_state.json")

    # ---------- 工具 ----------

    def get_save_path(self, filename: str) -> str:
        return os.path.join(self.project_dir, filename)

    def file_exists(self, filename: str) -> bool:
        return os.path.exists(os.path.join(self.project_dir, filename))
