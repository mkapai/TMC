import React, { useEffect } from 'react';
import { 
  Card, 
  Form, 
  Input, 
  Button, 
  Typography,
  Switch,
  InputNumber,
  message,
  Alert
} from 'antd';
import { 
  SaveOutlined, 
} from '@ant-design/icons';
import { useMutation, useQuery } from '@tanstack/react-query';
import { settingsApi } from '../../services/settings';

const { Title, Text } = Typography;

const SettingsPage: React.FC = () => {
  const [systemForm] = Form.useForm();

  // 获取当前配置
  const { data: currentConfig, isLoading, refetch } = useQuery({
    queryKey: ['settings'],
    queryFn: settingsApi.get,
  });

  // 当获取到配置数据时，填充表单
  useEffect(() => {
    if (currentConfig) {
      systemForm.setFieldsValue({
        api_id: currentConfig.api_id,
        api_hash: currentConfig.api_hash,
        bot_token: currentConfig.bot_token,
        phone_number: currentConfig.phone_number,
        admin_user_ids: currentConfig.admin_user_ids,
        enable_log_cleanup: currentConfig.enable_log_cleanup,
        log_retention_days: currentConfig.log_retention_days,
        log_cleanup_time: currentConfig.log_cleanup_time,
        max_log_size: currentConfig.max_log_size,
        public_base_url: currentConfig.public_base_url,
        resource_cache_max_gb: currentConfig.resource_cache_max_gb,
        public_resource_ttl_days: currentConfig.public_resource_ttl_days,
      });
    }
  }, [currentConfig, systemForm]);

  // 保存系统配置
  const saveSystemMutation = useMutation({
    mutationFn: settingsApi.save,
    onSuccess: () => {
      message.success('✅ 系统配置保存成功');
      refetch();
    },
    onError: (error: any) => {
      message.error(`❌ 保存失败: ${error.message || '未知错误'}`);
    },
  });

  const handleSaveSystem = () => {
    systemForm.validateFields().then((values) => {
      saveSystemMutation.mutate(values);
    });
  };

  if (isLoading) {
    return (
      <div style={{ padding: '24px', textAlign: 'center' }}>
        <Text>加载中...</Text>
      </div>
    );
  }

  return (
    <div style={{ padding: '24px' }}>
      <Card>
        <Title level={2} style={{ marginBottom: '24px' }}>系统设置</Title>
        
        <Alert
          message="Telegram配置已迁移"
          description="Telegram客户端配置功能已迁移到「客户端管理」页面，您可以在那里添加和管理多个Telegram客户端。"
          type="info"
          showIcon
          style={{ marginBottom: '24px' }}
        />
        
            <Form
              form={systemForm}
              layout="vertical"
              style={{ maxWidth: 600 }}
            >
              <Alert
                message="消息资源公开访问"
                description="Webhook 消息包含附件时必须配置外部可访问地址；公开链接将在设定的有效期后失效。"
                type="info"
                showIcon
                style={{ marginBottom: '24px' }}
              />

              <Form.Item
                label="公开访问地址"
                name="public_base_url"
                rules={[{ type: 'url', warningOnly: true }]}
                tooltip="例如 https://tmc.example.com，不包含末尾斜杠"
              >
                <Input placeholder="https://tmc.example.com" />
              </Form.Item>

              <Form.Item
                label="公开资源有效期（天）"
                name="public_resource_ttl_days"
                rules={[{ required: true, message: '请输入有效期' }]}
                tooltip="仅限制公开链接；队列详情中的受保护预览不受此有效期影响"
              >
                <InputNumber min={1} max={3650} precision={0} style={{ width: '100%' }} />
              </Form.Item>

              <Form.Item
                label="消息附件缓存上限（GB）"
                name="resource_cache_max_gb"
                rules={[{ required: true, message: '请输入缓存容量' }]}
              >
                <InputNumber min={0.1} max={100000} step={1} style={{ width: '100%' }} />
              </Form.Item>

              <Form.Item
                label="启用日志清理"
                name="enable_log_cleanup"
                valuePropName="checked"
              >
                <Switch />
              </Form.Item>

              <Form.Item
                label="日志保留天数"
                name="log_retention_days"
              >
                <InputNumber min={1} max={365} style={{ width: '100%' }} />
              </Form.Item>

              <Form.Item
                label="清理时间"
                name="log_cleanup_time"
              >
                <Input placeholder="例如: 02:00" />
              </Form.Item>

              <Form.Item
                label="最大日志文件大小（MB）"
                name="max_log_size"
              >
                <InputNumber min={1} max={1000} style={{ width: '100%' }} />
              </Form.Item>

                <Button
                  type="primary"
                  icon={<SaveOutlined />}
                onClick={handleSaveSystem}
                loading={saveSystemMutation.isPending}
                >
                保存配置
                </Button>
            </Form>
      </Card>
    </div>
  );
};

export default SettingsPage;
