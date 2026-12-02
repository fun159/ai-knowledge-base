import hashlib
import secrets
from dataclasses import dataclass
from hmac import compare_digest

from sqlalchemy import Engine, text


class AuthenticationError(ValueError):
    pass


class AuthorizationError(PermissionError):
    pass


@dataclass(frozen=True)
class Principal:
    id: int
    username: str
    display_name: str
    platform_role: str


@dataclass(frozen=True)
class KnowledgeBaseAccess:
    id: int
    name: str
    description: str | None
    membership_role: str


class AccessControl:
    """Own authentication, membership lookup and RBAC invariants."""

    _ROLE_CAPABILITIES = {
        "viewer": frozenset({"read"}),
        "editor": frozenset({"read", "write", "evaluate"}),
        "owner": frozenset({"read", "write", "evaluate", "manage"}),
    }

    def __init__(self, engine: Engine, *, auth_required: bool) -> None:
        self._engine = engine
        self._auth_required = auth_required

    def bootstrap_admin(self, api_key: str | None) -> None:
        if not api_key:
            if self._auth_required:
                raise AuthenticationError(
                    "启用认证时必须配置 BOOTSTRAP_ADMIN_API_KEY。"
                )
            return
        with self._engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE users
                    SET api_key_hash = :api_key_hash
                    WHERE username = 'local-admin'
                    """
                ),
                {"api_key_hash": self._hash_key(api_key)},
            )

    def authenticate(self, api_key: str | None) -> Principal:
        if not api_key:
            if self._auth_required:
                raise AuthenticationError("缺少 X-API-Key。")
            return self._local_admin()
        api_key_hash = self._hash_key(api_key)
        with self._engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT id, username, display_name, platform_role, api_key_hash
                    FROM users
                    WHERE api_key_hash = :api_key_hash AND active = TRUE
                    """
                ),
                {"api_key_hash": api_key_hash},
            ).mappings().first()
        if row is None or not compare_digest(str(row["api_key_hash"]), api_key_hash):
            raise AuthenticationError("访问密钥无效。")
        return Principal(
            id=int(row["id"]),
            username=str(row["username"]),
            display_name=str(row["display_name"]),
            platform_role=str(row["platform_role"]),
        )

    def list_knowledge_bases(self, principal: Principal) -> list[dict]:
        with self._engine.connect() as connection:
            if principal.platform_role == "admin":
                rows = connection.execute(
                    text(
                        """
                        SELECT kb.id, kb.name, kb.description, kb.owner_user_id,
                               COALESCE(m.membership_role, 'owner') AS membership_role,
                               kb.created_at
                        FROM knowledge_bases kb
                        LEFT JOIN knowledge_base_members m
                          ON m.knowledge_base_id = kb.id AND m.user_id = :user_id
                        ORDER BY kb.created_at, kb.id
                        """
                    ),
                    {"user_id": principal.id},
                ).mappings().all()
            else:
                rows = connection.execute(
                    text(
                        """
                        SELECT kb.id, kb.name, kb.description, kb.owner_user_id,
                               m.membership_role, kb.created_at
                        FROM knowledge_base_members m
                        JOIN knowledge_bases kb ON kb.id = m.knowledge_base_id
                        WHERE m.user_id = :user_id
                        ORDER BY kb.created_at, kb.id
                        """
                    ),
                    {"user_id": principal.id},
                ).mappings().all()
        return [dict(row) for row in rows]

    def require(
        self,
        principal: Principal,
        knowledge_base_id: int,
        capability: str,
    ) -> KnowledgeBaseAccess:
        with self._engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT kb.id, kb.name, kb.description, m.membership_role
                    FROM knowledge_bases kb
                    LEFT JOIN knowledge_base_members m
                      ON m.knowledge_base_id = kb.id AND m.user_id = :user_id
                    WHERE kb.id = :knowledge_base_id
                    """
                ),
                {
                    "user_id": principal.id,
                    "knowledge_base_id": knowledge_base_id,
                },
            ).mappings().first()
        if row is None:
            raise AuthorizationError("知识库不存在或无权访问。")
        membership_role = str(row["membership_role"] or "")
        if principal.platform_role == "admin":
            membership_role = membership_role or "owner"
        elif capability not in self._ROLE_CAPABILITIES.get(membership_role, frozenset()):
            raise AuthorizationError("当前成员角色没有执行该操作的权限。")
        return KnowledgeBaseAccess(
            id=int(row["id"]),
            name=str(row["name"]),
            description=row["description"],
            membership_role=membership_role,
        )

    def create_knowledge_base(
        self,
        principal: Principal,
        *,
        name: str,
        description: str | None,
    ) -> dict:
        clean_name = name.strip()
        if not clean_name or len(clean_name) > 120:
            raise ValueError("知识库名称长度必须为 1 到 120 个字符。")
        clean_description = (description or "").strip() or None
        if clean_description and len(clean_description) > 500:
            raise ValueError("知识库说明不能超过 500 个字符。")
        with self._engine.begin() as connection:
            result = connection.execute(
                text(
                    """
                    INSERT INTO knowledge_bases (name, description, owner_user_id)
                    VALUES (:name, :description, :owner_user_id)
                    """
                ),
                {
                    "name": clean_name,
                    "description": clean_description,
                    "owner_user_id": principal.id,
                },
            )
            knowledge_base_id = int(result.lastrowid)
            connection.execute(
                text(
                    """
                    INSERT INTO knowledge_base_members (
                        knowledge_base_id, user_id, membership_role
                    ) VALUES (:knowledge_base_id, :user_id, 'owner')
                    """
                ),
                {"knowledge_base_id": knowledge_base_id, "user_id": principal.id},
            )
        return {
            "id": knowledge_base_id,
            "name": clean_name,
            "description": clean_description,
            "owner_user_id": principal.id,
            "membership_role": "owner",
        }

    def create_user(
        self,
        principal: Principal,
        *,
        username: str,
        display_name: str,
        platform_role: str = "member",
    ) -> dict:
        if principal.platform_role != "admin":
            raise AuthorizationError("只有平台管理员可以创建用户。")
        clean_username = username.strip().lower()
        clean_display_name = display_name.strip()
        if not clean_username or len(clean_username) > 100:
            raise ValueError("用户名长度必须为 1 到 100 个字符。")
        if not clean_display_name or len(clean_display_name) > 100:
            raise ValueError("显示名称长度必须为 1 到 100 个字符。")
        if platform_role not in {"admin", "member"}:
            raise ValueError("平台角色必须是 admin 或 member。")
        api_key = secrets.token_urlsafe(32)
        with self._engine.begin() as connection:
            result = connection.execute(
                text(
                    """
                    INSERT INTO users (
                        username, display_name, platform_role, api_key_hash
                    ) VALUES (
                        :username, :display_name, :platform_role, :api_key_hash
                    )
                    """
                ),
                {
                    "username": clean_username,
                    "display_name": clean_display_name,
                    "platform_role": platform_role,
                    "api_key_hash": self._hash_key(api_key),
                },
            )
        return {
            "id": int(result.lastrowid),
            "username": clean_username,
            "display_name": clean_display_name,
            "platform_role": platform_role,
            "api_key": api_key,
        }

    def add_member(
        self,
        principal: Principal,
        knowledge_base_id: int,
        *,
        username: str,
        membership_role: str,
    ) -> dict:
        self.require(principal, knowledge_base_id, "manage")
        if membership_role not in self._ROLE_CAPABILITIES:
            raise ValueError("成员角色必须是 owner、editor 或 viewer。")
        with self._engine.begin() as connection:
            user = connection.execute(
                text("SELECT id, username, display_name FROM users WHERE username = :username"),
                {"username": username.strip().lower()},
            ).mappings().first()
            if user is None:
                raise ValueError("没有找到该用户。")
            parameters = {
                "knowledge_base_id": knowledge_base_id,
                "user_id": user["id"],
                "membership_role": membership_role,
            }
            membership_exists = connection.execute(
                text(
                    """
                    SELECT 1 FROM knowledge_base_members
                    WHERE knowledge_base_id = :knowledge_base_id
                      AND user_id = :user_id
                    """
                ),
                parameters,
            ).scalar_one_or_none()
            if membership_exists is None:
                connection.execute(
                    text(
                        """
                        INSERT INTO knowledge_base_members (
                            knowledge_base_id, user_id, membership_role
                        ) VALUES (
                            :knowledge_base_id, :user_id, :membership_role
                        )
                        """
                    ),
                    parameters,
                )
            else:
                connection.execute(
                    text(
                        """
                        UPDATE knowledge_base_members
                        SET membership_role = :membership_role
                        WHERE knowledge_base_id = :knowledge_base_id
                          AND user_id = :user_id
                        """
                    ),
                    parameters,
                )
        return {
            "knowledge_base_id": knowledge_base_id,
            "user_id": int(user["id"]),
            "username": user["username"],
            "display_name": user["display_name"],
            "membership_role": membership_role,
        }

    def list_members(
        self,
        principal: Principal,
        knowledge_base_id: int,
    ) -> list[dict]:
        self.require(principal, knowledge_base_id, "manage")
        with self._engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT u.id AS user_id, u.username, u.display_name,
                           u.platform_role, m.membership_role, m.created_at
                    FROM knowledge_base_members m
                    JOIN users u ON u.id = m.user_id
                    WHERE m.knowledge_base_id = :knowledge_base_id
                    ORDER BY m.created_at, u.id
                    """
                ),
                {"knowledge_base_id": knowledge_base_id},
            ).mappings().all()
        return [dict(row) for row in rows]

    def _local_admin(self) -> Principal:
        with self._engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT id, username, display_name, platform_role
                    FROM users WHERE username = 'local-admin' AND active = TRUE
                    """
                )
            ).mappings().one()
        return Principal(
            id=int(row["id"]),
            username=str(row["username"]),
            display_name=str(row["display_name"]),
            platform_role=str(row["platform_role"]),
        )

    @staticmethod
    def _hash_key(api_key: str) -> str:
        return hashlib.sha256(api_key.encode("utf-8")).hexdigest()
