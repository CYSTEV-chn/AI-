"""
配置管理模块
提供生成过程中的所有可配置参数，支持UI覆盖和JSON序列化
"""

from dataclasses import dataclass, field, asdict


@dataclass
class GenerationConfig:
    """小说生成全局配置"""

    # API 配置
    api_base_url: str = "http://192.168.0.74:6006/v1/"
    api_key: str = "123ABC"
    writer_model_id: str = "zuojia:latest"
    editor_model_id: str = "bianji:latest"
    model_temperature: float = 0.6
    api_timeout: int = 300
    max_retries: int = 3

    # 小说参数
    chapter_count: int = 100
    chapter_min_words: int = 2000
    chapter_target_words: int = 2500
    chapter_max_words: int = 5000

    # 情节主线参数
    plot_mainline_words: int = 800

    # 角色体系参数
    character_count: int = 8

    # 写作指导参数
    writing_guide_words: int = 200

    # 摘要参数
    summary_min_words: int = 100
    summary_max_words: int = 300

    # 续写参数
    max_continuation_rounds: int = 10
    continuation_truncate_ratio: float = 0.95
    retry_on_short: int = 3

    # 输出目录
    output_base_dir: str = r"D:\桌面\NovelGen"

    def to_dict(self) -> dict:
        """序列化为字典"""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "GenerationConfig":
        """从字典反序列化"""
        valid_keys = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid_keys}
        return cls(**filtered)


@dataclass
class ChapterOutline:
    """单个章节大纲"""
    chapter_number: int
    chapter_title: str
    chapter_brief: str


@dataclass
class ChapterResult:
    """单个章节生成结果"""
    chapter_number: int
    chapter_title: str
    chapter_brief: str
    writing_guide: str
    chapter_content: str
    chapter_summary: str
    word_count: int


@dataclass
class ProjectState:
    """完整的工程状态，用于保存/加载"""

    # 配置
    config: dict = field(default_factory=dict)

    # 基础设定
    direction: str = ""
    plot_mainline: str = ""
    character_system: str = ""
    narrative_setting: str = ""

    # 大纲
    outline: dict = field(default_factory=dict)  # {num: {title, brief}}

    # 章节结果
    chapter_results: dict = field(default_factory=dict)  # {num: {...}}

    # 当前进度
    current_chapter: int = 1
    previous_summary: str = ""
    previous_chapter_content: str = ""

    # 当前工作流步骤 (1-6)
    current_step: int = 0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ProjectState":
        valid_keys = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid_keys}
        return cls(**filtered)
