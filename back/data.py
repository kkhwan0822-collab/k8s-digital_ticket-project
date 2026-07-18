import uuid
import datetime
import io

import qrcode
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from db import get_db
from redis_helper import (
    get_redis,
    qr_create, qr_get_status, qr_mark_used,
    session_set, online_refresh, online_count,
    ratelimit_check_and_set,
    menu_cache_get, menu_cache_set, menu_cache_invalidate,
)

router = APIRouter()

MEAL_TYPE_MAP = {
    "breakfast": "BREAKFAST",
    "lunch":     "LUNCH",
    "dinner":    "DINNER",
    "BREAKFAST": "BREAKFAST",
    "LUNCH":     "LUNCH",
    "DINNER":    "DINNER",
}

MEAL_LABEL = {
    "BREAKFAST": "조식",
    "LUNCH":     "중식",
    "DINNER":    "석식",
}

PURCHASE_WINDOWS = {
    "BREAKFAST": (7, 11),
    "LUNCH":     (11, 17),
    "DINNER":    (17, 21),
}


# ── 유틸 ──────────────────────────────────────────────────────
def _normalize(raw: str) -> str:
    mt = MEAL_TYPE_MAP.get(raw)
    if not mt:
        raise HTTPException(status_code=400, detail=f"알 수 없는 meal_type: {raw}")
    return mt


def _check_window(mt: str) -> bool:
    w = PURCHASE_WINDOWS.get(mt)
    if not w:
        return False
    h = datetime.datetime.now().hour
    return w[0] <= h < w[1]


def _get_uuid(request: Request) -> str:
    uid = request.cookies.get("user_uuid")
    if not uid:
        raise HTTPException(status_code=401, detail="UUID 쿠키가 없습니다.")
    return uid


def _get_user_id(conn, user_uuid: str) -> int:
    cur = conn.cursor()
    cur.execute("SELECT user_id FROM users WHERE username = %s", (user_uuid,))
    row = cur.fetchone()
    if row:
        cur.close()
        return row[0]
    cur.execute(
        "INSERT IGNORE INTO users (username, password, role) VALUES (%s, NULL, 'USER')",
        (user_uuid,)
    )
    conn.commit()
    cur.execute("SELECT user_id FROM users WHERE username = %s", (user_uuid,))
    user_id = cur.fetchone()[0]
    cur.close()
    return user_id


# ── 모델 ──────────────────────────────────────────────────────
class PurchaseRequest(BaseModel):
    meal_type: str
    menu_id: int


# ── 엔드포인트 ────────────────────────────────────────────────
@router.get("/menus")
def list_menus():
    r = get_redis()
    cached = menu_cache_get(r)
    if cached is not None:
        return cached

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT menu_id, menu_name, price, stock_quantity,
               image_url, meal_type, is_active
        FROM menus
        WHERE is_active = TRUE
        ORDER BY FIELD(meal_type,'BREAKFAST','LUNCH','DINNER'), menu_id
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()

    menu_cache_set(r, rows)
    return rows


@router.get("/purchase/window")
def purchase_window():
    h = datetime.datetime.now().hour
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT meal_type, SUM(stock_quantity) AS total_stock
        FROM menus WHERE is_active = TRUE
        GROUP BY meal_type
    """)
    stock_map = {row["meal_type"]: row["total_stock"] for row in cur.fetchall()}
    cur.close()
    conn.close()

    return [
        {
            "meal_type": mt.lower(),
            "label": MEAL_LABEL[mt],
            "start": s,
            "end": e,
            "available": (s <= h < e) and (int(stock_map.get(mt) or 0) > 0),
            "stock": int(stock_map.get(mt) or 0),
        }
        for mt, (s, e) in PURCHASE_WINDOWS.items()
    ]


@router.post("/purchase")
def purchase(body: PurchaseRequest, request: Request):
    user_uuid = _get_uuid(request)
    mt = _normalize(body.meal_type)
    r = get_redis()

    # 1. 시간대 검증
    if not _check_window(mt):
        s, e = PURCHASE_WINDOWS[mt]
        raise HTTPException(
            status_code=400,
            detail=f"구매 가능 시간이 아닙니다. ({s:02d}:00 ~ {e:02d}:00)"
        )

    # 2. 당일 중복 구매 방지
    if not ratelimit_check_and_set(r, user_uuid, mt):
        raise HTTPException(
            status_code=409,
            detail=f"오늘 {MEAL_LABEL[mt]} 식권은 이미 구매하셨습니다."
        )

    conn = get_db()

    # 3. 메뉴 검증 (FOR UPDATE 로 동시 구매 방어)
    cur = conn.cursor(dictionary=True)
    cur.execute(
        "SELECT * FROM menus WHERE menu_id = %s AND meal_type = %s FOR UPDATE",
        (body.menu_id, mt)
    )
    menu = cur.fetchone()
    cur.close()

    if not menu:
        conn.close()
        raise HTTPException(status_code=404, detail="메뉴를 찾을 수 없습니다.")
    if not menu["is_active"]:
        conn.close()
        raise HTTPException(status_code=400, detail="판매 중지된 메뉴입니다.")
    if menu["stock_quantity"] <= 0:
        conn.close()
        raise HTTPException(status_code=400, detail="품절된 메뉴입니다.")

    user_id = _get_user_id(conn, user_uuid)
    qr_code_data = str(uuid.uuid4())

    # 4. tickets INSERT + 재고 차감
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO tickets (user_id, menu_id, status, qr_code_data) VALUES (%s, %s, 'UNUSED', %s)",
        (user_id, body.menu_id, qr_code_data),
    )
    cur.execute(
        "UPDATE menus SET stock_quantity = stock_quantity - 1 WHERE menu_id = %s",
        (body.menu_id,)
    )
    conn.commit()
    cur.close()
    conn.close()

    # 5. Redis 저장
    qr_create(r, qr_code_data)
    session_set(r, user_uuid, {
        "last_purchase": menu["menu_name"],
        "purchased_at": datetime.datetime.now().isoformat(),
    })
    menu_cache_invalidate(r)

    return {
        "qr_code_data": qr_code_data,
        "menu_name": menu["menu_name"],
        "price": menu["price"],
        "meal_label": MEAL_LABEL[mt],
    }


@router.get("/qr/{qr_code_data}")
def get_qr_image(qr_code_data: str, request: Request):
    r = get_redis()
    status = qr_get_status(r, qr_code_data)

    if status is None:
        raise HTTPException(status_code=404, detail="유효하지 않은 QR 토큰입니다.")
    if status == "USED":
        raise HTTPException(status_code=410, detail="이미 사용된 QR 코드입니다.")

    uid = request.cookies.get("user_uuid")
    if uid:
        online_refresh(r, uid)

    img = qrcode.make(qr_code_data)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")


@router.post("/qr/{qr_code_data}/use")
def use_qr(qr_code_data: str):
    r = get_redis()
    status = qr_get_status(r, qr_code_data)
    if status is None:
        raise HTTPException(status_code=404, detail="유효하지 않은 QR 토큰입니다.")
    if status == "USED":
        raise HTTPException(status_code=410, detail="이미 사용된 QR 코드입니다.")

    qr_mark_used(r, qr_code_data)

    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "UPDATE tickets SET status='USED', used_at=NOW() WHERE qr_code_data=%s",
        (qr_code_data,)
    )
    conn.commit()
    cur.close()
    conn.close()

    return {"message": "사용 완료 처리되었습니다."}


@router.get("/my/tickets")
def my_tickets(request: Request):
    user_uuid = _get_uuid(request)
    r = get_redis()
    online_refresh(r, user_uuid)

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    # NOTE: DATE_FORMAT의 포맷 문자열(%Y.%m.%d %H:%i)을 SQL에 그대로 박아 넣으면
    # mysql-connector가 %를 파라미터 자리표시자로 오인해 깨지는 문제가 있었음.
    # 포맷 문자열도 파라미터로 바인딩해 해결.
    cur.execute(
        """
        SELECT t.ticket_id, t.qr_code_data, t.status,
               DATE_FORMAT(t.purchased_at, %s) AS purchased_at,
               DATE_FORMAT(t.used_at, %s) AS used_at,
               m.menu_name, m.price, m.meal_type, m.image_url
        FROM tickets t
        JOIN menus m ON t.menu_id = m.menu_id
        JOIN users u ON t.user_id = u.user_id
        WHERE u.username = %s
        ORDER BY t.purchased_at DESC
        """,
        ('%Y.%m.%d %H:%i', '%Y.%m.%d %H:%i', user_uuid),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


@router.get("/admin/stats")
def admin_stats():
    r = get_redis()
    conn = get_db()
    cur = conn.cursor()

    # 1. 오늘 구매 건수 조회
    cur.execute("SELECT COUNT(*) FROM tickets WHERE DATE(purchased_at)=CURDATE()")
    today = cur.fetchone()[0]

    # 2. 미사용 식권 조회
    cur.execute("SELECT COUNT(*) FROM tickets WHERE status='UNUSED'")
    unused = cur.fetchone()[0]

    cur.close()
    conn.close()

    # 3. 결과를 딕셔너리 형태로 반환
    return {
        "today_purchases": today,
        "unused_tickets": unused,
    }
