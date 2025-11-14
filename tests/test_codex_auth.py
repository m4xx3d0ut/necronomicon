import os

from server import codex_auth


def test_ensure_openai_credentials_from_codex_file(tmp_path, monkeypatch):
    data = {
        "OPENAI_API_KEY": "sk-test-123",
        "tokens": {
            "access_token": "tok-from-file",
        },
        "organizations": [
            {"id": "org-123", "title": "Default"},
        ],
    }
    auth_file = tmp_path / "auth.json"
    auth_file.write_text(__import__("json").dumps(data), encoding="utf-8")
    monkeypatch.setenv("CODEX_AUTH_JSON", str(auth_file))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_ORG_ID", raising=False)

    codex_auth.ensure_openai_credentials()

    assert os.getenv("OPENAI_API_KEY") == "sk-test-123"
    assert os.getenv("OPENAI_ORG_ID") == "org-123"

    # ensure later tests don't inherit these credentials
    os.environ.pop("OPENAI_API_KEY", None)
    os.environ.pop("OPENAI_ORG_ID", None)
