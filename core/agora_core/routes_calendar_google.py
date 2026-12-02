"""Account management through the authenticated AgoraOne API. OAuth calls back to a separate listener."""
from typing import Annotated

from fastapi import APIRouter, Header, Path
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr, StringConstraints

from .calendar_google_accounts import GoogleAccounts
from .calendar_google_oauth import GoogleLogin
from .calendar_store import CalendarError

_AccountId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
_Owner = Annotated[str, Header(alias="x-agora-owner", pattern=r"^[a-f0-9]{64}$")]


class _Connect(BaseModel):
    accountId: _AccountId | None = None
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    clientId: Annotated[str, StringConstraints(strip_whitespace=True, max_length=250, pattern=r"^[a-zA-Z0-9_-]+\.apps\.googleusercontent\.com$")]
    clientSecret: Annotated[SecretStr, Field(max_length=1024)] | None = None


def google_calendar_router(accounts: GoogleAccounts, login: GoogleLogin) -> APIRouter:
    router = APIRouter(prefix="/calendar/google")

    @router.get("/accounts")
    async def list_accounts(_owner: _Owner):
        return {"accounts": await run_in_threadpool(accounts.list)}

    @router.post("/connect", status_code=202)
    async def start(body: _Connect, owner: _Owner):
        secret = body.clientSecret.get_secret_value().strip() if body.clientSecret else None
        try:
            return await run_in_threadpool(login.start, owner, body.accountId, body.label, body.clientId, secret or None)
        except CalendarError as error:
            return JSONResponse({"error": str(error)}, status_code=409)

    @router.get("/connect/{flow_id}")
    async def flow(flow_id: Annotated[str, Path(pattern=r"^[a-zA-Z0-9_-]{32}$")], owner: _Owner):
        found = await run_in_threadpool(login.state, flow_id, owner)
        return found if found else JSONResponse({"error": "Esa conexión con Google ya no está disponible."}, status_code=404)

    @router.post("/accounts/{account_id}/forget")
    async def forget(account_id: Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")], _owner: _Owner):
        try:
            await run_in_threadpool(login.forget, account_id)
        except CalendarError as error:
            return JSONResponse({"error": str(error)}, status_code=409)
        return {"ok": True}

    return router
