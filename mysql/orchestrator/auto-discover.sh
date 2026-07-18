#!/bin/bash
export KUBECONFIG=/home/an/.kube/config

# k8s에서 ClusterIP를 자동으로 가져와 토폴로지 등록
MASTER_IP=$(kubectl get svc mysql-master-clusterip -o jsonpath='{.spec.clusterIP}')
SLAVE_IP=$(kubectl get svc mysql-slave -o jsonpath='{.spec.clusterIP}')

echo "Discovering Master: $MASTER_IP"
/usr/local/orchestrator/resources/bin/orchestrator-client -c discover -i ${MASTER_IP}:3306

echo "Discovering Slave: $SLAVE_IP"
/usr/local/orchestrator/resources/bin/orchestrator-client -c discover -i ${SLAVE_IP}:3306
