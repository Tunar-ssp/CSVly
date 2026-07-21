"""HTTP-level integration tests (no LLM keys, no Docker needed)."""

import io

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SANDBOX_ENABLED", "false")
    monkeypatch.setenv("GEMINI_KEYS", "")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.config import get_settings

    get_settings.cache_clear()
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


CSV = "tarix,mehsul,qiymet\n2025-01-05,Telefon,1200\n2025-01-06,Kofta,\n2025-01-06,Kofta,\n"


def upload(client, sid, content=CSV, name="satislar.csv"):
    return client.post(
        f"/api/sessions/{sid}/upload",
        files={"file": (name, io.BytesIO(content.encode()), "text/csv")},
    )


def test_full_upload_flow(client):
    sid = client.post("/api/sessions", json={"language": "az"}).json()["id"]
    r = upload(client, sid)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "profiled"
    assert body["profile"]["row_count"] == 3

    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["has_data"] is True
    assert detail["profile"]["column_count"] == 3
    assert len(detail["versions"]) == 1


def test_upload_missing_session_404(client):
    r = upload(client, "nope")
    assert r.status_code == 404
    assert r.json()["error"]["key"] == "error.session_not_found"


def test_empty_upload_400(client):
    sid = client.post("/api/sessions", json={}).json()["id"]
    r = upload(client, sid, content="")
    assert r.status_code == 400


def test_reupload_resets_versions(client):
    sid = client.post("/api/sessions", json={}).json()["id"]
    upload(client, sid)
    upload(client, sid, content="a,b\n1,2\n", name="other.csv")
    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["current_version"] == 0
    assert detail["filename"] == "other.csv"
    assert len(detail["versions"]) == 1


def test_chat_without_keys_returns_llm_error(client):
    sid = client.post("/api/sessions", json={}).json()["id"]
    upload(client, sid)
    r = client.post(f"/api/sessions/{sid}/messages", json={"text": "salam"})
    assert r.status_code == 502


def test_chat_without_data_accepted_but_needs_llm(client):
    """Chatting before uploading is allowed (general conversation mode); this
    test env has no Gemini keys configured, so it still 502s on that, not 400."""
    sid = client.post("/api/sessions", json={}).json()["id"]
    r = client.post(f"/api/sessions/{sid}/messages", json={"text": "salam"})
    assert r.status_code == 502


def test_exports(client):
    sid = client.post("/api/sessions", json={}).json()["id"]
    upload(client, sid)
    csv = client.get(f"/api/sessions/{sid}/export/csv")
    assert csv.status_code == 200
    assert b"Telefon" in csv.content
    script = client.get(f"/api/sessions/{sid}/export/script")
    assert script.status_code == 200
    assert b"import polars as pl" in script.content


def test_suggestions_fallback_without_llm(client):
    sid = client.post("/api/sessions", json={"language": "en"}).json()["id"]
    upload(client, sid)
    r = client.get(f"/api/sessions/{sid}/suggestions")
    assert r.status_code == 200
    assert len(r.json()["suggestions"]) >= 3


def test_delete_session_removes_everything(client):
    sid = client.post("/api/sessions", json={}).json()["id"]
    upload(client, sid)
    assert client.delete(f"/api/sessions/{sid}").status_code == 200
    assert client.get(f"/api/sessions/{sid}").status_code == 404


def test_multisheet_excel_flow(client, fixtures_dir):
    sid = client.post("/api/sessions", json={}).json()["id"]
    data = (fixtures_dir / "multi_sheet.xlsx").read_bytes()
    r = client.post(
        f"/api/sessions/{sid}/upload",
        files={"file": ("multi_sheet.xlsx", io.BytesIO(data), "application/vnd.ms-excel")},
    )
    assert r.json()["status"] == "needs_sheet_choice"
    r = client.post(f"/api/sessions/{sid}/upload/sheet", json={"sheet_name": "Costs"})
    assert r.json()["status"] == "profiled"
    assert r.json()["profile"]["columns"][0]["name"] == "y"
