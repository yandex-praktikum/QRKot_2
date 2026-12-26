from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_title: str = 'QRKot: фонд пожертвований'
    database_url: str = 'sqlite+aiosqlite:///./fastapi.db'
    secret: str = 'local-course-secret-change-in-env'

    model_config = SettingsConfigDict(env_file='.env', extra='ignore')


settings = Settings()
