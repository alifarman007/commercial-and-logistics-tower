import pytest
from pydantic import ValidationError

from app.core.config import Settings


def settings(**values) -> Settings:
    return Settings(_env_file=None, **values)


@pytest.mark.parametrize(
    "pasted",
    [
        "https://my-res.openai.azure.com",
        "https://my-res.openai.azure.com/",
        "my-res.openai.azure.com",
        " https://my-res.openai.azure.com/openai/v1/ ",
        "https://my-res.openai.azure.com/openai/deployments/gpt-6.3-astra/chat/completions?api-version=2025-04-01-preview",
        "https://my-res.openai.azure.com/openai/responses?api-version=2025-04-01-preview",
    ],
)
def test_every_endpoint_form_from_the_portal_works(pasted):
    assert (
        settings(azure_foundry_endpoint=pasted).azure_base_url == "https://my-res.openai.azure.com/openai/v1/"
    )


def test_project_endpoint_uses_the_resource():
    pasted = "https://my-res.services.ai.azure.com/api/projects/my-project"
    expected = "https://my-res.services.ai.azure.com/openai/v1/"
    assert settings(azure_foundry_endpoint=pasted).azure_base_url == expected


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg", "postgresql+asyncpg"])
def test_database_url_always_uses_the_async_driver(scheme):
    assert settings(database_url=f"{scheme}://u:p@h/db").database_url == "postgresql+asyncpg://u:p@h/db"


def test_empty_values_in_the_env_file_mean_default(tmp_path, monkeypatch):
    for name in ("STORAGE_DIR", "API_KEY", "CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    env.write_text("STORAGE_DIR=\nAPI_KEY=\nCORS_ORIGINS=https://a.example/, https://b.example\n")
    loaded = Settings(_env_file=env)
    assert loaded.api_key is None
    assert loaded.storage_dir.name == "storage"
    assert loaded.cors_origins == ["https://a.example", "https://b.example"]


@pytest.mark.parametrize("line", ["Authorization: Bearer abc", "X-API-Key:abc", "x_key: a:b c"])
def test_header_for_the_receiver(line):
    loaded = settings(send_fields_url="https://erp.example/in?sig=secret", send_fields_header=line)
    assert loaded.send_fields_header.get_secret_value() == line
    assert str(loaded.send_fields_url) == "https://erp.example/in?sig=secret"
    assert "secret" not in repr(loaded)
    assert "abc" not in repr(loaded)


@pytest.mark.parametrize(
    "wrong",
    [
        {"send_fields_url": "erp.example/secret"},
        {"send_fields_url": "ftp://erp.example/secret"},
        {"send_fields_header": "Bearer secret"},
        {"send_fields_header": "X-Key: "},
        {"send_fields_header": "X-Key: secret\nX-Other: 1"},
        {"send_fields_header": "X-Key: sécret"},
    ],
)
def test_wrong_receiver_is_refused_without_showing_it(wrong):
    with pytest.raises(ValidationError) as caught:
        settings(**wrong)
    assert next(iter(wrong)) in str(caught.value)
    assert "cret" not in str(caught.value)
