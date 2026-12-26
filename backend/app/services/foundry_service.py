from app.core.config import settings
from app.services.model_gateway import close_model_gateway, get_model_gateway


def create_chat_json(
    system_prompt: str,
    user_prompt: str,
    deployment: str | None = None,
) -> str:
    return get_model_gateway().chat_completion_json(
        system_prompt,
        user_prompt,
        settings.azure_foundry_chat_deployment if deployment is None else deployment,
    )


def create_embeddings(texts: list[str]) -> list[list[float]]:
    return get_model_gateway().create_embeddings(texts)


def check_chat_deployment_access(timeout: float) -> None:
    get_model_gateway().check_chat_deployment_access(
        settings.azure_foundry_chat_deployment,
        timeout,
    )


def close_foundry_clients() -> None:
    close_model_gateway()
