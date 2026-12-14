# NGINX 및 Kubernetes 기반 3-Tier 고가용성 디지털 식권 시스템

- **기간**: 2026.03.11 ~ 2026.03.25 (2주) / **형태**: 개인 프로젝트
- 학식 키오스크 줄서기 문제를 해결하려고 사전 결제와 QR 입장이 가능한 디지털 식권 시스템을 VMware 온프레미스 환경에 직접 구축

## 결과 요약

- VMware 가상 서버 9대에 kubeadm으로 앱 클러스터와 DB 클러스터를 나눠 구축
- 주 DB 파드를 직접 삭제해 예비 DB 자동 승격과 HAProxy 대상 전환, 서비스 유지 확인
- 베스천 한 대를 직접 중지해 Keepalived VIP 전환 확인
- 부하 테스트로 FastAPI 파드가 HPA에 따라 2개에서 5개까지 늘어나는 것 확인

## 아키텍처

![전체 아키텍처](./images/architecture.png)

```
사용자 PC → Bastion(Keepalived VIP) → 외부 Nginx → MetalLB(Ingress)
   → Nginx Pod(정적 HTML) / FastAPI Pod(/api, /static)
   → HAProxy(주 DB VM) → MySQL 주 DB / 예비 DB (GTID 복제 + Orchestrator)
```

## 왜 이렇게 설계했는가

- **앱 클러스터와 DB 클러스터 분리**: 앱이 늘어날 때 DB와 같은 클러스터에서 자원을 나눠 쓰지 않도록 kubeadm으로 클러스터를 따로 구축. DB는 ClusterIP로 두어 외부에 노출하지 않음
- **HAProxy로 두 클러스터 연결**: 앱 클러스터의 파드가 DB 클러스터 내부 주소에 직접 닿을 수 없어, 주 DB VM에 HAProxy를 두고 3307 포트로 받은 요청을 MySQL(3306)로 TCP 포워딩
- **GTID 복제와 Orchestrator 자동 승격**: 주 DB 장애를 설정 기준 약 6초 안에 감지해 예비 DB를 자동 승격. 승격 직후 failover.sh가 HAProxy 대상을 새 주 DB로 바꿔 FastAPI는 연결 정보를 바꾸지 않고 요청을 이어감
- **Orchestrator 상태 저장소로 SQLite 사용**: 주 DB와 예비 DB 상태 이력, 복구 기록, 토폴로지를 저장해야 하는데 별도 DB 서버를 두면 그 DB가 다시 MySQL 파드에 의존하는 순환 구조가 됨. 서버와 포트 없이 파일 하나로 동작하는 SQLite로 이 의존성을 피함
- **데이터 저장 이원화**: 주 DB와 이미지 데이터는 NFS를 PV와 PVC로 연결해 파드가 다시 떠도 유지. 예비 DB는 VM 로컬 디스크에 저장하고 매일 새벽 2시 mysqldump로 NFS에 백업
- **HPA 자동 확장**: CPU 사용률 70%를 넘으면 FastAPI 파드를 최소 2개에서 최대 5개까지 자동 확장
- **Keepalived로 베스천 이중화**: 베스천 2대를 VRRP로 이중화해 한 대가 멈춰도 접속이 끊기지 않도록 구성
- **모니터링**: 모니터링 VM에 Prometheus와 Grafana를 두고 node-exporter와 mysqld-exporter로 노드와 DB 지표를 수집해 대시보드로 확인

## 검증

- 주 DB 파드를 직접 삭제 → Orchestrator가 예비 DB를 자동 승격하고 failover.sh가 HAProxy 대상을 변경 → HAProxy(3307)로 접속한 DB가 mysql-slave-0으로 바뀌고 서비스 유지 확인
- 베스천 한 대를 직접 중지 → Keepalived VIP가 다른 베스천으로 넘어가 접속 유지 확인
- 부하 테스트로 FastAPI 파드가 HPA에 따라 늘어나는 것 확인

| CPU 사용률 | 파드 수 |
|---|---|
| 5% | 2 (기본) |
| 69% | 2 |
| 74~89% | 2 → 3 증가 시작 |
| 부하 지속 | 5개까지 증가 |

## 트러블슈팅

### 1) 클러스터 분리 후 MySQL 연결 실패

`Host '172.16.0.12' is not allowed to connect`

앱 클러스터와 DB 클러스터가 분리되어 FastAPI가 DB 클러스터 안의 MySQL에 직접 접근할 수 없었음. → 주 DB VM에 HAProxy를 설치해 MySQL ClusterIP로 포워딩하고, FastAPI 설정은 DB_PORT만 3307로 바꿔 해결

### 2) 승격 후에도 HAProxy가 멈춘 주 DB를 바라보는 문제

Orchestrator가 예비 DB를 승격해도 HAProxy 설정에는 기존 주 DB 주소가 그대로 남아 FastAPI 요청이 멈춘 DB로 감. → 승격 직후 Orchestrator가 failover.sh를 실행해 예비 DB의 읽기 전용을 풀고 HAProxy 대상을 새 주 DB로 바꾼 뒤 재시작하도록 구성

![장애 시 DB 전환 흐름](./images/failover-flow.png)

### 3) Orchestrator가 주 DB와 예비 DB의 복제 관계를 인식하지 못하는 문제

Orchestrator는 report_host 이름으로 DB를 인식하는데, 예비 DB는 주 DB를 IP(MASTER_HOST)로 알고 있어 이름이 달라 매칭 실패. 쿠버네티스 DNS도 FQDN만 알고 있어 짧은 이름을 찾지 못함. → 주 DB와 예비 DB의 my.cnf에 report_host를 짧은 이름(mysql-master-0, mysql-slave-0)으로 지정하고, StatefulSet에 hostAliases를 추가해 파드 안에서도 이름으로 찾도록 구성

### 4) Orchestrator 클라이언트 인증 실패

`Error 1045: Access denied for user 'orc_client_user'`

MySQL 8 기본 인증 방식인 caching_sha2_password를 Orchestrator 클라이언트가 지원하지 않아 접속이 막힘. → Orchestrator 계정의 인증 방식을 mysql_native_password로 바꿔 해결

## 한계와 개선 방향

- 승격된 예비 DB마저 장애가 나면 대응할 후속 DB가 없음 → 예비 DB 다중화 필요
- HAProxy가 주 DB VM 한 대에만 있어 단일 장애 지점 → Keepalived로 HAProxy 이중화 필요
- 원래 주 DB의 복귀는 자동화하면 오류 위험이 커서 수동 절차(CHANGE MASTER TO로 재동기화)로 둠

## 폴더 구조

```
.
├── README.md
├── images/                       # README 이미지
├── back/                         # FastAPI 백엔드
│   ├── main.py                   # 앱 진입점, 세션 초기화
│   ├── data.py                   # 메뉴 조회, 구매, QR, 마이페이지, 관리자 통계 API
│   ├── db.py                     # MySQL Connection Pool, 테이블 초기화
│   ├── menu.py                   # 관리자 메뉴 CRUD, 이미지 업로드
│   ├── auth.py                   # 관리자 로그인, 로그아웃
│   └── requirements.txt
├── front/                        # 정적 프론트엔드
│   ├── Dockerfile
│   ├── html/
│   │   ├── main.html             # 메인 페이지 (메뉴 목록)
│   │   ├── pay.html              # 결제 페이지
│   │   ├── my.html               # 마이페이지 (QR 확인)
│   │   └── admin.html            # 관리자 페이지
│   └── nginx/
│       └── default.conf
├── mysql/
│   ├── config/
│   │   ├── my.cnf                # 주 DB용 (report_host=mysql-master-0)
│   │   └── my-slave.cnf          # 예비 DB용 (report_host=mysql-slave-0)
│   ├── init/
│   │   └── init.sql              # 최초 스키마 초기화
│   ├── haproxy/
│   │   └── haproxy.cfg           # 앱 클러스터와 DB 클러스터 연결
│   └── orchestrator/
│       ├── orchestrator.conf.json
│       ├── failover.sh           # 승격 후 HAProxy 대상 변경
│       ├── auto-discover.sh      # 토폴로지 자동 등록
│       └── orchestrator.service
├── bastion/
│   ├── keepalived-master.conf
│   ├── keepalived-backup.conf
│   └── external-nginx.conf       # 베스천 → MetalLB External IP 프록시
└── k8s/
    ├── 01-secret.yaml
    ├── fastapi.yaml
    ├── nginx.yaml
    ├── ingress.yaml
    ├── fastapi-hpa.yaml
    ├── mysql-master.yaml         # PV, PVC, Headless Service, StatefulSet
    ├── mysql-slave.yaml
    └── mysql-slave-backup-cronjob.yaml
```
