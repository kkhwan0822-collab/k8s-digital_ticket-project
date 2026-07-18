# NGINX 및 Kubernetes 기반 3-Tier 고가용성 디지털 식권 시스템

- **기간**: 2026.03.11 ~ 2026.03.25 (2주) / **형태**: 개인 프로젝트
- **담당**: Kubernetes 클러스터 구축 및 운영, CI/CD 파이프라인 구성
- 학식 키오스크 줄서기 문제를 해결하기 위해, 사전 결제 + QR 입장이 가능한 디지털 식권 시스템을 VMware 온프레미스 환경에 직접 구축

## 전체 흐름

```
사용자 PC → Bastion(Keepalived VIP) → 외부 Nginx → MetalLB(Ingress)
   → Nginx Pod(정적 HTML) / FastAPI Pod(/api,/static)
   → HAProxy(VM) → MySQL Master/Slave(GTID+Orchestrator), Redis
```

## 왜 이렇게 설계했는가

- **GTID 복제 + Orchestrator 자동 Failover**: Master 장애를 약 6초 내 감지해 Slave를 자동 승격시키고, 승격 성공 시 `failover.sh`가 HAProxy 설정을 새 Master로 갱신해 FastAPI는 연결 정보 변경 없이 트래픽을 이어가도록 설계.
- **Orchestrator 상태 저장소로 SQLite 사용**: master/slave 상태 이력, 복구 기록, 토폴로지 구조를 저장해야 하는데, 별도 DB 서버를 두면 그 DB가 다시 mysql-pod에 의존하는 순환 구조가 됨. SQLite는 서버·포트 없이 파일 하나로 끝나서 이 의존성 문제를 피할 수 있어 채택.
- **HAProxy로 이종 클러스터 네트워크 브릿지**: Kubernetes 클러스터와 MySQL/Redis가 설치된 VM 클러스터가 네트워크상 분리되어 있어 파드에서 직접 접근이 불가능했음. MySQL Master VM에 HAProxy를 두고 MySQL(3307→3306), Redis(6380→6379)를 포트로 구분해 TCP 모드로 포워딩.
- **HPA 기반 오토스케일링**: CPU 사용률 70% 기준 FastAPI 파드 최소 2개~최대 5개 자동 확장. 부하 테스트(`busybox`로 `/api/health` 무한 호출)로 실제 2→5개 스케일아웃 확인.
- **NFS 직접 마운트 + 별도 디스크 이원화**: MySQL Master·이미지 데이터는 NFS PV/PVC로 직접 마운트해 파드 재생성에도 유지. Slave·Redis는 VMware 디스크를 별도로 붙여 저장하고, Slave는 새벽 2시 mysqldump, Redis는 1시간마다 디렉토리째 NFS 백업.
- **Redis 캐싱 + 동시성 제어**: 메뉴 조회는 Redis 캐시 우선, 구매 시점엔 Redis로 중복 구매를 막고 MySQL `FOR UPDATE`로 재고 차감 동시성 보장. 일회용 QR 토큰은 FastAPI가 생성해 MySQL에 저장 + Redis에 TTL로 이중 관리.
- **Keepalived VRRP 기반 Bastion 이중화**: Bastion 2대를 VRRP로 이중화해 한 대가 죽어도 접근이 끊기지 않도록 구성. 외부 접속용 VIP(`10.0.0.100`)와 내부 노드 게이트웨이용 VIP(`172.16.0.100`)를 분리해 각각 독립적인 `vrrp_instance`로 관리.

## 트러블슈팅

**1) MySQL 연결 실패** — `Host '172.16.0.12' is not allowed to connect`
k8s 클러스터와 MySQL이 설치된 VM 클러스터가 네트워크상 분리돼 있고, VM MySQL이 외부 접속 권한이 없었음. → mysql-master VM에 HAProxy를 설치해 ClusterIP로 포워딩(`DB_HOST` 유지, `DB_PORT`만 3307로 변경)해 해결.

**2) Redis 연결 실패** — `Error 111 connecting to ...6379. Connection refused`
Redis도 MySQL과 같은 클러스터 안에 있어 외부 접근이 막혀 있었음. → HAProxy에 Redis 포워딩을 추가(`REDIS_PORT`를 6380으로 매핑)해 해결.

**3) 이미지 업로드 후 미노출**
관리자가 이미지를 업로드해도 메인 화면에 안 보임. Ingress에 `/static/` 경로가 없어 Nginx 파드가 HTML만 반환하고 있었음. → Ingress에 `/static` 경로를 추가해 FastAPI로 라우팅하도록 수정.

**4) Orchestrator가 Slave를 찾지 못함** — pod 이름과 report_host 불일치
Orchestrator는 MySQL의 `report_host` 값으로 인스턴스를 식별하는데(`mysql-master-0`), Slave가 알고 있는 `MASTER_HOST`는 ClusterIP(`10.104.206.65`)라 이름이 달라 매칭이 안 됐음. → StatefulSet에 `hostAliases`를 추가해 파드 내부에서도 `mysql-master-0` / `mysql-slave-0`이라는 이름으로 서로를 인식하게 하고, VM(Orchestrator)의 `/etc/hosts`에도 같은 이름을 등록해 해결.

**5) Orchestrator 클라이언트 인증 실패** — `Error 1045: Access denied for user 'orc_client_user'`
MySQL 8 기본 인증 방식인 `caching_sha2_password`는 보안은 좋지만 Orchestrator 클라이언트가 이 방식을 지원하지 않아 접속 자체가 막힘. → 대부분의 MySQL 클라이언트 도구가 지원하는 `mysql_native_password`로 인증 방식을 변경해 해결.

**6) Master 장애 시 수동 대응 체계 미비**
Orchestrator가 Slave를 자동 승격시키긴 하지만, 승격된 Slave마저 장애가 나면 대응할 후속 Slave가 없는 구조. → 원본 Master가 복구되면 재동기화(`CHANGE MASTER TO`)하는 수동 복구 절차를 마련해 최소한의 롤백 경로 확보.
**한계**: 향후 Slave를 다중화해 승격된 노드가 재차 장애가 나도 대응 가능하도록 개선 예정.

## 검증 — HPA 부하 테스트

`kubectl run load-test --image=busybox`로 `/api/health`를 무한 호출해 CPU 부하를 유발한 뒤 HPA 동작을 확인.

| CPU 사용률 | 파드 수 |
|---|---|
| 5% | 2 (기본) |
| 69% | 2 |
| 74~89% | 2 → 3으로 증가 시작 |
| 최종 | 2 ~ 5개 사이에서 자동 조절 확인 |

## 폴더 구조

```
.
├── README.md
├── back/                       # FastAPI 백엔드
│   ├── main.py                 # 앱 진입점, 세션 초기화
│   ├── data.py                 # 메뉴조회/구매/QR/마이페이지/관리자통계 API
│   ├── db.py                   # MySQL Connection Pool + 테이블 초기화
│   ├── menu.py                 # 관리자 메뉴 CRUD + 이미지 업로드
│   ├── redis_helper.py         # QR/세션/중복구매방지/캐시
│   ├── auth.py                 # 관리자 로그인/로그아웃
│   ├── Dockerfile
│   └── requirements.txt
├── front/                       # 정적 프론트엔드
│   ├── Dockerfile               # (참고: PDF에 텍스트로 없어 재구성한 버전)
│   ├── html/
│   │   ├── main.html            # 메인 페이지 (메뉴 목록)
│   │   ├── pay.html             # 결제 페이지
│   │   ├── my.html               # 마이페이지 (QR 확인)
│   │   └── admin.html            # 관리자 페이지
│   └── nginx/
│       └── default.conf
├── mysql/
│   ├── config/
│   │   ├── my.cnf                # Master용 (report_host=mysql-master-0)
│   │   └── my-slave.cnf          # Slave용 (report_host=mysql-slave-0)
│   ├── init/
│   │   └── init.sql              # 최초 스키마 초기화 스크립트
│   ├── haproxy/
│   │   └── haproxy.cfg           # k8s ↔ VM 클러스터 브릿지
│   └── orchestrator/
│       ├── orchestrator.conf.json
│       ├── failover.sh           # Failover 후 HAProxy 갱신
│       ├── auto-discover.sh      # 토폴로지 자동 등록
│       └── orchestrator.service
├── bastion/
│   ├── keepalived-master.conf
│   ├── keepalived-backup.conf
│   └── external-nginx.conf       # Bastion → MetalLB External IP 프록시
└── k8s/
    ├── 01-secret.yaml
    ├── fastapi.yaml
    ├── nginx.yaml
    ├── ingress.yaml
    ├── fastapi-hpa.yaml
    ├── mysql-master.yaml         # PV/PVC + Headless Service + StatefulSet
    ├── mysql-slave.yaml
    ├── mysql-slave-backup-cronjob.yaml
    ├── redis.yaml
    └── redis-backup-cronjob.yaml
```

## 사용 기술

`Kubernetes(kubeadm)`, `Nginx`, `FastAPI`, `MySQL(GTID Replication)`, `Redis`, `Orchestrator`, `HAProxy`,
`Keepalived(VRRP)`, `NFS`, `MetalLB`, `Prometheus`, `Grafana`, `VMware`

---

> **참고**: `front/Dockerfile`은 원본 PDF에 텍스트로 남아있지 않아 nginx.yaml/default.conf/폴더 구조를
> 근거로 표준 형태로 재구성했습니다. 실제 배포에 사용하기 전 원본과 대조해 확인하시는 걸 권장합니다.
