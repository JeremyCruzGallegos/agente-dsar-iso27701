"""Límites de esquema y contrato mínimo requerido por el adaptador PIMS."""
import pytest

from dsar_api.config import schema_engine_options


def test_schema_search_path_is_restricted():
    assert schema_engine_options("postgresql+psycopg://user@db/pims", "dsar") == {
        "connect_args": {"options": "-csearch_path=dsar"}
    }


@pytest.mark.parametrize("schema", ["public,dsar", "dsar;DROP", "DSAR", "dsar-x", "\"dsar\""])
def test_invalid_schema_is_rejected(schema):
    with pytest.raises(RuntimeError):
        schema_engine_options("postgresql+psycopg://user@db/pims", schema)


def test_schema_requires_postgresql():
    with pytest.raises(RuntimeError):
        schema_engine_options("sqlite:///local.db", "dsar")


def test_pims_operation_rejects_bad_key_and_input(client):
    assert client.post("/api/case-analysis", json={"case": "acceso"}).status_code == 401
    assert client.post("/api/case-analysis", headers={"X-API-Key": "wrong"},
                       json={"case": "acceso"}).status_code == 401
    result = client.post("/api/case-analysis", headers={"X-API-Key": "test-service-key"}, json={})
    assert result.status_code == 422
    assert result.json["status"] == "error"


def test_pims_operation_has_adapter_fields(client):
    result = client.post("/api/case-analysis", headers={"X-API-Key": "test-service-key"},
                         json={"case": "Hola", "scope": "pims", "history": []})
    assert result.status_code == 200
    assert result.json["status"] == "success"
    assert {"answer", "evidence", "citations", "mode"} <= result.json["data"].keys()


def test_pims_operation_accepts_service_bearer(client):
    result = client.post("/api/case-analysis", headers={"Authorization": "Bearer test-service-key"},
                         json={"case": "Hola", "scope": "pims", "history": []})
    assert result.status_code == 200
    assert result.json["status"] == "success"


@pytest.mark.parametrize("authorization", ["Bearer wrong", "Bearer", "Basic test-service-key",
                                                  "Bearer test-dpo-key", "Bearer  test-service-key"])
def test_pims_operation_rejects_invalid_bearer(client, authorization):
    result = client.post("/api/case-analysis", headers={"Authorization": authorization},
                         json={"case": "Hola", "scope": "pims"})
    assert result.status_code == 401


def test_pims_operation_rejects_ambiguous_credentials(client):
    result = client.post("/api/case-analysis", headers={
        "Authorization": "Bearer test-service-key", "X-API-Key": "test-service-key"
    }, json={"case": "Hola", "scope": "pims"})
    assert result.status_code == 401
