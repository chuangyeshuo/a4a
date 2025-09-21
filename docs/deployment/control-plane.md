# 控制层部署指南

## 概述

控制层是分布式AI平台的核心组件，负责集群管理、任务调度、节点协调等功能。本文档详细介绍如何在阿里云环境中部署控制层服务。

## 前置要求

### 硬件要求

**最小配置**:
- 3台ECS实例：2核4GB，40GB SSD
- 1个负载均衡器 (SLB)
- 1个RDS MySQL实例 (可选，用于持久化存储)

**推荐配置**:
- 3台ECS实例：4核8GB，100GB SSD
- 高可用负载均衡器
- RDS MySQL集群
- Redis集群
- OSS对象存储

### 软件要求

- Kubernetes 1.24+
- Docker 20.10+
- kubectl 1.24+
- Helm 3.8+ (可选)

### 网络要求

- VPC网络配置
- 安全组规则配置
- 域名和SSL证书

## 部署步骤

### 1. 准备Kubernetes集群

#### 使用阿里云ACK (推荐)

```bash
# 创建ACK集群
aliyun cs CreateCluster \
  --name distributed-ai-cluster \
  --cluster-type ManagedKubernetes \
  --region cn-hangzhou \
  --zone-id cn-hangzhou-h \
  --node-cidr-mask 25 \
  --service-cidr 172.21.0.0/20 \
  --pod-cidr 172.20.0.0/16 \
  --worker-instance-types ecs.c6.xlarge \
  --num-of-nodes 3
```

#### 手动安装K3s

```bash
# 在主节点上安装K3s
curl -sfL https://get.k3s.io | sh -s - server \
  --cluster-init \
  --disable traefik \
  --disable servicelb

# 获取节点令牌
sudo cat /var/lib/rancher/k3s/server/node-token

# 在其他节点上加入集群
curl -sfL https://get.k3s.io | K3S_URL=https://master-ip:6443 \
  K3S_TOKEN=node-token sh -s - server
```

### 2. 配置存储

#### 创建存储类

```yaml
# storage-class.yaml
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: alicloud-disk-ssd
provisioner: diskplugin.csi.alibabacloud.com
parameters:
  type: cloud_ssd
  regionId: cn-hangzhou
  zoneId: cn-hangzhou-h
reclaimPolicy: Delete
allowVolumeExpansion: true
```

```bash
kubectl apply -f storage-class.yaml
```

#### 配置NFS存储 (可选)

```bash
# 安装NFS服务器
sudo apt-get install nfs-kernel-server

# 创建共享目录
sudo mkdir -p /nfs/distributed-ai
sudo chown nobody:nogroup /nfs/distributed-ai
sudo chmod 777 /nfs/distributed-ai

# 配置NFS导出
echo "/nfs/distributed-ai *(rw,sync,no_subtree_check,no_root_squash)" | sudo tee -a /etc/exports
sudo exportfs -a
sudo systemctl restart nfs-kernel-server
```

### 3. 部署基础设施服务

#### 部署Redis集群

```bash
# 使用Helm部署Redis
helm repo add bitnami https://charts.bitnami.com/bitnami
helm install redis bitnami/redis \
  --namespace distributed-ai \
  --create-namespace \
  --set auth.enabled=true \
  --set auth.password=redis123 \
  --set master.persistence.size=10Gi \
  --set replica.replicaCount=2
```

#### 部署MongoDB

```bash
# 部署MongoDB
helm install mongodb bitnami/mongodb \
  --namespace distributed-ai \
  --set auth.rootUser=admin \
  --set auth.rootPassword=mongodb123 \
  --set auth.database=distributed_ai \
  --set persistence.size=20Gi \
  --set replicaSet.enabled=true \
  --set replicaSet.replicas.secondary=2
```

#### 部署RabbitMQ

```bash
# 部署RabbitMQ
helm install rabbitmq bitnami/rabbitmq \
  --namespace distributed-ai \
  --set auth.username=admin \
  --set auth.password=rabbitmq123 \
  --set persistence.size=5Gi \
  --set metrics.enabled=true
```

### 4. 构建和推送镜像

```bash
# 构建控制层镜像
docker build -t your-registry.com/distributed-ai/control-plane:v1.0.0 \
  -f docker/control-plane/Dockerfile .

# 推送到镜像仓库
docker push your-registry.com/distributed-ai/control-plane:v1.0.0
```

### 5. 配置密钥和证书

#### 创建TLS证书

```bash
# 生成CA证书
openssl genrsa -out ca-key.pem 4096
openssl req -new -x509 -days 365 -key ca-key.pem -out ca.pem

# 生成服务器证书
openssl genrsa -out server-key.pem 4096
openssl req -new -key server-key.pem -out server.csr
openssl x509 -req -days 365 -in server.csr -CA ca.pem -CAkey ca-key.pem -out server.pem

# 创建Kubernetes Secret
kubectl create secret distributed-ai-certs \
  --from-file=ca.pem=ca.pem \
  --from-file=server.pem=server.pem \
  --from-file=server-key.pem=server-key.pem \
  --namespace distributed-ai
```

#### 创建JWT密钥

```bash
# 生成JWT密钥
JWT_SECRET=$(openssl rand -base64 32)

kubectl create secret jwt-secret \
  --from-literal=jwt-secret="$JWT_SECRET" \
  --namespace distributed-ai
```

### 6. 部署控制层服务

#### 更新配置

编辑 `k8s/configmap.yaml`，更新以下配置：

```yaml
data:
  control-plane-config.yaml: |
    server:
      host: "0.0.0.0"
      port: 8080
      workers: 4
    
    database:
      redis_url: "redis://admin:redis123@redis:6379/0"
      mongodb_url: "mongodb://admin:mongodb123@mongodb:27017/distributed_ai"
    
    messaging:
      rabbitmq_url: "amqp://admin:rabbitmq123@rabbitmq:5672/"
    
    security:
      jwt_secret: "your-jwt-secret"
      tls_cert_path: "/app/certs/server.pem"
      tls_key_path: "/app/certs/server-key.pem"
```

#### 部署服务

```bash
# 应用配置
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/configmap.yaml

# 部署控制层
kubectl apply -f k8s/control-plane-deployment.yaml

# 检查部署状态
kubectl get pods -n distributed-ai
kubectl logs -f deployment/control-plane -n distributed-ai
```

### 7. 配置负载均衡器

#### 阿里云SLB配置

```bash
# 创建SLB实例
aliyun slb CreateLoadBalancer \
  --RegionId cn-hangzhou \
  --LoadBalancerName distributed-ai-slb \
  --LoadBalancerSpec slb.s2.small \
  --VpcId vpc-xxxxxxxxx \
  --VSwitchId vsw-xxxxxxxxx

# 配置监听器
aliyun slb CreateLoadBalancerHTTPSListener \
  --LoadBalancerId lb-xxxxxxxxx \
  --ListenerPort 443 \
  --BackendServerPort 8080 \
  --Protocol https \
  --ServerCertificateId cert-xxxxxxxxx
```

#### Nginx Ingress配置

```yaml
# ingress.yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: control-plane-ingress
  namespace: distributed-ai
  annotations:
    kubernetes.io/ingress.class: nginx
    nginx.ingress.kubernetes.io/ssl-redirect: "true"
    cert-manager.io/cluster-issuer: letsencrypt-prod
spec:
  tls:
  - hosts:
    - api.distributed-ai.com
    secretName: control-plane-tls
  rules:
  - host: api.distributed-ai.com
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: control-plane
            port:
              number: 8080
```

### 8. 验证部署

#### 健康检查

```bash
# 检查Pod状态
kubectl get pods -n distributed-ai

# 检查服务状态
kubectl get svc -n distributed-ai

# 检查日志
kubectl logs -f deployment/control-plane -n distributed-ai

# 测试API接口
curl -k https://api.distributed-ai.com/health
```

#### 功能测试

```bash
# 测试用户注册
curl -X POST https://api.distributed-ai.com/auth/register \
  -H "Content-Type: application/json" \
  -d '{"username":"test","password":"test123","email":"test@example.com"}'

# 测试登录
curl -X POST https://api.distributed-ai.com/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"test","password":"test123"}'

# 测试系统状态
curl -H "Authorization: Bearer your-token" \
  https://api.distributed-ai.com/system/status
```

## 高可用配置

### 多可用区部署

```yaml
# 在deployment中添加反亲和性规则
spec:
  template:
    spec:
      affinity:
        podAntiAffinity:
          requiredDuringSchedulingIgnoredDuringExecution:
          - labelSelector:
              matchExpressions:
              - key: app
                operator: In
                values:
                - control-plane
            topologyKey: kubernetes.io/hostname
```

### 数据库高可用

```bash
# 使用RDS MySQL集群
aliyun rds CreateDBCluster \
  --RegionId cn-hangzhou \
  --DBType MySQL \
  --DBVersion 8.0 \
  --DBClusterClass mysql.x4.large.2 \
  --PayType Postpaid
```

## 监控配置

### Prometheus监控

```bash
# 部署Prometheus
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm install prometheus prometheus-community/kube-prometheus-stack \
  --namespace distributed-ai-monitoring \
  --create-namespace
```

### 日志收集

```bash
# 部署ELK Stack
helm repo add elastic https://helm.elastic.co
helm install elasticsearch elastic/elasticsearch --namespace logging --create-namespace
helm install kibana elastic/kibana --namespace logging
helm install filebeat elastic/filebeat --namespace logging
```

## 安全配置

### 网络策略

```yaml
# network-policy.yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: control-plane-netpol
  namespace: distributed-ai
spec:
  podSelector:
    matchLabels:
      app: control-plane
  policyTypes:
  - Ingress
  - Egress
  ingress:
  - from:
    - namespaceSelector:
        matchLabels:
          name: distributed-ai
    ports:
    - protocol: TCP
      port: 8080
```

### RBAC配置

```yaml
# rbac.yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: control-plane-role
rules:
- apiGroups: [""]
  resources: ["pods", "nodes", "services"]
  verbs: ["get", "list", "watch", "create", "update", "patch", "delete"]
- apiGroups: ["apps"]
  resources: ["deployments"]
  verbs: ["get", "list", "watch", "create", "update", "patch", "delete"]
```

## 故障排查

### 常见问题

1. **Pod启动失败**
   ```bash
   kubectl describe pod control-plane-xxx -n distributed-ai
   kubectl logs control-plane-xxx -n distributed-ai
   ```

2. **数据库连接失败**
   ```bash
   # 检查数据库服务状态
   kubectl get svc -n distributed-ai
   
   # 测试数据库连接
   kubectl run -it --rm debug --image=mysql:8.0 --restart=Never -- \
     mysql -h mongodb -u admin -p
   ```

3. **证书问题**
   ```bash
   # 检查证书有效性
   openssl x509 -in server.pem -text -noout
   
   # 重新生成证书
   kubectl delete secret distributed-ai-certs -n distributed-ai
   # 重新创建证书...
   ```

### 性能优化

1. **资源限制调整**
   ```yaml
   resources:
     requests:
       memory: "1Gi"
       cpu: "500m"
     limits:
       memory: "2Gi"
       cpu: "1000m"
   ```

2. **数据库优化**
   ```yaml
   # Redis配置优化
   maxmemory-policy: allkeys-lru
   maxmemory: 1gb
   
   # MongoDB配置优化
   wiredTigerCacheSizeGB: 2
   ```

## 备份和恢复

### 数据备份

```bash
# 备份etcd数据
kubectl get all --all-namespaces -o yaml > cluster-backup.yaml

# 备份数据库
kubectl exec -it mongodb-0 -n distributed-ai -- \
  mongodump --host localhost --port 27017 --out /backup
```

### 灾难恢复

```bash
# 恢复集群配置
kubectl apply -f cluster-backup.yaml

# 恢复数据库
kubectl exec -it mongodb-0 -n distributed-ai -- \
  mongorestore --host localhost --port 27017 /backup
```

---

如有问题，请联系运维团队：ops@distributed-ai.com