from pathlib import Path

from pipeline.config import get_database_config, get_prr_xlsx_path


def test_database_config_uses_safe_defaults():
    config = get_database_config({})

    assert config == {
        "host": "localhost",
        "database": "med804",
        "user": "postgres",
        "password": "",
    }


def test_database_config_reads_environment_without_mutating_it():
    environment = {
        "MED804_HOST": "db.internal",
        "MED804_DB": "clinical",
        "MED804_USER": "pipeline",
        "MED804_PASS": "test-secret",
    }

    config = get_database_config(environment)

    assert config["host"] == "db.internal"
    assert config["database"] == "clinical"
    assert config["user"] == "pipeline"
    assert config["password"] == "test-secret"
    assert environment["MED804_PASS"] == "test-secret"


def test_prr_path_is_optional_and_expands_home():
    assert get_prr_xlsx_path({}) is None
    assert get_prr_xlsx_path({"PRR_XLSX_PATH": "~/secure/prr.xlsx"}) == Path(
        "~/secure/prr.xlsx"
    ).expanduser()


def test_database_connection_does_not_store_prompted_password(monkeypatch):
    import pipeline.cpg_db_reader as reader

    calls = {}
    sentinel = object()

    class FakeDriver:
        @staticmethod
        def connect(**kwargs):
            calls.update(kwargs)
            return sentinel

    monkeypatch.setattr(reader, "DB_CONFIG", {
        "host": "localhost",
        "database": "med804",
        "user": "postgres",
        "password": "",
    })
    monkeypatch.setattr(reader, "psycopg2", FakeDriver)
    monkeypatch.setattr(reader.getpass, "getpass", lambda _prompt: "temporary-secret")

    assert reader._get_connection() is sentinel
    assert calls["password"] == "temporary-secret"
    assert reader.DB_CONFIG["password"] == ""
