import React, {
  useEffect,
  useState,
} from 'react';

import {
  Alert,
  Button,
  Card,
  Col,
  Progress,
  Row,
  Spin,
  Statistic,
  Table,
  Tag,
  Typography,
} from 'antd';

import {
  CheckCircleOutlined,
  CloudServerOutlined,
  ExclamationCircleOutlined,
  ReloadOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';

import { useApi } from '../contexts/ApiContext';

const { Title } = Typography;

interface ClusterStats {
  totalNodes: number;
  activeNodes: number;
  totalTasks: number;
  runningTasks: number;
  successRate: number;
  avgResponseTime: number;
}

interface NodeInfo {
  id: string;
  name: string;
  status: 'online' | 'offline' | 'busy';
  cpu: number;
  memory: number;
  gpu?: number;
  region: string;
  tasks: number;
  lastSeen: string;
}

interface TaskInfo {
  id: string;
  type: 'image_generation' | 'chat' | 'other';
  status: 'pending' | 'running' | 'completed' | 'failed';
  nodeId: string;
  createdAt: string;
  duration?: number;
}

const Dashboard: React.FC = () => {
  const [loading, setLoading] = useState(true);
  const [stats, setStats] = useState<ClusterStats | null>(null);
  const [nodes, setNodes] = useState<NodeInfo[]>([]);
  const [tasks, setTasks] = useState<TaskInfo[]>([]);
  const { getSystemStatus, getUserTasks } = useApi();

  const fetchDashboardData = async () => {
    setLoading(true);
    try {
      // 获取系统状态
      const systemStatus = await getSystemStatus();
      
      // 转换系统状态数据格式
      const statsData: ClusterStats = {
        totalNodes: systemStatus.total_nodes,
        activeNodes: systemStatus.online_nodes,
        totalTasks: systemStatus.total_tasks,
        runningTasks: systemStatus.running_tasks,
        successRate: systemStatus.total_tasks > 0
          ? Math.round((systemStatus.completed_tasks / systemStatus.total_tasks) * 100)
          : 0,
        avgResponseTime: systemStatus.average_response_time
      };

      // 获取用户任务
      const tasksData = await getUserTasks(undefined, 10);

      // 模拟节点数据（实际应该从API获取）
      const mockNodes: NodeInfo[] = Array.from({ length: systemStatus.total_nodes }, (_, i) => ({
        id: `node-${i + 1}`,
        name: `Worker-${i + 1}`,
        status: i < systemStatus.online_nodes ? 'online' : 'offline',
        cpu: Math.floor(Math.random() * 100),
        memory: Math.floor(Math.random() * 100),
        gpu: Math.random() > 0.5 ? Math.floor(Math.random() * 100) : undefined,
        region: ['shanghai', 'beijing', 'guangzhou'][Math.floor(Math.random() * 3)],
        tasks: Math.floor(Math.random() * 5),
        lastSeen: new Date().toISOString()
      }));

      setStats(statsData);
      setNodes(mockNodes);
      setTasks(tasksData.tasks || []);
    } catch (error) {
      console.error('获取仪表板数据失败:', error);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchDashboardData();
    const interval = setInterval(fetchDashboardData, 30000); // 30秒刷新一次
    return () => clearInterval(interval);
  }, []);

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'online':
      case 'completed':
        return 'success';
      case 'offline':
      case 'failed':
        return 'error';
      case 'busy':
      case 'running':
        return 'processing';
      case 'pending':
        return 'warning';
      default:
        return 'default';
    }
  };

  const nodeColumns = [
    {
      title: '节点名称',
      dataIndex: 'name',
      key: 'name',
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      render: (status: string) => (
        <Tag color={getStatusColor(status)}>
          {status === 'online' ? '在线' : status === 'offline' ? '离线' : '忙碌'}
        </Tag>
      ),
    },
    {
      title: '区域',
      dataIndex: 'region',
      key: 'region',
    },
    {
      title: 'CPU使用率',
      dataIndex: 'cpu',
      key: 'cpu',
      render: (cpu: number) => (
        <Progress percent={cpu} size="small" status={cpu > 80 ? 'exception' : 'normal'} />
      ),
    },
    {
      title: '内存使用率',
      dataIndex: 'memory',
      key: 'memory',
      render: (memory: number) => (
        <Progress percent={memory} size="small" status={memory > 80 ? 'exception' : 'normal'} />
      ),
    },
    {
      title: 'GPU使用率',
      dataIndex: 'gpu',
      key: 'gpu',
      render: (gpu?: number) => (
        gpu !== undefined ? (
          <Progress percent={gpu} size="small" status={gpu > 90 ? 'exception' : 'normal'} />
        ) : (
          <span>-</span>
        )
      ),
    },
    {
      title: '运行任务',
      dataIndex: 'tasks',
      key: 'tasks',
    },
  ];

  const taskColumns = [
    {
      title: '任务ID',
      dataIndex: 'id',
      key: 'id',
      render: (id: string) => id.substring(0, 8),
    },
    {
      title: '类型',
      dataIndex: 'type',
      key: 'type',
      render: (type: string) => {
        const typeMap = {
          image_generation: '图像生成',
          chat: 'AI聊天',
          other: '其他'
        };
        return typeMap[type as keyof typeof typeMap] || type;
      },
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      render: (status: string) => {
        const statusMap = {
          pending: '等待中',
          running: '运行中',
          completed: '已完成',
          failed: '失败'
        };
        return (
          <Tag color={getStatusColor(status)}>
            {statusMap[status as keyof typeof statusMap] || status}
          </Tag>
        );
      },
    },
    {
      title: '执行节点',
      dataIndex: 'nodeId',
      key: 'nodeId',
      render: (nodeId: string) => nodeId ? nodeId.substring(0, 8) : '-',
    },
    {
      title: '耗时',
      dataIndex: 'duration',
      key: 'duration',
      render: (duration?: number) => duration ? `${duration}s` : '-',
    },
  ];

  if (loading && !stats) {
    return (
      <div style={{ textAlign: 'center', padding: '50px' }}>
        <Spin size="large" />
      </div>
    );
  }

  return (
    <div style={{ padding: '24px' }}>
      <div style={{ marginBottom: '24px', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <Title level={2}>集群监控仪表板</Title>
        <Button
          icon={<ReloadOutlined />}
          onClick={fetchDashboardData}
          loading={loading}
        >
          刷新数据
        </Button>
      </div>

      {/* 集群统计卡片 */}
      <Row gutter={[16, 16]} style={{ marginBottom: '24px' }}>
        <Col xs={24} sm={12} md={6}>
          <Card>
            <Statistic
              title="总节点数"
              value={stats?.totalNodes || 0}
              prefix={<CloudServerOutlined />}
              valueStyle={{ color: '#1890ff' }}
            />
          </Card>
        </Col>
        <Col xs={24} sm={12} md={6}>
          <Card>
            <Statistic
              title="在线节点"
              value={stats?.activeNodes || 0}
              prefix={<CheckCircleOutlined />}
              valueStyle={{ color: '#52c41a' }}
            />
          </Card>
        </Col>
        <Col xs={24} sm={12} md={6}>
          <Card>
            <Statistic
              title="运行任务"
              value={stats?.runningTasks || 0}
              prefix={<ThunderboltOutlined />}
              valueStyle={{ color: '#faad14' }}
            />
          </Card>
        </Col>
        <Col xs={24} sm={12} md={6}>
          <Card>
            <Statistic
              title="成功率"
              value={stats?.successRate || 0}
              suffix="%"
              prefix={<ExclamationCircleOutlined />}
              valueStyle={{ 
                color: (stats?.successRate || 0) > 95 ? '#52c41a' : 
                       (stats?.successRate || 0) > 85 ? '#faad14' : '#ff4d4f' 
              }}
            />
          </Card>
        </Col>
      </Row>

      {/* 系统状态警告 */}
      {stats && stats.activeNodes < stats.totalNodes * 0.7 && (
        <Alert
          message="系统警告"
          description={`当前有 ${stats.totalNodes - stats.activeNodes} 个节点离线，可能影响服务可用性`}
          type="warning"
          showIcon
          style={{ marginBottom: '24px' }}
        />
      )}

      {/* 节点状态表格 */}
      <Card title="节点状态" style={{ marginBottom: '24px' }}>
        <Table
          columns={nodeColumns}
          dataSource={nodes}
          rowKey="id"
          pagination={{ pageSize: 10 }}
          size="small"
        />
      </Card>

      {/* 最近任务表格 */}
      <Card title="最近任务">
        <Table
          columns={taskColumns}
          dataSource={tasks}
          rowKey="id"
          pagination={{ pageSize: 10 }}
          size="small"
        />
      </Card>
    </div>
  );
};

export default Dashboard;