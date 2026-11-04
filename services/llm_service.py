import os

from openai import AsyncOpenAI
from pydantic import ValidationError

from models.review_result import ReviewResult


class LLMService:
    GOOGLE_AI_STUDIO_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

    def __init__(self, api_key: str | None = None) -> None:
        resolved_api_key = (
            api_key
            or os.getenv("LLM_API_KEY")
            or os.getenv("LLM_API")
            or os.getenv("LLM_api")
        )
        if not resolved_api_key:
            raise RuntimeError("LLM_API_KEY is required to run code reviews.")

        provider = (
            os.getenv("LLM_PROVIDER")
            or os.getenv("LLM_provider")
            or ""
        ).lower()
        base_url = os.getenv("LLM_BASE_URL")
        if not base_url and provider in {"google", "gemini", "google_ai_studio", "google-ai-studio"}:
            base_url = self.GOOGLE_AI_STUDIO_BASE_URL

        self.client = AsyncOpenAI(
            api_key=resolved_api_key,
            base_url=base_url,
        )
        self.provider = provider
        self.model = (
            os.getenv("LLM_MODEL")
            or os.getenv("LLM_model")
            or (
                "gemini-3.5-flash-lite"
                if provider in {"google", "gemini", "google_ai_studio", "google-ai-studio"}
                else "gpt-4o-mini"
            )
        )

    async def review_code(
        self,
        system_prompt: str,
        review_prompt: str,
    ) -> ReviewResult:
        if self.provider in {"google", "gemini", "google_ai_studio", "google-ai-studio"}:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": review_prompt},
                ],
                response_format={"type": "json_object"},
                temperature=0,
            )
            content = response.choices[0].message.content
            if not content:
                raise RuntimeError("The language model returned no review content.")
            try:
                return ReviewResult.model_validate_json(content)
            except ValidationError as exc:
                raise RuntimeError(
                    "The language model returned malformed JSON for the review."
                ) from exc

        response = await self.client.responses.parse(
            model=self.model,
            input=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": review_prompt},
            ],
            text_format=ReviewResult,
        )
        if response.output_parsed is None:
            raise RuntimeError("The language model returned no parsed review.")
        return response.output_parsed

    async def close(self) -> None:
        await self.client.close()