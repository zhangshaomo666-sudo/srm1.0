from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.rbac import Actor
from backend.models import User


def get_session(request: Request):
    with request.app.state.session_factory() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


SessionDep = Annotated[Session, Depends(get_session, scope="function")]


def get_actor(
    request: Request, session: SessionDep,
    user_id: Annotated[str | None, Header(alias="X-User-Id")] = None,
    source: Annotated[str | None, Header(alias="X-Client-Source")] = None,
):
    if not request.app.state.settings.demo_auth_enabled:
        raise HTTPException(401, "演示身份认证未启用")
    if not user_id or not user_id.strip():
        raise HTTPException(401, "请提供 X-User-Id")
    if source not in {"web", "ai_skill"}:
        raise HTTPException(422, "X-Client-Source 必须为 web 或 ai_skill")
    identity = user_id.strip()
    if len(identity) > 30:
        raise HTTPException(401, "无效或已停用的员工身份")
    if identity.isascii() and identity.isdigit() and not (0 < int(identity) <= 9223372036854775807):
        raise HTTPException(401, "无效或已停用的员工身份")
    user = session.get(User, int(identity)) if identity.isascii() and identity.isdigit() else session.scalar(
        select(User).where(User.employee_code == identity)
    )
    if user is None or not user.is_active:
        raise HTTPException(401, "无效或已停用的员工身份")
    return Actor(user, source)


ActorDep = Annotated[Actor, Depends(get_actor)]
