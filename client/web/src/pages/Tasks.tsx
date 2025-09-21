import React, {
  useEffect,
  useState,
} from 'react';

import {
  Button,
  Card,
  Col,
  Divider,
  Form,
  Input,
  message,
  Modal,
  Progress,
  Row,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd';

import {
  DeleteOutlined,
  DownloadOutlined,
  EyeOutlined,
  PlusOutlined,
  ReloadOutlined,
} from '@ant-design/icons';

import { useApi } from '../contexts/ApiContext';

const { TextArea } = Input;
const { Option } = Select;
const { Title } = Typography;

interface TaskFormData {
  task_type: string;
  prompt: string;
  model_name: string;
  parameters?: Record<string, any>;
  priority?: number;
}

const Tasks: React.FC = () => {
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [tasks, setTasks] = useState<any[]>([]);
  const [models, setModels] = useState<any[]>([]);
  const [selectedTask, setSelectedTask] = useState<any>(null);
  const [previewVisible, setPreviewVisible] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const {
    submitTask,
    getUserTasks,
    getAvailableModels,
    getTaskResult,
    cancelTask,
    uploadFile
  } = useApi();

  useEffect(() => {
    loadInitialData();
  }, []);

  const loadInitialData = async () => {
    try {
      const [tasksData, modelsData] = await Promise.all([
        getUserTasks(),
        getAvailableModels()
      ]);
      setTasks(tasksData.tasks || []);
      setModels(modelsData.models || []);
    } catch (error) {
      message.error('加载数据失败');
    }
  };

  const handleSubmit = async (values: TaskFormData) => {
    setLoading(true);
    try {
      const taskData = {
        ...values,
        parameters: values.parameters || {},
        priority: values.priority || 1
      };
      
      const result = await submitTask(taskData);
      message.success('任务提交成功！');
      form.resetFields();
      
      // 刷新任务列表
      await refreshTasks();
    } catch (error) {
      message.error('任务提交失败');
    } finally {
      setLoading(false);
    }
  };

  const refreshTasks = async () => {
    setRefreshing(true);
    try {
      const tasksData = await getUserTasks();
      setTasks(tasksData.tasks || []);
    } catch (error) {
      message.error('刷新任务列表失败');
    } finally {
      setRefreshing(false);
    }
  };

  const handlePreview = async (task: any) => {
    setSelectedTask(task);
    setPreviewVisible(true);
  };

  const handleDownload = async (task: any) => {
    try {
      const result = await getTaskResult(task.task_id);
      
      if (result instanceof Blob) {
        // 处理二进制文件（如图片）
        const url = window.URL.createObjectURL(result);
        const link = document.createElement('a');
        link.href = url;
        link.download = `task_${task.task_id}_result.png`;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        window.URL.revokeObjectURL(url);
      } else {
        // 处理文本结果
        const blob = new Blob([JSON.stringify(result, null, 2)], {
          type: 'application/json'
        });
        const url = window.URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = `task_${task.task_id}_result.json`;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        window.URL.revokeObjectURL(url);
      }
      
      message.success('下载成功');
    } catch (error) {
      message.error('下载失败');
    }
  };

  const handleCancel = async (taskId: string) => {
    try {
      await cancelTask(taskId);
      message.success('任务已取消');
      await refreshTasks();
    } catch (error) {
      message.error('取消任务失败');
    }
  };

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'completed':
        return 'success';
      case 'failed':
        return 'error';
      case 'running':
        return 'processing';
      case 'pending':
        return 'warning';
      default:
        return 'default';
    }
  };

  const getStatusText = (status: string) => {
    const statusMap = {
      pending: '等待中',
      running: '运行中',
      completed: '已完成',
      failed: '失败',
      cancelled: '已取消'
    };
    return statusMap[status as keyof typeof statusMap] || status;
  };

  const columns = [
    {
      title: '任务ID',
      dataIndex: 'task_id',
      key: 'task_id',
      render: (id: string) => id.substring(0, 8),
    },
    {
      title: '类型',
      dataIndex: 'task_type',
      key: 'task_type',
      render: (type: string) => {
        const typeMap = {
          image_generation: '图像生成',
          chat: 'AI聊天',
          text_generation: '文本生成'
        };
        return typeMap[type as keyof typeof typeMap] || type;
      },
    },
    {
      title: '提示词',
      dataIndex: 'prompt',
      key: 'prompt',
      render: (prompt: string) => (
        <div style={{ maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis' }}>
          {prompt}
        </div>
      ),
    },
    {
      title: '模型',
      dataIndex: 'model_name',
      key: 'model_name',
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      render: (status: string) => (
        <Tag color={getStatusColor(status)}>
          {getStatusText(status)}
        </Tag>
      ),
    },
    {
      title: '进度',
      dataIndex: 'progress',
      key: 'progress',
      render: (progress: number) => (
        <Progress percent={progress || 0} size="small" />
      ),
    },
    {
      title: '创建时间',
      dataIndex: 'created_at',
      key: 'created_at',
      render: (time: string) => new Date(time).toLocaleString(),
    },
    {
      title: '操作',
      key: 'actions',
      render: (_: any, record: any) => (
        <Space>
          {record.status === 'completed' && (
            <>
              <Button
                type="link"
                icon={<EyeOutlined />}
                onClick={() => handlePreview(record)}
              >
                预览
              </Button>
              <Button
                type="link"
                icon={<DownloadOutlined />}
                onClick={() => handleDownload(record)}
              >
                下载
              </Button>
            </>
          )}
          {(record.status === 'pending' || record.status === 'running') && (
            <Button
              type="link"
              danger
              icon={<DeleteOutlined />}
              onClick={() => handleCancel(record.task_id)}
            >
              取消
            </Button>
          )}
        </Space>
      ),
    },
  ];

  return (
    <div style={{ padding: '24px' }}>
      <Title level={2}>AI任务管理</Title>
      
      {/* 任务提交表单 */}
      <Card title="创建新任务" style={{ marginBottom: '24px' }}>
        <Form
          form={form}
          layout="vertical"
          onFinish={handleSubmit}
        >
          <Row gutter={16}>
            <Col xs={24} md={8}>
              <Form.Item
                name="task_type"
                label="任务类型"
                rules={[{ required: true, message: '请选择任务类型' }]}
              >
                <Select placeholder="选择任务类型">
                  <Option value="image_generation">图像生成</Option>
                  <Option value="chat">AI聊天</Option>
                  <Option value="text_generation">文本生成</Option>
                </Select>
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item
                name="model_name"
                label="AI模型"
                rules={[{ required: true, message: '请选择AI模型' }]}
              >
                <Select placeholder="选择AI模型">
                  {models.map(model => (
                    <Option key={model.model_id} value={model.name}>
                      {model.name}
                    </Option>
                  ))}
                </Select>
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item
                name="priority"
                label="优先级"
              >
                <Select defaultValue={1}>
                  <Option value={1}>普通</Option>
                  <Option value={2}>高</Option>
                  <Option value={3}>紧急</Option>
                </Select>
              </Form.Item>
            </Col>
          </Row>
          
          <Form.Item
            name="prompt"
            label="提示词"
            rules={[{ required: true, message: '请输入提示词' }]}
          >
            <TextArea
              rows={4}
              placeholder="请输入详细的提示词描述..."
            />
          </Form.Item>

          <Form.Item>
            <Button
              type="primary"
              htmlType="submit"
              loading={loading}
              icon={<PlusOutlined />}
            >
              提交任务
            </Button>
          </Form.Item>
        </Form>
      </Card>

      {/* 任务列表 */}
      <Card
        title="任务列表"
        extra={
          <Button
            icon={<ReloadOutlined />}
            onClick={refreshTasks}
            loading={refreshing}
          >
            刷新
          </Button>
        }
      >
        <Table
          columns={columns}
          dataSource={tasks}
          rowKey="task_id"
          pagination={{
            pageSize: 10,
            showSizeChanger: true,
            showQuickJumper: true,
            showTotal: (total) => `共 ${total} 条记录`,
          }}
        />
      </Card>

      {/* 预览模态框 */}
      <Modal
        title="任务结果预览"
        open={previewVisible}
        onCancel={() => setPreviewVisible(false)}
        footer={[
          <Button key="close" onClick={() => setPreviewVisible(false)}>
            关闭
          </Button>,
          <Button
            key="download"
            type="primary"
            onClick={() => selectedTask && handleDownload(selectedTask)}
          >
            下载结果
          </Button>,
        ]}
        width={800}
      >
        {selectedTask && (
          <div>
            <p><strong>任务ID:</strong> {selectedTask.task_id}</p>
            <p><strong>类型:</strong> {selectedTask.task_type}</p>
            <p><strong>提示词:</strong> {selectedTask.prompt}</p>
            <p><strong>状态:</strong> 
              <Tag color={getStatusColor(selectedTask.status)} style={{ marginLeft: 8 }}>
                {getStatusText(selectedTask.status)}
              </Tag>
            </p>
            <Divider />
            {selectedTask.result_url && (
              <div style={{ textAlign: 'center' }}>
                <img
                  src={selectedTask.result_url}
                  alt="任务结果"
                  style={{ maxWidth: '100%', maxHeight: '400px' }}
                />
              </div>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
};

export default Tasks;