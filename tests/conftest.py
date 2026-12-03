import secrets

import pytest


@pytest.fixture(autouse=True)
def estoque_settings_limpas():
    """As duas configurações da chave são cacheadas (lru_cache); limpar antes e depois
    impede que um teste herde a configuração lida pelo anterior."""
    from app.estoque import get_estoque_settings
    from estoque_api.seguranca import get_service_key

    get_estoque_settings.cache_clear()
    get_service_key.cache_clear()
    yield
    get_estoque_settings.cache_clear()
    get_service_key.cache_clear()


@pytest.fixture(autouse=True)
def crud_auth_environment(request, monkeypatch):
    """Configure startup for existing CRUD tests without authenticating those routes."""
    if request.path.name != "test_api.py":
        yield
        return
    from app.auth.config import get_auth_settings

    monkeypatch.setenv("AUTH_JWT_SECRET", secrets.token_urlsafe(48))
    # development: estes testes não usam o Estoque; em production a Cafeteria
    # exigiria ESTOQUE_API_URL e SERVICE_API_KEY na subida.
    monkeypatch.setenv("AUTH_ENVIRONMENT", "development")
    monkeypatch.setenv("AUTH_ALLOW_INSECURE_HTTP", "false")
    monkeypatch.setenv("AUTH_ALLOWED_ORIGINS", "https://testserver")
    monkeypatch.delenv("ESTOQUE_API_URL", raising=False)
    get_auth_settings.cache_clear()
    yield
    get_auth_settings.cache_clear()


@pytest.fixture(autouse=True)
def admin_logado(request):
    """Os testes de CRUD e de estoque rodam como admin, sem passar pelo login."""
    if request.path.name not in ("test_api.py", "test_estoque.py"):
        yield
        return
    from app.auth.dependencies import get_current_user, require_csrf
    from app.main import app
    from app.models import User, UserRole

    app.dependency_overrides[get_current_user] = lambda: User(
        name="Admin", email="admin@teste.com", role=UserRole.ADMIN, is_active=True
    )
    app.dependency_overrides[require_csrf] = lambda: None
    yield
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(require_csrf, None)
