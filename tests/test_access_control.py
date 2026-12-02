import unittest

from sqlalchemy import create_engine, text

from app.access_control import (
    AccessControl,
    AuthenticationError,
    AuthorizationError,
)


class AccessControlTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://")
        with self.engine.begin() as connection:
            for statement in SCHEMA:
                connection.execute(text(statement))
            connection.execute(
                text(
                    """
                    INSERT INTO users (
                        id, username, display_name, platform_role, api_key_hash
                    ) VALUES (1, 'local-admin', '本地管理员', 'admin', NULL)
                    """
                )
            )
        self.access = AccessControl(self.engine, auth_required=False)

    def test_local_admin_creates_knowledge_base_as_owner(self) -> None:
        admin = self.access.authenticate(None)

        knowledge_base = self.access.create_knowledge_base(
            admin,
            name="产品知识库",
            description="产品文档",
        )

        self.assertEqual(knowledge_base["membership_role"], "owner")
        self.assertEqual(
            self.access.require(admin, knowledge_base["id"], "manage").name,
            "产品知识库",
        )

    def test_roles_enforce_read_write_and_manage_boundaries(self) -> None:
        admin = self.access.authenticate(None)
        knowledge_base = self.access.create_knowledge_base(
            admin, name="权限测试", description=None
        )
        editor = self.access.create_user(
            admin,
            username="editor",
            display_name="编辑者",
        )
        viewer = self.access.create_user(
            admin,
            username="viewer",
            display_name="只读者",
        )
        self.access.add_member(
            admin,
            knowledge_base["id"],
            username="editor",
            membership_role="editor",
        )
        self.access.add_member(
            admin,
            knowledge_base["id"],
            username="viewer",
            membership_role="viewer",
        )

        editor_principal = self.access.authenticate(editor["api_key"])
        viewer_principal = self.access.authenticate(viewer["api_key"])
        self.access.require(editor_principal, knowledge_base["id"], "write")
        self.access.require(viewer_principal, knowledge_base["id"], "read")
        with self.assertRaises(AuthorizationError):
            self.access.require(viewer_principal, knowledge_base["id"], "write")
        with self.assertRaises(AuthorizationError):
            self.access.require(editor_principal, knowledge_base["id"], "manage")
        with self.assertRaises(AuthorizationError):
            self.access.list_members(editor_principal, knowledge_base["id"])

        members = self.access.list_members(admin, knowledge_base["id"])
        self.assertEqual(
            {member["membership_role"] for member in members},
            {"owner", "editor", "viewer"},
        )

    def test_auth_required_rejects_missing_or_invalid_key(self) -> None:
        required = AccessControl(self.engine, auth_required=True)

        with self.assertRaises(AuthenticationError):
            required.authenticate(None)
        with self.assertRaises(AuthenticationError):
            required.authenticate("wrong-key")


SCHEMA = [
    """
    CREATE TABLE users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username VARCHAR(100) NOT NULL UNIQUE,
        display_name VARCHAR(100) NOT NULL,
        platform_role VARCHAR(32) NOT NULL DEFAULT 'member',
        api_key_hash CHAR(64) UNIQUE,
        active BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE knowledge_bases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name VARCHAR(120) NOT NULL,
        description VARCHAR(500),
        owner_user_id INTEGER NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE knowledge_base_members (
        knowledge_base_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        membership_role VARCHAR(32) NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (knowledge_base_id, user_id)
    )
    """,
]


if __name__ == "__main__":
    unittest.main()
