from __future__ import annotations

import logging

from pymongo.errors import OperationFailure

import backend.api.database as database_module
from backend.api.database import ApiDatabase
from backend.api.models import ApiPrincipal, ROLE_PERMISSIONS, UserRole
from backend.api.settings import ApiSettings


class Cursor(list):
    def sort(self, *_args, **_kwargs):
        return self

    def skip(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self


class Collection:
    def __init__(self):
        self.query = None

    def find_one(self, query, _projection=None):
        self.query = query
        return None

    def count_documents(self, query):
        self.query = query
        return 0

    def find(self, query, projection):
        self.query = query
        return Cursor()


class FakeMongoDatabase:
    def __init__(self):
        self.collection = Collection()

    def __getitem__(self, name):
        assert name == "safer_api_runs"
        return self.collection


def test_run_history_query_is_scoped_to_owner_and_organization():
    database = ApiDatabase(ApiSettings())
    database.database = FakeMongoDatabase()
    database.status = "connected"
    principal = ApiPrincipal(
        subject="auth0|one",
        email="one@example.com",
        role=UserRole.OPERATIONS_CONTROLLER,
        organization_id="org-one",
        permissions=ROLE_PERMISSIONS[UserRole.OPERATIONS_CONTROLLER],
    )

    rows, total = database.list_owned_runs(principal, page=1, page_size=20)

    assert rows == []
    assert total == 0
    assert database.database.collection.query["owner_id"] == "auth0|one"
    assert database.database.collection.query["organization_id"] == "org-one"


def test_single_run_lookup_is_scoped_to_owner_and_organization():
    database = ApiDatabase(ApiSettings())
    database.database = FakeMongoDatabase()
    database.status = "connected"
    principal = ApiPrincipal(
        subject="auth0|one",
        email="one@example.com",
        role=UserRole.OPERATIONS_CONTROLLER,
        organization_id="org-one",
        permissions=ROLE_PERMISSIONS[UserRole.OPERATIONS_CONTROLLER],
    )

    run = database.get_owned_run("run-one", principal)

    assert run is None
    assert database.database.collection.query == {
        "run_id": "run-one",
        "owner_id": "auth0|one",
        "organization_id": "org-one",
    }


def test_disabled_and_unknown_accounts_are_rejected_without_email_fallback():
    class Users:
        def find_one(self, query):
            if query.get("auth0_sub") == "auth0|disabled":
                return {"auth0_sub": "auth0|disabled", "status": "disabled"}
            return None

    class AccountDatabase:
        def __getitem__(self, _name):
            return Users()

    database = ApiDatabase(ApiSettings())
    database.database = AccountDatabase()
    database.status = "connected"
    assert database.authenticate_account(
        subject="auth0|disabled",
        email="disabled@example.com",
        email_verified=True,
    ) is None
    assert database.authenticate_account(
        subject="auth0|unknown",
        email="unknown@example.com",
        email_verified=False,
    ) is None


def test_result_queries_apply_visible_run_type():
    class AggregateCollection:
        def __init__(self):
            self.pipelines = []

        def aggregate(self, pipeline):
            self.pipelines.append(pipeline)
            return []

    class RunsDatabase:
        def __init__(self):
            self.runs = AggregateCollection()

        def __getitem__(self, name):
            assert name == "safer_api_runs"
            return self.runs

    database = ApiDatabase(ApiSettings())
    database.database = RunsDatabase()
    database.status = "connected"
    principal = ApiPrincipal(
        subject="auth0|one",
        email="one@example.com",
        role=UserRole.OPERATIONS_CONTROLLER,
        organization_id="org-one",
        permissions=ROLE_PERMISSIONS[UserRole.OPERATIONS_CONTROLLER],
    )

    rows, total = database.list_run_result_items(
        "agents",
        principal,
        page=1,
        page_size=20,
        run_type="simulation",
    )

    assert rows == []
    assert total == 0
    first_match = database.database.runs.pipelines[0][0]
    assert first_match["$match"]["run_type"] == "simulation"
    assert first_match["$match"]["owner_id"] == "auth0|one"
    assert first_match["$match"]["organization_id"] == "org-one"


def test_environment_settings_resolve_app_env_and_atlas_uri(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("SAFER_API_MONGODB_ENABLED", "true")
    monkeypatch.setenv(
        "MONGODB_URI",
        "mongodb+srv://test-user:placeholder@test.example/safer_db",
    )
    monkeypatch.setenv("MONGODB_DATABASE", "safer_db")

    settings = ApiSettings.from_environment()

    assert settings.environment == "development"
    assert settings.mongo_enabled is True
    assert settings.mongo_database == "safer_db"
    assert settings.mongo_uri.startswith("mongodb+srv://")


def test_api_database_parses_uri_and_selects_configured_database(monkeypatch):
    class Client:
        admin = type("Admin", (), {"command": lambda _self, command: {"ok": 1}})()

        def __getitem__(self, database_name):
            selected_databases.append(database_name)
            return object()

        def close(self):
            return None

    selected_databases = []
    options = {}
    monkeypatch.setattr(
        database_module,
        "MongoClient",
        lambda uri, **kwargs: (options.update(uri=uri, **kwargs) or Client()),
    )
    database = ApiDatabase(
        ApiSettings(
            mongo_enabled=True,
            mongo_uri="mongodb://app-user:placeholder@localhost/uri_database",
            mongo_database="safer_db",
        )
    )
    monkeypatch.setattr(database, "_ensure_api_indexes", lambda: None)

    assert database.connect() is True
    assert selected_databases == ["safer_db"]
    assert options["uri"].endswith("/uri_database")
    assert database.database is not None
    assert database.status == "connected"


def test_atlas_uri_defaults_authentication_source_to_admin(monkeypatch):
    class Client:
        admin = type("Admin", (), {"command": lambda _self, command: {"ok": 1}})()

        def __getitem__(self, _database_name):
            return object()

        def close(self):
            return None

    options = {}
    monkeypatch.setattr(
        database_module,
        "parse_uri",
        lambda _uri, warn=False: {"username": "app-user", "options": {}},
    )
    monkeypatch.setattr(
        database_module,
        "MongoClient",
        lambda _uri, **kwargs: (options.update(kwargs) or Client()),
    )
    database = ApiDatabase(
        ApiSettings(
            mongo_enabled=True,
            mongo_uri="mongodb+srv://app-user:placeholder@cluster.example/safer_db",
            mongo_database="safer_db",
        )
    )
    monkeypatch.setattr(database, "_ensure_api_indexes", lambda: None)

    assert database.connect() is True
    assert options["authSource"] == "admin"


def test_atlas_uri_preserves_explicit_authentication_source(monkeypatch):
    class Client:
        admin = type("Admin", (), {"command": lambda _self, command: {"ok": 1}})()

        def __getitem__(self, _database_name):
            return object()

        def close(self):
            return None

    options = {}
    monkeypatch.setattr(
        database_module,
        "parse_uri",
        lambda _uri, warn=False: {
            "username": "app-user",
            "options": {"authSource": "custom-auth-db"},
        },
    )
    monkeypatch.setattr(
        database_module,
        "MongoClient",
        lambda _uri, **kwargs: (options.update(kwargs) or Client()),
    )
    database = ApiDatabase(
        ApiSettings(
            mongo_enabled=True,
            mongo_uri="mongodb+srv://app-user:placeholder@cluster.example/safer_db?authSource=custom-auth-db",
            mongo_database="safer_db",
        )
    )
    monkeypatch.setattr(database, "_ensure_api_indexes", lambda: None)

    assert database.connect() is True
    assert "authSource" not in options


def test_api_database_logs_sanitized_connection_failure(caplog, monkeypatch):
    class Admin:
        def command(self, _command):
            raise OperationFailure(
                "Authentication failed for "
                "mongodb://uri-user:uri-password@cluster.example/safer_db "
                "password=uri-password token=token-value"
            )

    class Client:
        admin = Admin()

        def close(self):
            return None

    monkeypatch.setattr(database_module, "MongoClient", lambda *_args, **_kwargs: Client())
    database = ApiDatabase(
        ApiSettings(
            mongo_enabled=True,
            mongo_uri="mongodb://uri-user:uri-password@cluster.example/safer_db",
        )
    )

    with caplog.at_level(logging.ERROR, logger="safer.api.database"):
        assert database.connect() is False

    assert "error_class=OperationFailure" in caplog.text
    assert "Authentication failed" in caplog.text
    assert "[REDACTED]" in caplog.text
    for secret in ("uri-user", "uri-password", "cluster.example", "token-value"):
        assert secret not in caplog.text
