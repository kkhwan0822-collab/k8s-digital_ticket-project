import os
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from db import get_db
from redis_helper import get_redis, menu_cache_invalidate

router = APIRouter()

UPLOAD_DIR = Path(os.getenv("STATIC_DIR", "/app/static")) / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


# ── 모델 ──────────────────────────────────────────────────────
class MenuCreate(BaseModel):
    meal_type: str
    menu_name: str
    price: int
    stock_quantity: int = 100
    image_url: Optional[str] = None


class MenuUpdate(BaseModel):
    menu_name: Optional[str] = None
    price: Optional[int] = None
    stock_quantity: Optional[int] = None
    image_url: Optional[str] = None
    is_active: Optional[bool] = None


class StockUpdate(BaseModel):
    stock_quantity: int


# ── 엔드포인트 ────────────────────────────────────────────────
@router.get("/admin/menus")
def admin_list_menus():
    """관리자용 전체 메뉴 (비활성 포함)."""
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT menu_id, menu_name, price, stock_quantity,
               image_url, meal_type, is_active
        FROM menus
        ORDER BY FIELD(meal_type,'BREAKFAST','LUNCH','DINNER'), menu_id
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


@router.post("/admin/menus")
def create_menu(body: MenuCreate):
    mt = body.meal_type.upper()
    if mt not in {"BREAKFAST", "LUNCH", "DINNER"}:
        raise HTTPException(status_code=400, detail="meal_type 은 BREAKFAST/LUNCH/DINNER")

    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO menus (meal_type,menu_name,price,stock_quantity,image_url) VALUES (%s,%s,%s,%s,%s)",
        (mt, body.menu_name, body.price, body.stock_quantity, body.image_url),
    )
    conn.commit()
    new_id = cur.lastrowid
    cur.close()
    conn.close()

    menu_cache_invalidate(get_redis())
    return {"menu_id": new_id, "message": "메뉴가 추가되었습니다."}


@router.put("/admin/menus/{menu_id}")
def update_menu(menu_id: int, body: MenuUpdate):
    fields, values = [], []
    if body.menu_name is not None:
        fields.append("menu_name=%s")
        values.append(body.menu_name)
    if body.price is not None:
        fields.append("price=%s")
        values.append(body.price)
    if body.stock_quantity is not None:
        fields.append("stock_quantity=%s")
        values.append(body.stock_quantity)
    if body.image_url is not None:
        fields.append("image_url=%s")
        values.append(body.image_url)
    if body.is_active is not None:
        fields.append("is_active=%s")
        values.append(body.is_active)
    if not fields:
        raise HTTPException(status_code=400, detail="수정할 항목이 없습니다.")

    values.append(menu_id)
    conn = get_db()
    cur = conn.cursor()
    cur.execute(f"UPDATE menus SET {', '.join(fields)} WHERE menu_id=%s", values)
    conn.commit()
    cur.close()
    conn.close()

    menu_cache_invalidate(get_redis())
    return {"message": "메뉴가 수정되었습니다."}


@router.delete("/admin/menus/{menu_id}")
def delete_menu(menu_id: int):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM menus WHERE menu_id=%s", (menu_id,))
    conn.commit()
    cur.close()
    conn.close()

    menu_cache_invalidate(get_redis())
    return {"message": "메뉴가 삭제되었습니다."}


@router.patch("/admin/menus/{menu_id}/toggle")
def toggle_active(menu_id: int):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("UPDATE menus SET is_active=NOT is_active WHERE menu_id=%s", (menu_id,))
    conn.commit()
    cur.execute("SELECT is_active FROM menus WHERE menu_id=%s", (menu_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()

    menu_cache_invalidate(get_redis())
    new_state = bool(row[0]) if row else False
    return {"is_active": new_state, "message": "판매중" if new_state else "판매 중지됨"}


@router.patch("/admin/menus/{menu_id}/stock")
def update_stock(menu_id: int, body: StockUpdate):
    if body.stock_quantity < 0:
        raise HTTPException(status_code=400, detail="재고는 0 이상이어야 합니다.")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("UPDATE menus SET stock_quantity=%s WHERE menu_id=%s", (body.stock_quantity, menu_id))
    conn.commit()
    cur.close()
    conn.close()

    menu_cache_invalidate(get_redis())
    return {"message": f"재고가 {body.stock_quantity}개로 변경되었습니다."}


@router.post("/admin/upload")
async def upload_image(file: UploadFile = File(...)):
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(status_code=400, detail=f"허용 형식: {', '.join(ALLOWED_EXT)}")
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="파일 크기는 5MB 이하")
    filename = f"{uuid.uuid4()}{ext}"
    (UPLOAD_DIR / filename).write_bytes(content)
    return {"url": f"/static/uploads/{filename}"}
