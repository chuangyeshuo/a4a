import React, {
  createContext,
  ReactNode,
  useContext,
} from 'react';

import axios, { AxiosResponse } from 'axios';

import { useAuth } from './AuthContext';

interface TaskSubmitRequest {
  task_type: string;
  prompt: string;
  model_name: string;
  parameters?: Record<string, any>;
  priority?: number;
}

interface TaskResponse {
  task_id: string;
  status: string;
  created_at: string;
  estimated_time?: number;
  progress?: number;
  result_url?: string;
  error_message?: string;
}

interface SystemStatus {
  total_nodes: number;
  online_nodes: number;
  total_tasks: number;
  running_tasks: number;
  completed_tasks: number;
  failed_tasks: number;
  average_response_time: number;
  system_health: string;
}

interface Model {
  model_id: string;
  name: string;
  type: string;
  description: string;
  parameters: Record<string, any>;
}

interface ApiContextType {
  submitTask: (request: TaskSubmitRequest) => Promise<TaskResponse>;
  getTaskStatus: (taskId: string) => Promise<TaskResponse>;
  getTaskResult: (taskId: string) => Promise<Blob | { result: string; type: string }>;
  cancelTask: (taskId: string) => Promise<void>;
  getUserTasks: (status?: string, limit?: number, offset?: number) => Promise<{
    tasks: any[];
    total: number;
    limit: number;
    offset: number;
  }>;
  getSystemStatus: () => Promise<SystemStatus>;
  getAvailableModels: () => Promise<{ models: Model[] }>;
  uploadFile: (file: File) => Promise<{
    file_id: string;
    filename: string;
    size: number;
    content_type: string;
    upload_time: string;
  }>;
}

const ApiContext = createContext<ApiContextType | undefined>(undefined);

export const useApi = () => {
  const context = useContext(ApiContext);
  if (context === undefined) {
    throw new Error('useApi must be used within an ApiProvider');
  }
  return context;
};

interface ApiProviderProps {
  children: ReactNode;
}

export const ApiProvider: React.FC<ApiProviderProps> = ({ children }) => {
  const { token } = useAuth();

  const getAuthHeaders = () => ({
    Authorization: `Bearer ${token}`
  });

  const submitTask = async (request: TaskSubmitRequest): Promise<TaskResponse> => {
    const response: AxiosResponse<TaskResponse> = await axios.post('/tasks/submit', request, {
      headers: getAuthHeaders()
    });
    return response.data;
  };

  const getTaskStatus = async (taskId: string): Promise<TaskResponse> => {
    const response: AxiosResponse<TaskResponse> = await axios.get(`/tasks/${taskId}`, {
      headers: getAuthHeaders()
    });
    return response.data;
  };

  const getTaskResult = async (taskId: string): Promise<Blob | { result: string; type: string }> => {
    const response = await axios.get(`/tasks/${taskId}/result`, {
      headers: getAuthHeaders(),
      responseType: 'blob'
    });

    const contentType = response.headers['content-type'];
    if (contentType && contentType.startsWith('application/json')) {
      // 如果是JSON响应，解析为文本结果
      const text = await response.data.text();
      return JSON.parse(text);
    } else {
      // 如果是二进制数据（如图片），返回Blob
      return response.data;
    }
  };

  const cancelTask = async (taskId: string): Promise<void> => {
    await axios.delete(`/tasks/${taskId}`, {
      headers: getAuthHeaders()
    });
  };

  const getUserTasks = async (status?: string, limit = 20, offset = 0) => {
    const params: Record<string, any> = { limit, offset };
    if (status) {
      params.status = status;
    }

    const response = await axios.get('/tasks', {
      headers: getAuthHeaders(),
      params
    });
    return response.data;
  };

  const getSystemStatus = async (): Promise<SystemStatus> => {
    const response: AxiosResponse<SystemStatus> = await axios.get('/system/status', {
      headers: getAuthHeaders()
    });
    return response.data;
  };

  const getAvailableModels = async (): Promise<{ models: Model[] }> => {
    const response = await axios.get('/models', {
      headers: getAuthHeaders()
    });
    return response.data;
  };

  const uploadFile = async (file: File) => {
    const formData = new FormData();
    formData.append('file', file);

    const response = await axios.post('/upload', formData, {
      headers: {
        ...getAuthHeaders(),
        'Content-Type': 'multipart/form-data'
      }
    });
    return response.data;
  };

  const value: ApiContextType = {
    submitTask,
    getTaskStatus,
    getTaskResult,
    cancelTask,
    getUserTasks,
    getSystemStatus,
    getAvailableModels,
    uploadFile
  };

  return (
    <ApiContext.Provider value={value}>
      {children}
    </ApiContext.Provider>
  );
};