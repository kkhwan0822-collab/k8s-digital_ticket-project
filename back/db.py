import os
import time
import mysql.connector
from mysql.connector import pooling

DB_HOST = os.getenv("DB_HOST", "mysql-master")
DB_PORT = int(os.getenv("DB_PORT", "3306"))
DB_USER = os.getenv("DB_USER", "root")
DB_PASS = os.getenv("DB_PASS", "<DB_PASSWORD>")
DB_NAME = os.getenv("DB_NAME", "mydb")
POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "5"))

_pool = None


def _create_pool():
    """Connection Pool 생성."""
    return pooling.MySQLConnectionPool(
        pool_name="megazone_pool",
        pool_size=POOL_SIZE,
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASS,
        database=DB_NAME,
        charset="utf8mb4",
    )


def get_db():
    """
    Pool 에서 커넥션 하나를 꺼내 반환.
    사용 후 conn.close() 호출하면 Pool 에 반납됨 (실제 종료 X).
    """
    global _pool
    if _pool is None:
        _pool = _create_pool()
    return _pool.get_connection()


def init_db(retries: int = 10, delay: int = 5):
    """
    파드 기동 시 DB 연결 확인 + 테이블 생성.

    k8s 환경에서 FastAPI 가 MySQL 보다 먼저 뜨는 경우를 대비해
    retries 횟수만큼 재시도. 전부 실패하면 RuntimeError 를 올려서
    파드가 재시작(CrashLoop → Restart)되도록 유도.

    retries: 재시도 횟수 (기본 10회)
    delay:   재시도 간격 초 (기본 5초) → 최대 50초 대기
    """
    global _pool

    # ── 1. DB 연결 될 때까지 재시도 ──────────────────────────
    for attempt in range(1, retries + 1):
        try:
            print(f"[DB] 연결 시도 {attempt}/{retries} → {DB_HOST}:{DB_PORT}/{DB_NAME}")
            _pool = _create_pool()
            conn = get_db()
            conn.close()
            print("[DB] 연결 성공!")
            break
        except Exception as e:
            print(f"[DB] 연결 실패: {e}")
            if attempt == retries:
                raise RuntimeError(
                    f"[DB] {retries}회 재시도 후에도 MySQL 연결 실패. 파드를 재시작합니다."
                )
            print(f"[DB] {delay}초 후 재시도...")
            time.sleep(delay)

    # ── 2. 테이블 생성 (init.sql 과 동일한 구조) ──────────────
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INT AUTO_INCREMENT PRIMARY KEY,
            username VARCHAR(100) UNIQUE NOT NULL,
            password VARCHAR(255) DEFAULT NULL,
            role ENUM('USER','ADMIN') DEFAULT 'USER',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS menus (
            menu_id INT AUTO_INCREMENT PRIMARY KEY,
            menu_name VARCHAR(255) NOT NULL,
            price INT NOT NULL,
            stock_quantity INT DEFAULT 100,
            image_url VARCHAR(255),
            meal_type ENUM('BREAKFAST','LUNCH','DINNER') NOT NULL,
            is_active BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS tickets (
            ticket_id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            menu_id INT NOT NULL,
            status ENUM('UNUSED','USED') DEFAULT 'UNUSED',
            qr_code_data VARCHAR(255) UNIQUE,
            purchased_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            used_at TIMESTAMP NULL,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
            FOREIGN KEY (menu_id) REFERENCES menus(menu_id) ON DELETE CASCADE
        )
    """)

    # 관리자 계정 없으면 생성
    cur.execute("""
        INSERT IGNORE INTO users (username, password, role)
        VALUES ('admin', '<ADMIN_PASSWORD>', 'ADMIN')
    """)

    conn.commit()
    cur.close()
    conn.close()
    print("[DB] 테이블 초기화 완료.")
