import { useState } from 'react';
import { Alert, Avatar, Button, Form, Input, Modal, Popconfirm, Space, Table, Tag, Typography, message } from 'antd';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../services/api';
import { categoriesPath as base, useCategories, type Category } from '../../services/categories';

type Settings = Pick<Category, 'name' | 'display_name' | 'avatar_url'>;

export default function ExternalCategoriesPage() {
  const [editor, setEditor] = useState<Category | 'new' | null>(null);
  const [form] = Form.useForm<Settings>();
  const categories = useCategories();
  const client = useQueryClient();
  const action = useMutation({
    mutationFn: (run: () => Promise<unknown>) => run(),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ['categories'] });
      client.invalidateQueries({ queryKey: ['messages'] });
    },
    onError: (error: Error) => message.error(error.message),
  });

  const openEditor = (item: Category | 'new') => {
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
    action.mutate(() => editor === 'new' ? api.post(base, payload) : api.put(base + '/' + editor.id, payload), {
      onSuccess: () => setEditor(null),
    });
  };

  return (
    <div style={{ padding: 24 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 16 }}>
        <Typography.Title level={2} style={{ margin: 0 }}>外链分类</Typography.Title>
        <Button type="primary" onClick={() => openEditor('new')}>创建外链分类</Button>
      </div>
      {categories.isError && <Alert type="error" showIcon message={categories.error.message} />}
      <Table<Category> rowKey="id" dataSource={categories.data} loading={categories.isLoading}
        pagination={{ pageSize: 10, hideOnSinglePage: true }} scroll={{ x: 680 }}
        locale={{ emptyText: '暂无外链分类' }} columns={[
          { title: '分类名称', dataIndex: 'name' },
          { title: '外链显示名称', render: (_, item) => {
            const display = item.display_name || item.name;
            return <Space><Avatar src={item.avatar_url || undefined}>{Array.from(display)[0]}</Avatar>{display}</Space>;
          } },
          { title: '外链状态', render: (_, item) => item.url ? <Tag color="green">已开启</Tag> : <Tag>未开启</Tag> },
          { title: '操作', render: (_, item) => <Space wrap>
            <Button size="small" onClick={() => openEditor(item)}>编辑</Button>
            {item.url ? <>
              <Typography.Link target="_blank" rel="noreferrer" href={item.url}>打开外链</Typography.Link>
              <Typography.Text copyable={{ text: new URL(item.url, location.href).href }}>复制链接</Typography.Text>
              <Button size="small" onClick={() => action.mutate(() => api.delete(base + '/' + item.id + '/share'))}>关闭外链</Button>
            </> : <Button size="small" onClick={() => action.mutate(() => api.post(base + '/' + item.id + '/share'))}>生成外链</Button>}
            <Popconfirm title="删除分类并关闭外链？消息会保留。" onConfirm={() => action.mutate(() => api.delete(base + '/' + item.id))}>
              <Button type="text" size="small" danger>删除</Button>
            </Popconfirm>
          </Space> },
        ]} />
      <Modal open={editor !== null} forceRender title={editor === 'new' ? '创建外链分类' : '编辑外链分类'}
        okText="保存" cancelText="取消" confirmLoading={action.isPending}
        onCancel={() => setEditor(null)} onOk={() => form.submit()}>
        <Form form={form} layout="vertical" onFinish={save}>
          <Form.Item name="name" label="分类名称" rules={[{ required: true, whitespace: true, message: '请输入分类名称' }]}>
            <Input maxLength={100} />
          </Form.Item>
          <Form.Item name="display_name" label="外链显示名称">
            <Input maxLength={100} placeholder="默认使用分类名称" />
          </Form.Item>
          <Form.Item name="avatar_url" label="外链头像地址" rules={[
            { type: 'url', message: '请输入有效的图片地址' },
            { pattern: /^https?:\/\//i, message: '图片地址须以 http:// 或 https:// 开头' },
          ]}>
            <Input maxLength={2048} placeholder="填写图片网址，留空显示名称首字" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
