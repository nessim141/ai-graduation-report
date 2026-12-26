from functools import lru_cache
from typing import Protocol


class ModelGateway(Protocol):
    def chat_completion_json(
        self,
        system_prompt: str,
        user_prompt: str,
        deployment: str,
    ) -> str: ...

    def create_embeddings(self, texts: list[str]) -> list[list[float]]: ...

    def check_chat_deployment_access(self, deployment: str, timeout: float) -> None: ...

    def close(self) -> None: ...


@lru_cache(maxsize=1)
def get_model_gateway() -> ModelGateway:
    from app.services.azure_openai_model_gateway import AzureOpenAIModelGateway

    return AzureOpenAIModelGateway()


def close_model_gateway() -> None:
    if get_model_gateway.cache_info().currsize:
        get_model_gateway().close()
    get_model_gateway.cache_clear()
