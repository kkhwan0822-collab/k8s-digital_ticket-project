import os
import uuid as uuid_lib

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from db import init_db, get_db
from data import router as data_router
from menu import router as menu_router
from auth import router as auth_router

app = FastAPI(title="Megazone Cafeteria API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = os.getenv("STATIC_DIR", "/app/static")
os.makedirs(f"{STATIC_DIR}/uploads", exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

app.include_router(data_router)
app.include_router(menu_router)
app.include_router(auth_router)


@app.on_event("startup")
def startup():
    try:
        init_db()
    except Exception as e:
        print(f"[WARN] DB init skipped: {e}")


@app.get("/api/init-session")
async def init_session(request: Request, response: Response):
    uid = request.cookies.get("user_uuid")

    # 쿠키가 없는 신규 방문자만 여기서 딱 한 번 처리!
    if not uid:
        new_uuid = str(uuid_lib.uuid4())
        try:
            conn = get_db()
            cur = conn.cursor()
            cur.execute(
                "INSERT IGNORE INTO users (username, role) VALUES (%s, 'USER')",
                (new_uuid,),
            )
            conn.commit()
            cur.close()
            conn.close()

            # Redis 온라인 등록
            from redis_helper import get_redis
            r = get_redis()
            r.setex(f"online:{new_uuid}", 1800, "1")

            # 쿠키 발급
            response.set_cookie(
                key="user_uuid",
                value=new_uuid,
                max_age=60 * 60 * 24 * 7,
                httponly=True,
                samesite="lax",
            )
            return {"status": "new", "uuid": new_uuid}
        except Exception as e:
            return {"status": "error", "msg": str(e)}

    return {"status": "ok", "uuid": uid}


# NOTE: 아래 미들웨어 방식은 초기 시도였으나, init-session 엔드포인트 방식으로
# 대체되어 현재는 비활성화된 상태로 남겨둠 (원본 코드 주석 그대로 보존).
#
# @app.middleware("http")
# async def ensure_uuid_cookie(request: Request, call_next):
#     # 1. 예외 경로 처리 (가장 먼저 수행해서 부하 감소)
#     path = request.url.path
#     if path.startswith(("/api/", "/static", "/admin", "/favicon.ico")):
#         return await call_next(request)
#
#     uid = request.cookies.get("user_uuid")
#     new_uuid = None
#
#     # 2. 쿠키가 없는 경우 미리 생성 및 DB 등록
#     if not uid:
#         new_uuid = str(uuid_lib.uuid4())
#         uid = new_uuid  # 아래 Redis 갱신 로직을 위해 할당
#         try:
#             conn = get_db()
#             cur = conn.cursor()
#             cur.execute(
#                 "INSERT IGNORE INTO users (username, password, role) VALUES (%s, NULL, 'USER')",
#                 (new_uuid,),
#             )
#             conn.commit()
#             cur.close()
#             conn.close()
#         except Exception as e:
#             print(f"[WARN] user insert failed: {e}")
#
#     # 3. Redis 온라인 상태 갱신 (신규/기존 공통)
#     try:
#         from redis_helper import get_redis
#         r = get_redis()
#         r.setex(f"online:{uid}", 1800, "1")
#     except Exception as e:
#         print(f"[WARN] redis update failed: {e}")
#
#     # 4. 이제 라우터로 요청 전달
#     response = await call_next(request)
#
#     # 5. 신규 발급된 경우에만 응답에 쿠키 설정
#     if new_uuid:
#         response.set_cookie(
#             key="user_uuid",
#             value=new_uuid,
#             max_age=60 * 60 * 24 * 7,
#             httponly=True,
#             samesite="lax",
#         )
#
#     return response


@app.get("/api/health")
def health():
    return {"status": "ok"}
