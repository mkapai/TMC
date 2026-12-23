import { useState } from 'react';
import {
  Alert, Avatar, Button, Form, Input, Modal, Popconfirm, Radio, Space, Table, Tag, Typography, message,
} from 'antd';
import { CopyOutlined, LinkOutlined } from '@ant-design/icons';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../services/api';
import { categoriesPath as base, useCategories, type Category } from '../../services/categories';

type Settings = Pick<Category, 'name' | 'display_name' | 'avatar_url'>;

const copyText = async (text: string) => {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const textarea = document.createElement('textarea');
  textarea.value = text;
  textarea.style.position = 'fixed';
  textarea.style.opacity = '0';
  document.body.appendChild(textarea);
  textarea.select();
  const ok = document.execCommand('copy');
  document.body.removeChild(textarea);
  if (!ok) {
    throw new Error('复制失败');
  }
};

export default function ExternalCategoriesPage() {
  const [editor, setEditor] = useState<Category | 'new' | null>(null);
  const [shareTarget, setShareTarget] = useState<Category | null>(null);
  const [shareMode, setShareMode] = useState<'random' | 6 | 7 | 8 | 'custom'>('random');
  const [shareCode, setShareCode] = useState('');
  const invalidCode = shareMode === 'custom' && !/^[0-9]{6,8}$/.test(shareCode);
  const [pendingKey, setPendingKey] = useState<string | null>(null);
  const [form] = Form.useForm<Settings>();
  const watchedName = Form.useWatch('name', form);
  const watchedDisplayName = Form.useWatch('display_name', form);
  const watchedAvatarUrl = Form.useWatch('avatar_url', form);
  const categories = useCategories();
  const client = useQueryClient();

  const action = useMutation({
    mutationFn: async ({ run }: { key: string; run: () => Promise<unknown>; successText?: string }) => run(),
    onMutate: ({ key }) => setPendingKey(key),
    onSuccess: (_, variables) => {
      client.invalidateQueries({ queryKey: ['categories'] });
      client.invalidateQueries({ queryKey: ['messages'] });
      if (variables.successText) {
        message.success(variables.successText);
      }
    },
    onError: (error: Error) => message.error(error.message),
    onSettled: () => setPendingKey(null),
  });

  const openEditor = (item: Category | 'new') => {
    form.resetFields();
    form.setFieldsValue(item === 'new' ? { name: '', display_name: null, avatar_url: null } : item);
    setEditor(item);
  };

  const save = (values: Settings) => {
    if (!editor) return;
    const payload = {
      name: values.name.trim(),
      display_name: values.display_name?.trim() || null,
      avatar_url: values.avatar_url?.trim() || null,
    };
    const isNew = editor === 'new';
    action.mutate(
      {
        key: isNew ? 'create' : `save-${editor.id}`,
        run: () => (isNew ? api.post(base, payload) : api.put(base + '/' + editor.id, payload)),
        successText: isNew ? '外链分类已创建' : '外链分类已保存',
      },
      { onSuccess: () => setEditor(null) },
    );
  };

  const generateLink = () => {
    if (!shareTarget || invalidCode) return;
    const payload = shareMode === 'custom' ? { code: shareCode }
      : shareMode === 'random' ? {} : { digits: shareMode };
    action.mutate({
      key: `share-${shareTarget.id}`,
      run: () => api.post(base + '/' + shareTarget.id + '/share', payload),
      successText: '外链已生成',
    }, { onSuccess: () => setShareTarget(null) });
  };

  const handleCopyLink = async (url: string) => {
    try {
      await copyText(new URL(url, location.href).href);
      message.success('外链地址已复制到剪贴板');
    } catch {
      message.error('复制链接失败，请手动打开外链复制');
    }
  };

  const previewTitle = (watchedDisplayName?.trim() || watchedName?.trim() || '分类名称');
  const previewAvatar = watchedAvatarUrl?.trim();

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 16 }}>
        <Typography.Title level={2} style={{ margin: 0 }}>外链分类</Typography.Title>
        <Button type="primary" onClick={() => openEditor('new')}>创建外链分类</Button>
      </div>
      {categories.isError && <Alert type="error" showIcon style={{ marginBottom: 16 }} message={categories.error.message} />}
      <Table<Category>
        rowKey="id"
        dataSource={categories.data}
        loading={categories.isLoading}
        pagination={{ pageSize: 10, hideOnSinglePage: true }}
        scroll={{ x: 760 }}
        locale={{ emptyText: '暂无外链分类' }}
        columns={[
          { title: '分类名称', dataIndex: 'name' },
          {
            title: '外链显示名称',
            render: (_, item) => {
              const display = item.display_name || item.name;
              return (
                <Space>
                  <Avatar src={item.avatar_url || undefined}>{Array.from(display)[0]}</Avatar>
                  <span>{display}</span>
                </Space>
              );
            },
          },
          {
            title: '外链状态',
            width: 110,
            render: (_, item) => (item.url ? <Tag color="green">已开启</Tag> : <Tag>未开启</Tag>),
          },
          {
            title: '操作',
            width: 360,
            render: (_, item) => (
              <Space wrap size="small">
                <Button size="small" onClick={() => openEditor(item)}>编辑</Button>
                {item.url ? (
                  <>
                    <Button
                      size="small"
                      icon={<LinkOutlined />}
                      href={item.url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      预览外链
                    </Button>
                    <Button
                      size="small"
                      icon={<CopyOutlined />}
                      onClick={() => handleCopyLink(item.url!)}
                    >
                      复制链接
                    </Button>
                    <Popconfirm
                      title="关闭后原外链将立即失效，再次开启会生成新链接，确认关闭？"
                      onConfirm={() =>
                        action.mutate({
                          key: `unshare-${item.id}`,
                          run: () => api.delete(base + '/' + item.id + '/share'),
                          successText: '外链已关闭',
                        })
                      }
                    >
                      <Button size="small" loading={pendingKey === `unshare-${item.id}`}>
                        关闭外链
                      </Button>
                    </Popconfirm>
                  </>
                ) : (
                  <Button
                    size="small"
                    type="primary"
                    ghost
                    loading={pendingKey === `share-${item.id}`}
                    onClick={() => {
                      setShareMode('random');
                      setShareCode('');
                      setShareTarget(item);
                    }}
                  >
                    生成外链
                  </Button>
                )}
                <Popconfirm
                  title="删除分类并关闭外链？消息会保留。"
                  onConfirm={() =>
                    action.mutate({
                      key: `delete-${item.id}`,
                      run: () => api.delete(base + '/' + item.id),
                      successText: '外链分类已删除',
                    })
                  }
                >
                  <Button type="text" size="small" danger loading={pendingKey === `delete-${item.id}`}>
                    删除
                  </Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />
      <Modal
        open={!!shareTarget}
        title={`为「${shareTarget?.name ?? ''}」生成外链`}
        okText="生成外链"
        cancelText="取消"
        okButtonProps={{ disabled: invalidCode }}
        confirmLoading={pendingKey === `share-${shareTarget?.id}`}
        onOk={generateLink}
        onCancel={() => setShareTarget(null)}
      >
        <Radio.Group
          value={shareMode}
          onChange={(event) => setShareMode(event.target.value)}
          optionType="button"
          options={[
            { label: '随机 6～8 位', value: 'random' },
            { label: '6 位', value: 6 },
            { label: '7 位', value: 7 },
            { label: '8 位', value: 8 },
            { label: '自定义', value: 'custom' },
          ]}
        />
        {shareMode === 'custom' && (
          <Form.Item
            style={{ marginTop: 16 }}
            validateStatus={shareCode && invalidCode ? 'error' : undefined}
            help="请输入 6～8 位数字，已使用过的号码不能重复使用。"
          >
            <Input
              addonBefore="/s/"
              aria-label="自定义外链号码"
              inputMode="numeric"
              value={shareCode}
              onChange={(event) => setShareCode(event.target.value)}
              onPressEnter={generateLink}
            />
          </Form.Item>
        )}
      </Modal>
      <Modal
        open={editor !== null}
        forceRender
        title={editor === 'new' ? '创建外链分类' : '编辑外链分类'}
        okText="保存"
        cancelText="取消"
        confirmLoading={pendingKey === 'create' || (editor !== null && editor !== 'new' && pendingKey === `save-${editor.id}`)}
        onCancel={() => setEditor(null)}
        onOk={() => form.submit()}
      >
        <div
          style={{
            display: 'flex', alignItems: 'center', gap: 12, padding: '10px 12px', marginBottom: 16,
            borderRadius: 8, border: '1px solid var(--color-border-light)',
            background: 'var(--color-bg-secondary)',
          }}
        >
          <Avatar size={38} src={previewAvatar && /^https?:\/\//i.test(previewAvatar) ? previewAvatar : undefined}>
            {Array.from(previewTitle)[0]}
          </Avatar>
          <div style={{ minWidth: 0 }}>
            <Typography.Text strong ellipsis style={{ display: 'block' }}>{previewTitle}</Typography.Text>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>外链页面头部预览</Typography.Text>
          </div>
        </div>
        <Form form={form} layout="vertical" onFinish={save}>
          <Form.Item name="name" label="分类名称" rules={[{ required: true, whitespace: true, message: '请输入分类名称' }]}>
            <Input maxLength={100} />
          </Form.Item>
          <Form.Item name="display_name" label="外链显示名称">
            <Input maxLength={100} placeholder="默认使用分类名称" />
          </Form.Item>
          <Form.Item
            name="avatar_url"
            label="外链头像地址"
            rules={[
              { type: 'url', message: '请输入有效的图片地址' },
              { pattern: /^https?:\/\//i, message: '图片地址须以 http:// 或 https:// 开头' },
            ]}
          >
            <Input maxLength={2048} placeholder="填写图片网址，留空显示名称首字" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
