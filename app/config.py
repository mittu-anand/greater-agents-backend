from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+asyncpg://taip:taip_local@localhost:5432/taip_farm"
    REDIS_URL: str = "redis://localhost:6379"
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:4173,http://localhost:5174,http://localhost:3000,http://localhost:3001"
    PORT: int = 3001

    # Agent Docker deploy
    AGENT_REPO_URL: str = ""
    AGENT_REPO_BRANCH: str = "main"
    AGENT_PORT_START: int = 9000
    AGENT_PORT_END: int = 9999
    AGENT_HEALTH_TIMEOUT: int = 120

    # Keycloak OIDC — disabled, kept for future use
    KEYCLOAK_URL: str = "http://localhost:8180"
    KEYCLOAK_REALM: str = "greater-agents"
    KEYCLOAK_CLIENT_ID: str = "greater-agents-app"
    KEYCLOAK_CLIENT_SECRET: str = ""

    # Google OAuth
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""

    # JWT for session tokens
    JWT_SECRET: str = "change-me-in-production-use-a-long-random-string"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_HOURS: int = 24 * 7   # 7 days

    # Where to redirect after login
    FRONTEND_URL: str = "http://localhost:5174"
    BACKEND_URL: str = "http://localhost:3001"

    # Credential service
    CREDENTIAL_SERVICE_URL: str = "http://localhost:8002"

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",")]

    class Config:
        env_file = ".env"

settings = Settings()
