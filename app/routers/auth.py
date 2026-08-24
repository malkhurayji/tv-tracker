from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from app import auth

router = APIRouter(prefix="/api/auth", tags=["auth"])


class PinBody(BaseModel):
    pin: str


@router.get("/status")
def status():
    return {"pin_set": auth.is_pin_set()}


@router.post("/setup")
def setup(body: PinBody, response: Response):
    if auth.is_pin_set():
        raise HTTPException(409, "PIN already set -- use /login instead")
    if len(body.pin) < 4:
        raise HTTPException(400, "PIN must be at least 4 characters")
    auth.set_pin(body.pin)
    token = auth.create_session_token()
    response.set_cookie(
        auth.SESSION_COOKIE_NAME, token, max_age=auth.SESSION_MAX_AGE_SECONDS,
        httponly=True, samesite="lax",
    )
    return {"ok": True}


@router.post("/login")
def login(body: PinBody, response: Response):
    if not auth.is_pin_set():
        raise HTTPException(400, "no PIN set yet -- use /setup")
    if not auth.verify_pin(body.pin):
        raise HTTPException(401, "incorrect PIN")
    token = auth.create_session_token()
    response.set_cookie(
        auth.SESSION_COOKIE_NAME, token, max_age=auth.SESSION_MAX_AGE_SECONDS,
        httponly=True, samesite="lax",
    )
    return {"ok": True}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(auth.SESSION_COOKIE_NAME)
    return {"ok": True}
