import { useState } from 'react';
import { Button, Form, Input, InputNumber, Modal, Popconfirm, Select, Space, Table, Typography, message } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { proxiesApi, type ProxyConfig, type SavedProxy } from '../../services/proxies';

export default function ProxyManagement() {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<SavedProxy>();
  const [form] = Form.useForm<ProxyConfig>();
  const cache = useQueryClient();
  const proxies = useQuery({ queryKey: ['proxies'], queryFn: proxiesApi.list, refetchInterval: 10000 });
  const refresh = () => cache.invalidateQueries({ queryKey: ['proxies'] });
  const onError = (error: Error) => message.error(error.message);
  const save = useMutation({
    mutationFn: (values: ProxyConfig) => editing ? proxiesApi.update(editing.id, values) : proxiesApi.create(values),
    onSuccess: () => { setOpen(false); refresh(); message.success('代理已保存'); }, onError,
  });
  const remove = useMutation({ mutationFn: proxiesApi.remove, onSuccess: refresh, onError });
  const test = useMutation({ mutationFn: proxiesApi.test, onSuccess: () => message.success('代理连接成功'), onError, retry: false });
  const showForm = (proxy?: SavedProxy) => {
    setEditing(proxy);
    form.resetFields();
    form.setFieldsValue(proxy ? { ...proxy, username: proxy.username || undefined, password: undefined } : { protocol: 'socks5', port: 1080 });
    setOpen(true);
  };
  return <div style={{ padding: 24 }}>
    <Space style={{ width: '100%', justifyContent: 'space-between', marginBottom: 16 }}>
      <Typography.Title level={2} style={{ margin: 0 }}>代理管理</Typography.Title>
      <Button type="primary" onClick={() => showForm()}>新增代理</Button>
    </Space>
    <Table<SavedProxy> rowKey="id" dataSource={proxies.data} loading={proxies.isLoading} scroll={{ x: 750 }} columns={[
      { title: '代理名称', dataIndex: 'name' },
      { title: '协议', render: (_, p) => p.protocol.toUpperCase() },
      { title: '地址', render: (_, p) => (p.host.includes(':') ? '[' + p.host + ']' : p.host) + ':' + p.port },
      { title: '关联客户端', render: (_, p) => p.clients.join('、') || '未使用' },
      { title: '操作', render: (_, p) => <Space>
        <Button size="small" onClick={() => showForm(p)}>编辑</Button>
        <Button size="small" loading={test.isPending && test.variables === p.id} onClick={() => test.mutate(p.id)}>测试</Button>
        <Popconfirm title="删除这个代理？" disabled={!!p.clients.length} onConfirm={() => remove.mutate(p.id)}>
          <Button size="small" danger disabled={!!p.clients.length}>删除</Button>
        </Popconfirm>
      </Space> },
    ]} />
    <Modal forceRender open={open} title={editing ? '编辑代理' : '新增代理'} onCancel={() => setOpen(false)}
      onOk={() => form.submit()} confirmLoading={save.isPending}>
      <Form form={form} layout="vertical" onFinish={values => save.mutate(values)}>
        <Form.Item label="代理名称" name="name" rules={[{ required: true, whitespace: true }]}><Input maxLength={100} /></Form.Item>
        <Form.Item label="协议" name="protocol" rules={[{ required: true }]}><Select options={['socks5','socks4','http'].map(v => ({ value: v, label: v.toUpperCase() }))} /></Form.Item>
        <Form.Item label="主机" name="host" rules={[{ required: true, whitespace: true }]}><Input placeholder="域名或 IP 地址" /></Form.Item>
        <Form.Item label="端口" name="port" rules={[{ required: true, type: 'number', min: 1, max: 65535 }]}><InputNumber min={1} max={65535} precision={0} /></Form.Item>
        <Form.Item label="用户名" name="username"><Input autoComplete="off" /></Form.Item>
        <Form.Item label="密码" name="password"><Input.Password autoComplete="new-password" placeholder={editing?.has_password ? '已设置，未修改时沿用' : '可选'} /></Form.Item>
      </Form>
    </Modal>
  </div>;
}
