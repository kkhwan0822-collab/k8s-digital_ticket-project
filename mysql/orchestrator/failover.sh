#!/bin/bash

SUCCESSOR_HOST=$1
SUCCESSOR_PORT=$2

LOGFILE="/var/log/orchestrator-failover.log"
echo "[$(date)] Failover 시작 → successor: ${SUCCESSOR_HOST}:${SUCCESSOR_PORT}" >> $LOGFILE

# root가 kubectl 쓸 수 있도록
export KUBECONFIG=/home/an/.kube/config
KUBECTL=$(which kubectl)

# HAProxy 설정 백업
cp /etc/haproxy/haproxy.cfg /etc/haproxy/haproxy.cfg.bak.$(date +%Y%m%d_%H%M%S)

# slave read_only 해제 + 복제 중지
$KUBECTL exec mysql-slave-0 -- mysql -u root -p"${DB_PASSWORD}" -e "
STOP SLAVE;
RESET SLAVE ALL;
SET GLOBAL read_only = OFF;
SET GLOBAL super_read_only = OFF;
" >> $LOGFILE 2>&1
echo "[$(date)] slave read_only 해제 완료" >> $LOGFILE

# HAProxy 설정 변경 (successor host/port 직접 사용)
sed -i "/server mysql-pod/c\ server mysql-pod ${SUCCESSOR_HOST}:${SUCCESSOR_PORT} check" /etc/haproxy/haproxy.cfg
echo "[$(date)] HAProxy 변경 완료 → ${SUCCESSOR_HOST}:${SUCCESSOR_PORT}" >> $LOGFILE

# HAProxy 재시작
systemctl restart haproxy
echo "[$(date)] HAProxy 재시작 완료" >> $LOGFILE
