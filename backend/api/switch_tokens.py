from typing import Annotated

from fastapi import APIRouter, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.api.dependencies import SessionDep
from backend.services import switch_tokens


class PinProtectedRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def protected(request: Request):
            switch_tokens.verify_pin(request.app.state.settings, request.headers.getlist("X-Demo-Switch-Pin"))
            try:
                return await handler(request)
            except RequestValidationError:
                # Revoke requests may contain a raw credential. Never echo rejected input.
                return JSONResponse(status_code=422, content={"detail": "切换令牌参数无效"},
                                    headers={"Cache-Control": "no-store"})

        return protected


router = APIRouter(prefix="/api/demo/switch-tokens", tags=["demo-switch"], route_class=PinProtectedRoute)
pin_header = {"parameters": [{"in": "header", "name": "X-Demo-Switch-Pin", "required": True,
                              "schema": {"type": "string", "format": "password"}}]}


class IssueToken(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    target_user_id: Annotated[str, Field(min_length=1, max_length=20)]
    reason: Annotated[str, Field(min_length=1, max_length=300)]
    ttl_minutes: Annotated[int, Field(strict=True, ge=1, le=60)] | None = None


class RevokeToken(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token_id: Annotated[int, Field(strict=True, ge=1, le=9223372036854775807)] | None = None
    token: Annotated[str, Field(min_length=1, max_length=128)] | None = None

    @model_validator(mode="after")
    def one_identifier(self):
        if (self.token_id is None) == (self.token is None):
            raise ValueError("请提供 token_id 或 token 中的一项")
        return self


@router.post("", status_code=201, openapi_extra=pin_header)
def issue_token(payload: IssueToken, request: Request, response: Response, session: SessionDep):
    response.headers["Cache-Control"] = "no-store"
    ttl = payload.ttl_minutes or request.app.state.settings.demo_switch_ttl_minutes
    return switch_tokens.issue(session, payload.target_user_id, payload.reason, ttl)


@router.post("/revoke", openapi_extra=pin_header)
def revoke_token(payload: RevokeToken, response: Response, session: SessionDep):
    response.headers["Cache-Control"] = "no-store"
    return switch_tokens.revoke(session, payload.token_id, payload.token)
