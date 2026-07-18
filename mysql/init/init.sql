CREATE DATABASE IF NOT EXISTS mydb;
USE mydb;

-- 2. 사용자 테이블 (관리자 UUID 포함)
CREATE TABLE IF NOT EXISTS users (
    user_id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(100) UNIQUE NOT NULL, -- 예: 'admin'
    password VARCHAR(255) DEFAULT NULL,
    role ENUM('USER', 'ADMIN') DEFAULT 'USER',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 3. 메뉴 테이블
CREATE TABLE IF NOT EXISTS menus (
    menu_id INT AUTO_INCREMENT PRIMARY KEY,
    menu_name VARCHAR(255) NOT NULL,
    price INT NOT NULL,
    stock_quantity INT DEFAULT 100,       -- (REQ_007)
    image_url VARCHAR(255),               -- NFS 저장 경로 (REQ_008)
    meal_type ENUM('BREAKFAST', 'LUNCH', 'DINNER') NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,       -- (REQ_009)
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

-- 4. 티켓 테이블 (식권 및 QR 데이터)
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,                 -- 사용자 참조
    menu_id INT NOT NULL,                 -- 메뉴 참조
    status ENUM('UNUSED', 'USED') DEFAULT 'UNUSED', -- (REQ_005)
    qr_code_data VARCHAR(255) UNIQUE,     -- QR 코드 데이터 (REQ_004)
    purchased_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    used_at TIMESTAMP NULL,               -- 사용 시간
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
    FOREIGN KEY (menu_id) REFERENCES menus(menu_id) ON DELETE CASCADE
);

-- 5. 초기 관리자 계정 생성 (ID: admin / PW: admin1234)
INSERT INTO users (username, password, role)
VALUES ('admin', 'admin1234', 'ADMIN')
ON DUPLICATE KEY UPDATE username=username;
