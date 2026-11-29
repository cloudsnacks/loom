"""Tests for the registry kept in Loom's database (app.services.registry_db)."""

import unittest
from unittest.mock import patch

from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.services.registry as registry_module
from app.db import Base, get_db
from app.dependencies.auth import UserInfo, get_current_user
from app.main import app
from app.models.mcp import McpServer
from app.services.registry import RegistryClient, configure_registry, get_registry_client
from app.services.registry_db import DatabaseRegistryClient


class DatabaseRegistryTest(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.sessions = sessionmaker(bind=engine)
        self.registry = DatabaseRegistryClient(session_factory=self.sessions)

    def _create(self, name: str = "search-tools", description: str = "Finds documents") -> str:
        return self.registry.create_record(
            name=name, display_name=name, record_type="MCP", descriptors={"mcpServer": {"name": name}},
            record_version="1.0", description=description,
        )["recordId"]

    def _code(self, call) -> str:
        with self.assertRaises(ClientError) as raised:
            call()
        return raised.exception.response["Error"]["Code"]


class ClientTest(DatabaseRegistryTest):
    def test_a_record_starts_as_a_draft_and_reads_back(self) -> None:
        record_id = self._create()
        record = self.registry.wait_for_record(record_id)
        self.assertEqual(
            (record["status"], record["recordType"], record["displayName"], record["descriptors"]),
            ("DRAFT", "MCP", "search-tools", {"mcpServer": {"name": "search-tools"}}),
        )
        self.assertEqual([r["recordId"] for r in self.registry.list_records()["registryRecords"]], [record_id])
        self.assertTrue(self.registry.registry_id)

    def test_names_are_unique_and_unknown_records_are_not_found(self) -> None:
        self._create()
        self.assertEqual(self._code(self._create), "ConflictException")
        self.assertEqual(self._code(lambda: self.registry.get_record("nope")), "ResourceNotFoundException")
        self.assertEqual(self._code(lambda: self.registry.delete_record("nope")), "ResourceNotFoundException")

    def test_the_lifecycle_only_moves_forward_through_approval(self) -> None:
        record_id = self._create()
        # Nothing is approved or rejected before it is submitted.
        self.assertEqual(self._code(lambda: self.registry.approve_record(record_id)), "ConflictException")
        self.assertEqual(self._code(lambda: self.registry.reject_record(record_id, "no")), "ConflictException")

        self.assertEqual(self.registry.submit_for_approval(record_id)["status"], "PENDING_APPROVAL")
        self.assertEqual(self._code(lambda: self.registry.submit_for_approval(record_id)), "ConflictException")
        rejected = self.registry.reject_record(record_id, "Needs an owner")
        self.assertEqual((rejected["status"], rejected["statusReason"]), ("REJECTED", "Needs an owner"))

        # A rejected record is submitted again, then approved, then retired.
        self.registry.submit_for_approval(record_id)
        self.assertEqual(self.registry.approve_record(record_id, "Looks right")["status"], "APPROVED")
        self.assertEqual(self._code(lambda: self.registry.reject_record(record_id, "late")), "ConflictException")
        self.assertEqual(self.registry.update_record_status(record_id, "DEPRECATED", "Replaced")["status"], "DEPRECATED")
        self.assertEqual(self._code(lambda: self.registry.update_record_status(record_id, "DRAFT", "")), "ValidationException")

    def test_an_update_changes_the_content_and_keeps_the_status(self) -> None:
        record_id = self._create()
        self.registry.submit_for_approval(record_id)
        updated = self.registry.update_record(record_id, "Search", {"mcpServer": {"name": "v2"}}, "2.0")
        self.assertEqual(
            (updated["displayName"], updated["descriptors"], updated["recordVersion"], updated["status"], updated["description"]),
            ("Search", {"mcpServer": {"name": "v2"}}, "2.0", "PENDING_APPROVAL", "Finds documents"),
        )

    def test_search_finds_approved_records_only(self) -> None:
        approved, draft = self._create(), self._create(name="search-drafts")
        self.registry.submit_for_approval(approved)
        self.registry.approve_record(approved)
        found = [r["recordId"] for r in self.registry.search_records("SEARCH documents")["results"]]
        self.assertEqual(found, [approved])
        self.assertEqual(self.registry.search_records("invoices")["results"], [])
        self.assertNotIn(draft, found)


class SelectionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(setattr, registry_module, "_client", registry_module._client)
        registry_module._client = None

    def test_the_environment_selects_the_database(self) -> None:
        with patch.dict("os.environ", {"LOOM_REGISTRY": "database"}):
            client = get_registry_client()
            self.assertIsInstance(client, DatabaseRegistryClient)
            # Saving a registry ARN in the settings does not replace it.
            self.assertIs(configure_registry("some-registry-id"), client)

    def test_without_it_the_registry_is_aws(self) -> None:
        with patch.dict("os.environ", {"LOOM_REGISTRY": "", "LOOM_REGISTRY_ID": ""}):
            client = get_registry_client()
        self.assertIs(type(client), RegistryClient)
        self.assertFalse(client.registry_id)


class RouterTest(DatabaseRegistryTest):
    """The registry routes over the database registry, with nothing mocked but who is signed in."""

    def setUp(self) -> None:
        super().setUp()
        self.db = self.sessions()

        def override_get_db():
            yield self.db

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_current_user] = lambda: UserInfo(
            sub="u-1", username="reviewer", groups=["t-admin", "g-admins-super"],
            scopes={"registry:read", "registry:write"},
        )
        self.addCleanup(app.dependency_overrides.clear)
        self.addCleanup(self.db.close)
        patcher = patch("app.routers.registry.get_registry_client", return_value=self.registry)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(app)

    def test_a_server_goes_from_draft_to_approved_with_an_audit_trail(self) -> None:
        server = McpServer(name="search-tools", endpoint_url="https://mcp.example.com/mcp", transport_type="sse")
        self.db.add(server)
        self.db.commit()

        created = self.client.post("/api/registry/records", json={"resource_type": "mcp", "resource_id": server.id})
        self.assertEqual(created.status_code, 201, created.text)
        record_id = created.json()["record_id"]
        self.assertEqual(created.json()["status"], "DRAFT")

        # Approving before submitting is refused, and says why.
        early = self.client.post(f"/api/registry/records/{record_id}/approve", json={"reason": "ok"})
        self.assertEqual(early.status_code, 409)
        self.assertIn("DRAFT", early.json()["detail"])

        self.assertEqual(self.client.post(f"/api/registry/records/{record_id}/submit").json()["status"], "PENDING_APPROVAL")
        approved = self.client.post(f"/api/registry/records/{record_id}/approve", json={"reason": "Reviewed"})
        self.assertEqual(approved.json()["status"], "APPROVED")
        self.db.refresh(server)
        self.assertEqual((server.registry_record_id, server.registry_status), (record_id, "APPROVED"))

        listed = self.client.get("/api/registry/records", params={"status": "APPROVED"}).json()
        self.assertEqual([r["record_id"] for r in listed], [record_id])
        detail = self.client.get(f"/api/registry/records/{record_id}").json()
        self.assertEqual(detail["status_reason"], "Reviewed")
        self.assertEqual(self.client.get("/api/registry/records/missing").status_code, 404)

        self.assertEqual(self.client.delete(f"/api/registry/records/{record_id}").status_code, 200)

        # The trail outlives the record, newest first, with who did it.
        events = self.client.get("/api/registry/events", params={"record_id": record_id}).json()
        self.assertEqual(
            [(e["action"], e["from_status"], e["to_status"], e["actor"]) for e in events],
            [
                ("delete", "APPROVED", None, "reviewer"),
                ("approve", "PENDING_APPROVAL", "APPROVED", "reviewer"),
                ("submit", "DRAFT", "PENDING_APPROVAL", "reviewer"),
                ("create", None, "DRAFT", "reviewer"),
            ],
        )
        self.assertEqual(events[1]["reason"], "Reviewed")
