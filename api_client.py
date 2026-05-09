"""
OpenAI兼容API客户端模块
封装与本地部署模型的通信，支持异步调用、重试、内容清洗
"""

import asyncio
import logging
from typing import Optional

from openai import AsyncOpenAI

from text_processor import clean_model_output

logger = logging.getLogger(__name__)


class APIClient:
    """OpenAI兼容API客户端"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout: int = 300,
        max_retries: int = 3,
    ):
        base_url = base_url.rstrip("/") + "/"
        self._client = AsyncOpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=float(timeout),
            max_retries=0,  # 我们自己控制重试
        )
        self._max_retries = max_retries
        self._timeout = timeout

    async def call_model(
        self,
        model_id: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.6,
    ) -> str:
        """
        调用模型并返回清洗后的纯文本内容

        Args:
            model_id: 模型ID (如 "zuojia:latest" 或 "bianji:latest")
            system_prompt: 系统提示词
            user_prompt: 用户提示词
            temperature: 模型温度

        Returns:
            清洗后的模型响应文本
        """
        last_error: Optional[Exception] = None

        for attempt in range(1, self._max_retries + 1):
            try:
                response = await self._client.chat.completions.create(
                    model=model_id,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=temperature,
                )
                raw_content = response.choices[0].message.content or ""
                cleaned = clean_model_output(raw_content)

                if not cleaned:
                    logger.warning(
                        "模型 %s 返回空内容 (第%d次尝试)",
                        model_id, attempt,
                    )
                    if attempt < self._max_retries:
                        await asyncio.sleep(2 ** attempt)
                    continue

                return cleaned

            except Exception as exc:
                last_error = exc
                logger.warning(
                    "模型 %s 调用失败 (第%d次尝试): %s",
                    model_id, attempt, exc,
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(2 ** attempt)

        raise RuntimeError(
            f"模型 {model_id} 在 {self._max_retries} 次重试后仍调用失败: {last_error}"
        )

    async def health_check(self, model_id: str) -> bool:
        """检测模型是否可用"""
        try:
            await self.call_model(
                model_id=model_id,
                system_prompt="你是一个助手。",
                user_prompt="请回复'连接成功'两个字。",
                temperature=0.1,
            )
            return True
        except Exception as exc:
            logger.error("健康检查失败 (%s): %s", model_id, exc)
            return False
