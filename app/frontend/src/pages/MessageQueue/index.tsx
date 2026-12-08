import React, { useEffect, useState } from 'react';
import {
    Alert, Button, DatePicker, Descriptions, Drawer, Form, Image, Input, Modal, Select, Space,
    Table, Tag, Tooltip, Typography, Upload, message as notice,
} from 'antd';
import type { UploadFile } from 'antd';
import {
  DeleteOutlined, EditOutlined, EyeOutlined, FileOutlined, PlayCircleOutlined,
  ReloadOutlined, SendOutlined, UndoOutlined, UploadOutlined,
} from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import dayjs from 'dayjs';

import { AssignCategories, CategoryTagsCell } from './Categories';
import { useCategories } from '../../services/categories';
import { deliveryTargetsApi } from '../../services/deliveryTargets';
import { messagesApi, type MessageFilters } from '../../services/messages';
import type { MessageResource, QueuedMessage, QueueMessageStatus } from '../../types/delivery';
import {
  albumTilePlacement, isImageOrVideoFile, isMessageEditable, limitMediaFiles, mediaPreviewKind,
  messageTargetOptions,
} from './helpers';

const { Title, Text, Paragraph, Link } = Typography;

const messageTime = (row: QueuedMessage) => dayjs(row.source_created_at || row.created_at);
const editValues = (row: QueuedMessage) => ({
  text: row.processed_text || '',
  target_ids: row.selected_target_ids,
  source_created_at: messageTime(row),
});

const statusLabels: Record<QueueMessageStatus, { text: string; color: string }> = {
  ingesting: { text: '摄取中', color: 'processing' },
  ingest_failed: { text: '下载失败', color: 'error' },
  pending_review: { text: '已采集', color: 'gold' },
  queued: { text: '待发送', color: 'blue' },
  sending: { text: '发送中', color: 'processing' },
  partially_sent: { text: '部分成功', color: 'orange' },
  sent: { text: '已发送', color: 'success' },
  failed: { text: '失败', color: 'error' },
  rejected: { text: '已拒绝', color: 'default' },
};

const MediaPreview: React.FC<{
  resource: MessageResource;
  editing?: boolean;
  removed?: boolean;
  onToggleRemove?: () => void;
  style?: React.CSSProperties;
}> = ({ resource, editing = false, removed = false, onToggleRemove, style }) => {
  const kind = mediaPreviewKind(resource);
  const previewQuery = useQuery({
    queryKey: ['message-resource-preview', resource.id],
    queryFn: () => messagesApi.preview(resource.preview_url),
    enabled: Boolean(kind),
    staleTime: Infinity,
  });
  const [objectUrl, setObjectUrl] = useState<string>();
  const [imageHovered, setImageHovered] = useState(false);
  const [videoHovered, setVideoHovered] = useState(false);
  const [videoModalOpen, setVideoModalOpen] = useState(false);

  useEffect(() => {
    if (!previewQuery.data) {
      setObjectUrl(undefined);
      return undefined;
    }
    const url = URL.createObjectURL(previewQuery.data);
    setObjectUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [previewQuery.data]);

  return (
    <div style={{
      position: 'relative', height: '100%', minHeight: 0, overflow: 'hidden', background: '#111',
      border: removed ? '2px solid #ff4d4f' : '1px solid var(--color-border-base)', borderRadius: 6,
      opacity: removed ? 0.5 : 1, ...style,
    }}>
      {kind && (
        <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', overflow: 'hidden' }}>
          {previewQuery.isLoading && <Text style={{ color: '#fff' }}>加载预览...</Text>}
          {previewQuery.isError && <Alert type="error" showIcon message="媒体预览加载失败" />}
          {kind === 'image' && objectUrl && (
            <div
              style={{ position: 'absolute', inset: 0 }}
              onMouseEnter={() => setImageHovered(true)}
              onMouseLeave={() => setImageHovered(false)}
            >
              <Image
                src={objectUrl}
                alt={resource.name}
                width="100%"
                height="100%"
                style={{ objectFit: 'cover' }}
                wrapperStyle={{ width: '100%', height: '100%', display: 'block' }}
                preview={{
                  mask: (
                    <Space size={6} style={{ opacity: imageHovered ? 1 : 0, transition: 'opacity 160ms ease' }}>
                      <EyeOutlined />
                      <span>预览</span>
                    </Space>
                  ),
                }}
              />
            </div>
          )}
          {kind === 'video' && objectUrl && (
            <div
              style={{ position: 'absolute', inset: 0 }}
              onMouseEnter={() => setVideoHovered(true)}
              onMouseLeave={() => setVideoHovered(false)}
            >
              <video
                src={objectUrl}
                muted
                playsInline
                preload="metadata"
                style={{ width: '100%', height: '100%', objectFit: 'cover', pointerEvents: 'none' }}
              />
              <button
                type="button"
                aria-label={`播放视频 ${resource.name}`}
                onClick={() => setVideoModalOpen(true)}
                style={{
                  position: 'absolute', inset: 0, border: 0, padding: 0, cursor: 'pointer',
                  display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 6,
                  color: '#fff',
                  background: videoHovered ? 'rgba(0, 0, 0, 0.45)' : 'rgba(0, 0, 0, 0.24)',
                  transition: 'background 160ms ease',
                }}
              >
                <PlayCircleOutlined style={{ fontSize: 38 }} />
                <span style={{ fontSize: 12 }}>播放视频</span>
              </button>
              <Modal
                open={videoModalOpen}
                title={resource.name}
                centered
                footer={null}
                destroyOnClose
                width="min(880px, 92vw)"
                onCancel={() => setVideoModalOpen(false)}
              >
                <video
                  src={objectUrl}
                  controls
                  playsInline
                  autoPlay
                  style={{
                    width: '100%', maxHeight: '72vh', objectFit: 'contain',
                    display: 'block', background: '#000', borderRadius: 6,
                  }}
                />
              </Modal>
            </div>
          )}
        </div>
      )}
      {!kind && <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center' }}><FileOutlined style={{ color: '#fff', fontSize: 36 }} /></div>}
      <div style={{
        position: 'absolute', left: 0, right: editing ? 44 : 0, top: 0, padding: '6px 8px',
        background: 'rgba(0, 0, 0, 0.72)', overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'ellipsis',
      }}>
        <Link href={resource.url} target="_blank" rel="noreferrer" style={{ color: '#fff' }}>{resource.name}</Link>
        <Text style={{ color: 'rgba(255,255,255,0.72)', marginLeft: 6 }}>{(resource.size / 1024 / 1024).toFixed(2)} MB</Text>
      </div>
      {editing && <Tooltip title={removed ? '撤销删除' : '删除附件'}>
        <Button
          type="primary" danger={!removed} shape="circle" size="small"
          icon={removed ? <UndoOutlined /> : <DeleteOutlined />}
          onClick={onToggleRemove}
          style={{ position: 'absolute', top: 8, right: 8 }}
        />
      </Tooltip>}
      {removed && <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', color: '#fff', fontWeight: 600, pointerEvents: 'none' }}>保存后删除</div>}
    </div>
  );
};

const AlbumPreview: React.FC<{
  resources: MessageResource[];
  editing?: boolean;
  removedIds?: number[];
  onToggleRemove?: (resourceId: number) => void;
}> = ({ resources, editing = false, removedIds = [], onToggleRemove }) => {
  return (
    <Image.PreviewGroup>
      <div style={{
        display: 'grid', gridTemplateColumns: 'repeat(12, minmax(0, 1fr))',
        gridAutoRows: resources.length <= 2 ? 'min(360px, 46cqw)' : 'min(250px, 30cqw)',
        gap: 4, maxWidth: resources.length === 1 ? 620 : '100%', containerType: 'inline-size',
      }}>
        {resources.map((resource, index) => <MediaPreview
          key={resource.id}
          resource={resource}
          editing={editing}
          removed={removedIds.includes(resource.id)}
          onToggleRemove={() => onToggleRemove?.(resource.id)}
          style={albumTilePlacement(resources.length, index)}
        />)}
      </div>
    </Image.PreviewGroup>
  );
};

const MessageQueuePage: React.FC = () => {
  const queryClient = useQueryClient();
  const [filters, setFilters] = useState<MessageFilters>({ page: 1, page_size: 20 });
  const [selected, setSelected] = useState<React.Key[]>([]);
  const [detailId, setDetailId] = useState<number>();
  const [editing, setEditing] = useState(false);
  const [removedResourceIds, setRemovedResourceIds] = useState<number[]>([]);
  const [newFiles, setNewFiles] = useState<UploadFile[]>([]);
  const [form] = Form.useForm();

  const listQuery = useQuery({
    queryKey: ['messages', filters],
    queryFn: () => messagesApi.list(filters),
    refetchInterval: query => query.state.data?.messages.some(row => row.status === 'ingesting') ? 5000 : false,
  });

  const pagination = listQuery.data?.pagination;
  useEffect(() => {
    if (pagination) {
      const lastPage = Math.max(1, Math.ceil(pagination.total / pagination.page_size));
      if ((filters.page || 1) > lastPage) {
        setFilters(current => ({ ...current, page: lastPage }));
      }
    }
  }, [pagination, filters.page]);
  const categories = useCategories();
  const [assignRow, setAssignRow] = useState<QueuedMessage>();
  const [assignIds, setAssignIds] = useState<number[]>();
  const sources = useQuery({ queryKey: ['message-sources'], queryFn: messagesApi.sources });
  const targetsQuery = useQuery({ queryKey: ['delivery-targets'], queryFn: deliveryTargetsApi.list });
  const detailQuery = useQuery({
    queryKey: ['message', detailId],
    queryFn: () => messagesApi.get(detailId!),
    enabled: Boolean(detailId),
    refetchInterval: query => !editing && query.state.data?.status === 'ingesting' ? 5000 : false,
  });

  useEffect(() => {
    if (detailQuery.data) {
      form.setFieldsValue(editValues(detailQuery.data));
      setRemovedResourceIds([]);
      setNewFiles([]);
    }
  }, [detailQuery.data, form]);

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['messages'] });
    queryClient.invalidateQueries({ queryKey: ['message', detailId] });
    queryClient.invalidateQueries({ queryKey: ['message-sources'] });
    queryClient.invalidateQueries({ queryKey: ['queue-stats'] });
  };
  const openMessage = (id: number, edit = false) => {
    setRemovedResourceIds([]);
    setNewFiles([]);
    setEditing(edit);
    setDetailId(id);
  };
  const action = useMutation({
    mutationFn: async ({ id, kind }: { id: number; kind: 'approve' | 'reject' | 'retry' | 'delete' }) => {
      if (kind === 'approve') return messagesApi.approve(id);
      if (kind === 'reject') return messagesApi.reject(id);
      if (kind === 'retry') return messagesApi.retry(id);
      return messagesApi.remove(id);
    },
    onSuccess: () => { notice.success('操作成功'); refresh(); },
    onError: (error: Error) => notice.error(error.message),
  });
  const save = useMutation({
    mutationFn: async ({ values, push }: { values: ReturnType<typeof editValues>; push: boolean }) => {
      await messagesApi.edit(detailId!, {
        text: values.text,
        source_created_at: detailQuery.data && !values.source_created_at.isSame(messageTime(detailQuery.data), 'second')
          ? values.source_created_at.format('YYYY-MM-DDTHH:mm:ss') : undefined,
        target_ids: values.target_ids || [],
        remove_resource_ids: removedResourceIds,
        files: newFiles
          .map(file => file.originFileObj)
          .filter((file): file is NonNullable<typeof file> => Boolean(file)),
        push,
      });
    },
    onSuccess: (_, variables) => {
      notice.success(variables.push ? '消息已更新并加入发送队列' : '消息已更新');
      setEditing(false);
      setRemovedResourceIds([]);
      setNewFiles([]);
      refresh();
    },
    onError: (error: Error) => notice.error(error.message),
  });
  const submitEdit = async (push: boolean) => {
    try {
      const values = await form.validateFields();
      if (push && !values.target_ids?.length) { form.setFields([{ name: "target_ids", errors: ["请选择发送目标"] }]); return; }
      save.mutate({ values, push });
    } catch {
      // Form.Item renders field-level validation feedback.
    }
  };
  const bulk = useMutation({
    mutationFn: (kind: 'approve' | 'reject' | 'retry' | 'delete') =>
      messagesApi.bulk(selected.map(Number), kind),
    onSuccess: result => {
      if (result.failed.length) notice.warning(`${result.succeeded.length} 条成功，${result.failed.length} 条失败`);
      else notice.success(`已处理 ${result.succeeded.length} 条消息`);
      setSelected([]);
      refresh();
    },
    onError: (error: Error) => notice.error(error.message),
  });

  const confirmDelete = (id: number) => Modal.confirm({
    title: '删除消息及缓存资源？',
    content: '投递记录和附件文件会一并删除，所有公开资源链接将立即失效。',
    okText: '删除', okButtonProps: { danger: true }, cancelText: '取消',
    onOk: () => action.mutateAsync({ id, kind: 'delete' }),
  });
  const deduplicate = useMutation({
    mutationFn: messagesApi.deduplicateResources,
    onSuccess: ({ merged, removed_images, saved_bytes, skipped }) => {
      const summary = merged || removed_images
        ? `已移除 ${removed_images} 张消息内重复图片，合并 ${merged} 份缓存文件，释放 ${saved_bytes.toLocaleString()} 字节`
        : '没有发现重复图片或缓存文件';
      if (skipped) notice.warning(`${summary}，跳过 ${skipped} 份不可处理的文件`);
      else notice.success(summary);
      refresh();
    },
    onError: (error: Error) => notice.error(error.message),
  });

  const columns = [
    { title: '状态', dataIndex: 'status', width: 100, render: (value: QueueMessageStatus) => <Tag color={statusLabels[value]?.color}>{statusLabels[value]?.text || value}</Tag> },
    {
      title: '外链分类',
      width: 220,
      render: (_: unknown, row: QueuedMessage) => (
        <CategoryTagsCell categories={row.categories} onManage={() => setAssignRow(row)} />
      ),
    },
    { title: '规则', dataIndex: 'rule_name', width: 150 },
    { title: '来源', width: 190, render: (_: unknown, row: QueuedMessage) => <div>{row.source_chat_name || row.source_chat_id}<br /><Text type="secondary">#{row.source_message_id}</Text></div> },
    { title: '类型', dataIndex: 'message_type', width: 90, render: (value: string) => value === 'album' ? '相册' : value },
    { title: '最终文本', dataIndex: 'processed_text', ellipsis: true },
    { title: '资源', dataIndex: 'resources', width: 70, render: (value: QueuedMessage['resources']) => value.length },
    { title: '消息时间', width: 170, render: (_, row: QueuedMessage) => messageTime(row).format('YYYY-MM-DD HH:mm:ss') },
    {
      title: '操作', width: 330, fixed: 'right' as const,
      render: (_: unknown, row: QueuedMessage) => (
        <Space size="small">
          <Button size="small" onClick={() => openMessage(row.id)}>详情</Button>
          {isMessageEditable(row) && <Button size="small" icon={<EditOutlined />} onClick={() => openMessage(row.id, true)}>编辑 / 发送</Button>}
          <Button size="small" onClick={() => setAssignRow(row)}>外链分类</Button>
          {['failed', 'partially_sent', 'ingest_failed'].includes(row.status) && <Button size="small" icon={<ReloadOutlined />} onClick={() => action.mutate({ id: row.id, kind: 'retry' })}>重试</Button>}
          {row.status !== 'sending' && <Button size="small" danger icon={<DeleteOutlined />} onClick={() => confirmDelete(row.id)} />}
        </Space>
      ),
    },
  ];

  const detail = detailQuery.data;
  const editable = isMessageEditable(detail);
  const retainedMediaCount = detail?.resources.filter(
    resource => !removedResourceIds.includes(resource.id) && Boolean(mediaPreviewKind(resource)),
  ).length || 0;
  const selectedMediaCount = newFiles.filter(isImageOrVideoFile).length;
  const mediaCount = retainedMediaCount + selectedMediaCount;
  const handleNewFiles = (fileList: UploadFile[]) => {
    const { accepted, rejectedCount } = limitMediaFiles(retainedMediaCount, fileList);
    setNewFiles(accepted);
    if (rejectedCount) notice.warning('一条消息最多包含9个图片或视频附件');
  };
  const toggleResourceRemoval = (resourceId: number) => {
    const resource = detail?.resources.find(item => item.id === resourceId);
    setRemovedResourceIds(value => {
      if (value.includes(resourceId)) {
        if (resource && mediaPreviewKind(resource) && mediaCount >= 9) {
          notice.warning('一条消息最多包含9个图片或视频附件');
          return value;
        }
        return value.filter(id => id !== resourceId);
      }
      return [...value, resourceId];
    });
  };

  return (
    <div>
      <Space style={{ width: '100%', justifyContent: 'space-between', marginBottom: 16 }}>
        <Title level={2} style={{ margin: 0 }}>消息列表</Title>
        <Space>
          <Tooltip title="每条消息保留首张相同图片。移除的副本附件链接将失效，同时合并重复缓存文件。">
            <Button loading={deduplicate.isPending} onClick={() => deduplicate.mutate()}>一键资源去重</Button>
          </Tooltip>
          <Button icon={<ReloadOutlined />} onClick={() => refresh()}>刷新</Button>
        </Space>
      </Space>
      {assignRow && <AssignCategories key={assignRow.id} row={assignRow} onClose={() => setAssignRow(undefined)} />}
      {assignIds && <AssignCategories messageIds={assignIds} onClose={() => setAssignIds(undefined)} />}
      <Form layout="inline" style={{ marginBottom: 16, rowGap: 10 }}>
        <Form.Item><Select allowClear showSearch optionFilterProp="label" placeholder="采集来源" style={{ width: 240 }}
          options={sources.data?.map(s => ({ value: JSON.stringify([s.client_id, s.id]), label: s.name + ' · ' + s.client_id }))}
          onChange={key => { const [client_id, source_chat_id] = key ? JSON.parse(key) : []; setFilters(v => ({ ...v, client_id, source_chat_id, page: 1 })); }} /></Form.Item>
        <Form.Item><Select allowClear showSearch optionFilterProp="label" placeholder="搜索外链分类" style={{ width: 180 }}
          value={filters.category_id} options={categories.data?.map(c => ({ value: c.id, label: c.name }))}
          onChange={category_id => setFilters(v => ({ ...v, category_id, page: 1 }))} /></Form.Item>
        <Form.Item><Input.Search allowClear placeholder="关键词、来源或发送者" onSearch={search => setFilters(value => ({ ...value, search: search.trim() || undefined, page: 1 }))} /></Form.Item>
        <Form.Item><Select allowClear placeholder="状态" value={filters.status} style={{ width: 130 }} onChange={status => setFilters(value => ({ ...value, status, page: 1 }))} options={Object.entries(statusLabels).map(([value, item]) => ({ value, label: item.text }))} /></Form.Item>
        <Form.Item><Select allowClear placeholder="消息类型" style={{ width: 130 }} onChange={message_type => setFilters(value => ({ ...value, message_type, page: 1 }))} options={['text', 'album', 'photo', 'video', 'document', 'audio', 'voice', 'sticker', 'animation', 'webpage'].map(value => ({ value, label: value === 'album' ? '相册' : value }))} /></Form.Item>
        <Form.Item><DatePicker.RangePicker onChange={dates => setFilters(value => ({ ...value, page: 1, start_date: dates?.[0]?.startOf('day').toISOString(), end_date: dates?.[1]?.endOf('day').toISOString() }))} /></Form.Item>
      </Form>
      {listQuery.isError && <Alert type="error" showIcon style={{ marginBottom: 16 }} message={listQuery.error.message} />}
      {selected.length > 0 && <Space style={{ marginBottom: 12 }}>
        <Text>已选择 {selected.length} 条</Text>
        <Button onClick={() => setAssignIds(selected.map(Number))}>批量修改分类</Button>
        <Button onClick={() => bulk.mutate('retry')}>批量重试</Button>
        <Button danger onClick={() => Modal.confirm({ title: '批量删除消息？', content: '缓存资源和公开链接也会被删除。', okButtonProps: { danger: true }, onOk: () => bulk.mutateAsync('delete') })}>批量删除</Button>
      </Space>}
      <Table rowKey="id" loading={listQuery.isLoading} dataSource={listQuery.data?.messages || []} columns={columns} scroll={{ x: 1200 }} rowSelection={{ selectedRowKeys: selected, onChange: setSelected }} pagination={{ current: filters.page, pageSize: filters.page_size, total: listQuery.data?.pagination.total, showSizeChanger: true, onChange: (page, page_size) => setFilters(value => ({ ...value, page, page_size })) }} />

      <Drawer title={detail ? `消息 #${detail.id}` : '消息详情'} open={Boolean(detailId)} width="min(880px, 100vw)" onClose={() => { setDetailId(undefined); setEditing(false); setRemovedResourceIds([]); setNewFiles([]); }} extra={editable && <Button icon={<EditOutlined />} onClick={() => { if (editing && detail) { setRemovedResourceIds([]); setNewFiles([]); form.setFieldsValue(editValues(detail)); } setEditing(value => !value); }}>{editing ? '取消编辑' : '编辑'}</Button>}>
        {detail && <>
          <Descriptions column={2} size="small" bordered>
            <Descriptions.Item label="状态"><Tag color={statusLabels[detail.status]?.color}>{statusLabels[detail.status]?.text || detail.status}</Tag></Descriptions.Item>
            <Descriptions.Item label="规则">{detail.rule_name}</Descriptions.Item>
            <Descriptions.Item label="来源">{detail.source_chat_name || detail.source_chat_id}</Descriptions.Item>
            <Descriptions.Item label="消息 ID">{detail.source_message_id}</Descriptions.Item>
            <Descriptions.Item label="消息时间">{messageTime(detail).format('YYYY-MM-DD HH:mm:ss')}</Descriptions.Item>
            <Descriptions.Item label="发送者">{detail.sender_name || detail.sender_username || detail.sender_id || '-'}</Descriptions.Item>
            <Descriptions.Item label="外链分类" span={2}>
              <Space wrap size={[6, 6]} align="center">
                {detail.categories.length
                  ? detail.categories.map(c => <Tag key={c.id} style={{ marginInlineEnd: 0 }}>{c.name}</Tag>)
                  : <Text type="secondary">未分类</Text>}
                <Button size="small" type="link" style={{ padding: 0, height: 'auto' }} onClick={() => setAssignRow(detail)}>
                  管理分类
                </Button>
              </Space>
            </Descriptions.Item>
          </Descriptions>
          {editing ? <Form form={form} layout="vertical" style={{ marginTop: 20 }}>
            <Form.Item label="消息时间" name="source_created_at" rules={[{ required: true, message: '请选择消息时间' }]}>
              <DatePicker showTime allowClear={false} format="YYYY-MM-DD HH:mm:ss" />
            </Form.Item>
            <Form.Item label="最终文本" name="text"><Input.TextArea rows={8} /></Form.Item>
            <Form.Item label="发送目标" name="target_ids"><Select mode="multiple" optionFilterProp="label" placeholder="选择预设发送目标" options={messageTargetOptions(targetsQuery.data || [])} /></Form.Item>
            <Title level={5}>现有附件 · {detail.resources.length}</Title>
            {detail.resources.length ? <AlbumPreview resources={detail.resources} editing removedIds={removedResourceIds} onToggleRemove={toggleResourceRemoval} /> : <Text type="secondary">无附件</Text>}
            <Space align="baseline" style={{ marginTop: 20 }}>
              <Title level={5} style={{ margin: 0 }}>新增附件</Title>
              <Text type="secondary">图片/视频 {mediaCount}/9</Text>
            </Space>
            <Upload multiple beforeUpload={() => false} fileList={newFiles} onChange={({ fileList }) => handleNewFiles(fileList)}>
              <Button icon={<UploadOutlined />}>添加附件</Button>
            </Upload>
            <Space style={{ marginTop: 16 }}>
              <Button onClick={() => submitEdit(false)} loading={save.isPending}>保存</Button>
              <Button type="primary" icon={<SendOutlined />} disabled={detail.status === "ingest_failed"} onClick={() => submitEdit(true)} loading={save.isPending}>保存并推送</Button>
            </Space>
          </Form> : <div style={{ marginTop: 20 }}><Text strong>最终文本</Text><Paragraph style={{ whiteSpace: 'pre-wrap', marginTop: 8 }}>{detail.processed_text || '(空)'}</Paragraph></div>}
          {detail.error_message && <Paragraph type="danger">{detail.error_message}</Paragraph>}
          {!editing && <><Title level={5}>{detail.resources.length > 1 ? '相册' : '附件'} · {detail.resources.length}</Title>
          {detail.resources.length ? <AlbumPreview resources={detail.resources} /> : <Text type="secondary">无附件</Text>}</>}
          <Title level={5} style={{ marginTop: 20 }}>投递记录</Title>
          <Table size="small" rowKey="id" pagination={false} dataSource={detail.deliveries || []} columns={[
            { title: '目标', dataIndex: 'target_name' }, { title: '类型', dataIndex: 'target_type' },
            { title: '状态', dataIndex: 'status', render: value => <Tag>{value}</Tag> },
            { title: '尝试', dataIndex: 'attempt_count' }, { title: '错误', dataIndex: 'last_error', ellipsis: true },
          ]} />
        </>}
      </Drawer>
    </div>
  );
};

export default MessageQueuePage;
