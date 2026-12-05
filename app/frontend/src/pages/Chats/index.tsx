import { Link } from 'react-router-dom';
import React, { useEffect, useState } from 'react';
import { 
  Card, 
  Table, 
  Button, 
  Space, 
  Tag, 
  Input, 
  Typography,
  Tooltip,
  Avatar,
  Upload,
  message,
  Select,
} from 'antd';
import type { ColumnsType, TableProps } from 'antd/es/table';
import TableEmpty from '../../components/common/TableEmpty';
import { useThemeContext } from '../../theme';
import { 
  SearchOutlined, 
  ReloadOutlined, 
  SyncOutlined,
  ExportOutlined,
  ImportOutlined,
  UserOutlined,
  TeamOutlined,
  GlobalOutlined,
  LockOutlined,
  UnlockOutlined,
  RobotOutlined,
  UserAddOutlined,
  MessageOutlined,
} from '@ant-design/icons';
import { DetailModal, createChatDetailItems } from '../../components/DetailModal';
import { keepPreviousData, useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { chatsApi } from '../../services/chats';
import type { ChatListFilters } from '../../services/chats';
import type { Chat, ClientInfo, RefreshChatsResponse } from '../../types/api';

const { Title } = Typography;
const { Search } = Input;

const ChatsPage: React.FC = () => {
  const queryClient = useQueryClient();
  const { colors } = useThemeContext();
  const [filters, setFilters] = useState<ChatListFilters>({
    page: 1,
    page_size: 15,
    search: '',
    clientId: '',
    clientIds: [],
    chatTypes: [],
    visibility: [],
  });
  const [detailVisible, setDetailVisible] = useState(false);
  const [selectedChat, setSelectedChat] = useState<Chat | null>(null);

  // 获取聊天列表
  const { data: chatsData, isFetching, isPlaceholderData, refetch } = useQuery({
    queryKey: ['chats', filters],
    queryFn: () => chatsApi.list(filters),
    placeholderData: keepPreviousData,
  });

  const pagination = chatsData?.pagination;
  useEffect(() => {
    if (pagination && !isPlaceholderData) {
      const lastPage = Math.max(1, Math.ceil(pagination.total / pagination.page_size));
      if (pagination.page > lastPage) {
        setFilters(current => ({ ...current, page: lastPage }));
      }
    }
  }, [pagination, isPlaceholderData]);

  // 同步聊天列表后重新读取当前页
  const refreshMutation = useMutation({
    mutationFn: chatsApi.refreshChats,
    onSuccess: async (response: RefreshChatsResponse) => {
      if (response.success) {
        const count = response.count || response.updated_count || 0;
        message.success(`聊天列表同步成功，共${count}个聊天`);
        
        await queryClient.invalidateQueries({ queryKey: ['chats'] });
      } else {
        message.error(`同步失败: ${response.message || '未知错误'}`);
      }
    },
    onError: (error: Error) => {
      console.error('同步聊天列表失败:', error);
      message.error(`同步失败: ${error.message || '网络错误'}`);
    },
  });

  // 导出聊天列表
  const exportMutation = useMutation({
    mutationFn: chatsApi.export,
    onSuccess: (blob: Blob) => {
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.style.display = 'none';
      a.href = url;
      a.download = `chats_${new Date().toISOString().split('T')[0]}.json`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
      message.success('聊天列表导出成功');
    },
    onError: () => {
      message.error('导出失败');
    },
  });

  // 导入聊天列表
  const importMutation = useMutation({
    mutationFn: chatsApi.import,
    onSuccess: (response: { success: boolean; message: string }) => {
      if (response.success) {
        message.success(response.message);
        queryClient.invalidateQueries({ queryKey: ['chats'] });
      } else {
        message.error(`导入失败: ${response.message}`);
      }
    },
    onError: (error: Error) => {
      message.error(`导入失败: ${error.message || '网络错误'}`);
    },
  });

  const handleTableChange: TableProps<Chat>['onChange'] = (paging, columnFilters, _sorter, extra) => {
    if (extra.action === 'filter') {
      setFilters(current => ({
        ...current,
        page: 1,
        clientIds: columnFilters.client?.map(String) ?? [],
        chatTypes: columnFilters.type?.map(String) ?? [],
        visibility: columnFilters.is_private?.map(String) ?? [],
      }));
    } else if (extra.action === 'paginate') {
      setFilters(current => ({
        ...current,
        page: paging.current ?? 1,
        page_size: paging.pageSize ?? current.page_size,
      }));
    }
  };

  // 获取客户端图标
  const getClientIcon = (clientType: string) => {
    return clientType === 'bot' ? <RobotOutlined /> : <UserAddOutlined />;
  };

  // 获取客户端标签
  const getClientTag = (chat: Chat) => {
    const clientType = chat.client_type || 'user';
    const displayName = chat.client_display_name || `${clientType}: ${chat.client_id}`;
    
    return (
      <Tag 
        color={clientType === 'bot' ? 'purple' : 'cyan'} 
        icon={getClientIcon(clientType)}
      >
        {displayName}
      </Tag>
    );
  };

  const getChatTypeIcon = (type: string) => {
    switch (type) {
      case 'private':
        return <UserOutlined />;
      case 'group':
        return <TeamOutlined />;
      case 'supergroup':
        return <TeamOutlined />;
      case 'channel':
        return <GlobalOutlined />;
      default:
        return <UserOutlined />;
    }
  };

  const getChatTypeTag = (type: string) => {
    const typeMap = {
      private: { color: 'blue', text: '私聊' },
      group: { color: 'green', text: '群组' },
      supergroup: { color: 'purple', text: '超级群组' },
      channel: { color: 'orange', text: '频道' },
    };
    const config = typeMap[type as keyof typeof typeMap] || { color: 'default', text: type };
    return <Tag color={config.color} icon={getChatTypeIcon(type)}>{config.text}</Tag>;
  };

  const columns: ColumnsType<Chat> = [
    {
      title: '名称',
      key: 'name',
      width: 250,
      render: (_: unknown, record: Chat) => (
        <div style={{ display: 'flex', alignItems: 'center' }}>
          <Avatar 
            src={record.photo} 
            icon={getChatTypeIcon(record.type)}
            size="default"
            style={{ marginRight: '12px' }}
          />
          <div>
            <div style={{ fontWeight: 'bold', color: colors.textPrimary, fontSize: '14px' }}>
              {record.title || record.first_name || '未知聊天'}
            </div>
            {record.username && (
              <div style={{ color: colors.textSecondary, fontSize: '12px' }}>
                @{record.username}
              </div>
            )}
          </div>
        </div>
      ),
    },
    {
      title: 'ID',
      dataIndex: 'id',
      key: 'id',
      width: 120,
      render: (id: string) => (
        <span style={{ color: colors.textSecondary, fontFamily: 'monospace' }}>
          {id}
        </span>
      ),
    },
    {
      title: '类型',
      dataIndex: 'type',
      key: 'type',
      width: 120,
      filters: [
        { text: '私聊', value: 'private' },
        { text: '群组', value: 'group' },
        { text: '超级群组', value: 'supergroup' },
        { text: '频道', value: 'channel' },
      ],
      filteredValue: filters.chatTypes,
      render: (type: string) => getChatTypeTag(type),
    },
    {
      title: '所属客户端',
      key: 'client',
      width: 200,
      filters: chatsData?.clients_info?.map((client: ClientInfo) => ({
        text: client.display_name,
        value: client.client_id
      })) || [],
      filteredValue: filters.clientIds,
      render: (_: unknown, record: Chat) => getClientTag(record),
    },
    {
      title: '成员数',
      dataIndex: 'members_count',
      key: 'members_count',
      width: 100,
      render: (count: number, record: Chat) => {
        if (record.type === 'private') return '-';
        return (
          <span style={{ color: colors.textSecondary }}>
            {count ? count.toLocaleString() : '未知'}
          </span>
        );
      },
    },
    {
      title: '是否私密群组',
      key: 'is_private',
      width: 120,
      filters: [
        { text: '私聊', value: 'private_chat' },
        { text: '公开群组', value: 'public_group' },
        { text: '私密群组', value: 'private_group' },
        { text: '公开频道', value: 'public_channel' },
        { text: '私密频道', value: 'private_channel' },
        { text: '未知', value: 'unknown' },
      ],
      filteredValue: filters.visibility,
      render: (_: unknown, record: Chat) => {
        // 判断是否为私密群组
        const isPrivateGroup = record.type === 'group' || record.type === 'supergroup';
        const hasInviteLink = !!record.invite_link;
        const isPublic = record.username || hasInviteLink;
        
        if (record.type === 'private' || record.type === 'user') {
          return <Tag color="blue" icon={<LockOutlined />}>私聊</Tag>;
        } else if (record.type === 'channel') {
          return isPublic ? 
            <Tag color="green" icon={<UnlockOutlined />}>公开频道</Tag> : 
            <Tag color="orange" icon={<LockOutlined />}>私密频道</Tag>;
        } else if (isPrivateGroup) {
          return isPublic ? 
            <Tag color="green" icon={<UnlockOutlined />}>公开群组</Tag> : 
            <Tag color="red" icon={<LockOutlined />}>私密群组</Tag>;
        }
        
        return <Tag color="default">未知</Tag>;
      },
    },
    {
      title: '操作',
      key: 'actions',
      width: 120,
      render: (_: unknown, record: Chat) => (
        <Space>
          <Link to={chatsApi.generateCreateRuleUrl(record.id, record.title || record.name || record.id, record.client_id, record.client_type)}>设置采集规则</Link>
          <Tooltip title="查看详情">
            <Button
              type="primary"
              size="small"
              onClick={() => {
                setSelectedChat(record);
                setDetailVisible(true);
              }}
            >
              详情
            </Button>
          </Tooltip>
        </Space>
      ),
    },
  ];

  return (
    <div style={{ padding: '24px' }}>
      <Card className="glass-card">
        <div style={{ marginBottom: '16px' }}>
          <Title level={2} style={{ margin: '0 0 16px 0', color: colors.textPrimary }}>聊天管理</Title>
          <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center' }}>
            <Space>
            <Select
              value={filters.clientId}
              onChange={clientId => setFilters(current => ({ ...current, clientId, page: 1 }))}
              style={{ width: 200 }}
              placeholder="选择客户端"
            >
              <Select.Option value="">全部客户端</Select.Option>
              {chatsData?.clients_info?.map((client: ClientInfo) => (
                <Select.Option key={client.client_id} value={client.client_id}>
                  {getClientIcon(client.client_type)} {client.display_name} ({client.chat_count})
                </Select.Option>
              ))}
            </Select>
            <Search
              placeholder="搜索聊天..."
              allowClear
              style={{ width: 250 }}
              onSearch={search => setFilters(current => ({ ...current, search, page: 1 }))}
              prefix={<SearchOutlined />}
            />
            <Button
              icon={<ReloadOutlined />}
              onClick={() => {
                console.log('手动刷新聊天列表');
                refetch();
              }}
              loading={isFetching}
            >
              刷新
            </Button>
            <Button
              type="primary"
              icon={<SyncOutlined />}
              onClick={() => refreshMutation.mutate()}
              loading={refreshMutation.isPending}
            >
              同步聊天
            </Button>
            </Space>
          </div>
        </div>

        <div style={{ marginBottom: '16px', display: 'flex', justifyContent: 'space-between' }}>
          <Space>
            <span style={{ color: colors.textSecondary }}>
              共找到 {pagination?.total || 0} 个聊天
            </span>
          </Space>
          <Space>
            <Upload
              accept=".json"
              showUploadList={false}
              beforeUpload={(file) => {
                const formData = new FormData();
                formData.append('file', file);
                importMutation.mutate(formData);
                return false;
              }}
            >
              <Button
                icon={<ImportOutlined />}
                loading={importMutation.isPending}
              >
                导入
              </Button>
            </Upload>
            <Button
              icon={<ExportOutlined />}
              onClick={() => exportMutation.mutate()}
              loading={exportMutation.isPending}
            >
              导出
            </Button>
          </Space>
        </div>

        <Table
          columns={columns}
          dataSource={chatsData?.chats || []}
          rowKey={chat => `${chat.client_id}:${chat.id}`}
          loading={isFetching}
          onChange={handleTableChange}
          locale={{
            emptyText: (
              <TableEmpty 
                icon="💬"
                title="暂无聊天数据"
                description='点击"同步聊天"获取Telegram聊天列表'
              />
            )
          }}
          pagination={{
            current: filters.page,
            total: pagination?.total || 0,
            pageSize: filters.page_size,
            showSizeChanger: true,
            showQuickJumper: true,
            showTotal: (total) => `共 ${total} 个聊天`,
          }}
          style={{ 
            background: 'transparent',
          }}
        />
      </Card>

      {/* 聊天详情模态框 */}
      {selectedChat && (
        <DetailModal
          visible={detailVisible}
          onClose={() => {
            setDetailVisible(false);
            setSelectedChat(null);
          }}
          title="聊天详情"
          icon={<MessageOutlined />}
          items={createChatDetailItems(selectedChat)}
        />
      )}
    </div>
  );
};

export default ChatsPage;
