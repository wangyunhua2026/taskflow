"""用户服务：用户注册、查询与「指派人」合法性校验。"""

from __future__ import annotations

from ..domain.errors import ConflictError, NotFoundError, ValidationError
from ..domain.enums import Role
from ..domain.models import User
from ..repository.base import InMemoryRepository
from ..utils.ids import new_id

__all__ = ["UserService"]


class UserService:
    """用户相关用例。"""

    def __init__(self, users: InMemoryRepository[User]) -> None:
        """注入用户仓储。

        Args:
            users: 用户仓储实现（内存或 JSON 文件）。
        """
        self._users = users

    def create_user(self, *, name: str, email: str, role: Role | str = Role.MEMBER) -> User:
        """注册用户。

        Args:
            name: 用户名，去空格后不能为空。
            email: 邮箱，统一小写存储，必须包含 ``@`` 且全局唯一。
            role: 角色，默认 ``member``。

        Returns:
            新建的用户实体。

        Raises:
            ValidationError: 用户名/邮箱格式不合法。
            ConflictError: 邮箱已被占用。
        """
        clean_name = str(name or "").strip()
        clean_email = str(email or "").strip().lower()
        if not clean_name:
            raise ValidationError("用户名不能为空", field="name")
        if "@" not in clean_email:
            raise ValidationError("邮箱格式不合法", field="email")
        if any(user.email == clean_email for user in self._users.all()):
            raise ConflictError("邮箱已被占用", email=clean_email)

        user = User(id=new_id("usr"), name=clean_name, email=clean_email, role=Role.parse(role))
        return self._users.add(user)

    def get_user(self, user_id: str) -> User:
        """按 ID 取用户。

        Raises:
            NotFoundError: 用户不存在。
        """
        return self._users.get(user_id)

    def find_user(self, user_id: str | None) -> User | None:
        """按 ID 取用户，不存在时返回 ``None``。"""
        if not user_id:
            return None
        return self._users.find(user_id)

    def list_users(self) -> list[User]:
        """按创建时间升序列出全部用户。"""
        return sorted(self._users.all(), key=lambda user: user.created_at)

    def require_user(self, user_id: str, *, field: str = "assignee_id") -> User:
        """断言用户存在，不存在时抛「入参非法」而非 404。

        用于「指派人 / 评论作者」这类外键场景：错误源头在请求参数，
        因此返回 400 更符合调用方预期。
        """
        try:
            return self._users.get(user_id)
        except NotFoundError as exc:
            raise ValidationError(f"用户不存在: {user_id}", field=field) from exc
