"""Налаштування застосунку. Обов'язкові змінні лишаються без дефолту (pydantic
підніме `ValidationError` на старті), щоб забутий секрет не мовчав."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    # Публічна назва — у код не вшивається (та сама причина, що в skeleton/env.example).
    # Дефолт — навмисно видимий плейсхолдер (як `<Назва>` у skeleton/env.example), а не
    # правдоподібне на вигляд значення: забутий APP_TITLE в .env одразу видно в заголовку
    # OpenAPI-документації (`/docs`, FastAPI(title=...)), а не мовчки лишає щось схоже на
    # робочу назву.
    app_title: str = "<Назва>"
    log_level: str = "INFO"
    # Дозволені джерела CORS для дев-сервера Vite (проді SPA й API — той самий origin,
    # CORS не потрібен: web/dist роздає сам FastAPI).
    cors_allow_origins: list[str] = ["http://127.0.0.1:5173", "http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
