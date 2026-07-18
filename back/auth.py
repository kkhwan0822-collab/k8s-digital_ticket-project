"""
auth.py — 관리자 로그인 / 로그아웃

users 테이블의 role='ADMIN' 계정으로만 /admin 접근 허용.
세션 방식: admin_session 쿠키 (Redis session:admin:{username})
"""
import os
from fastapi import APIRouter, Request, Response, HTTPException
from pydantic import BaseModel

from db import get_db
from redis_helper import get_redis

router = APIRouter()

ADMIN_SESSION_TTL = int(os.getenv("ADMIN_SESSION_TTL", "3600"))  # 1시간


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/admin/login")
def admin_login(body: LoginRequest, response: Response):
    """
    관리자 로그인.
    users 테이블에서 role=ADMIN + password 일치 확인.
    성공 시 admin_session 쿠키 발급.
    """
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        "SELECT user_id, username FROM users WHERE username = %s AND password = %s AND role = 'ADMIN'",
        (body.username, body.password),
    )
    admin = cur.fetchone()
    cur.close()
    conn.close()

    if not admin:
        raise HTTPException(status_code=401, detail="아이디 또는 비밀번호가 올바르지 않습니다.")

    # Redis 세션 저장
    r = get_redis()
    session_key = f"session:admin:{body.username}"
    r.setex(session_key, ADMIN_SESSION_TTL, "1")

    response.set_cookie(
        key="admin_session",
        value=body.username,
        max_age=ADMIN_SESSION_TTL,
        httponly=True,
        samesite="lax",
    )
    return {"message": "로그인 성공", "username": admin["username"]}


@router.post("/admin/logout")
def admin_logout(request: Request, response: Response):
    username = request.cookies.get("admin_session")
    if username:
        r = get_redis()
        r.delete(f"session:admin:{username}")
    response.delete_cookie("admin_session")
    return {"message": "로그아웃 되었습니다."}


@router.get("/admin/me")
def admin_me(request: Request):
    """관리자 세션 유효 여부 확인 (프론트 페이지 진입 시 호출)."""
    username = request.cookies.get("admin_session")
    if not username:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")

    r = get_redis()
    if not r.get(f"session:admin:{username}"):
        raise HTTPException(status_code=401, detail="세션이 만료되었습니다.")

    return {"username": username, "role": "ADMIN"}
