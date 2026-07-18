import os
import json
import datetime
from typing import Optional

import redis as _redis

REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
QR_TTL = int(os.getenv("QR_TTL", "86400"))
SESSION_TTL = int(os.getenv("SESSION_TTL", "604800"))
ONLINE_TTL = int(os.getenv("ONLINE_TTL", "1800"))
MENU_CACHE_TTL = int(os.getenv("MENU_CACHE_TTL", "600"))


def get_redis() -> _redis.Redis:
    return _redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)


# ── QR ────────────────────────────────────────────────────────
def qr_create(r, qr_code_data: str):
    r.setex(f"qr:{qr_code_data}", QR_TTL, "UNUSED")


def qr_get_status(r, qr_code_data: str) -> Optional[str]:
    return r.get(f"qr:{qr_code_data}")


def qr_mark_used(r, qr_code_data: str):
    r.setex(f"qr:{qr_code_data}", QR_TTL, "USED")


# ── 세션 / 접속 상태 ──────────────────────────────────────────
def session_set(r, user_uuid: str, data: dict):
    r.setex(f"session:{user_uuid}", SESSION_TTL, json.dumps(data, ensure_ascii=False))
    r.setex(f"online:{user_uuid}", ONLINE_TTL, "1")


def online_refresh(r, user_uuid: str):
    r.expire(f"online:{user_uuid}", ONLINE_TTL)


def online_count(r) -> int:
    return len(r.keys("online:*"))


# ── 당일 중복 구매 방지 ────────────────────────────────────────
def ratelimit_check_and_set(r, user_uuid: str, meal_type: str) -> bool:
    """True = 구매 가능 / False = 오늘 이미 구매함"""
    key = f"ratelimit:{user_uuid}:{meal_type}"
    if r.get(key) is not None:
        return False
    now = datetime.datetime.now()
    midnight = (now + datetime.timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    r.set(key, "1", ex=int((midnight - now).total_seconds()), nx=True)
    return True


# ── 메뉴 캐시 ──────────────────────────────────────────────────
def menu_cache_get(r) -> Optional[list]:
    raw = r.get("menu:cache")
    return json.loads(raw) if raw else None


def menu_cache_set(r, menus: list):
    r.setex("menu:cache", MENU_CACHE_TTL, json.dumps(menus, ensure_ascii=False, default=str))


def menu_cache_invalidate(r):
    r.delete("menu:cache")
