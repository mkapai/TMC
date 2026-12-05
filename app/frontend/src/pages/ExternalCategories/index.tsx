import { useState } from 'react';
import { Button, Input, List, Popconfirm, Space, Typography, message } from 'antd';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../services/api';
import { categoriesPath as base, useCategories } from '../../services/categories';

export default function ExternalCategoriesPage() {
  const [name, setName] = useState('');
  const categories = useCategories();
  const client = useQueryClient();
  const action = useMutation({
    mutationFn: (run: () => Promise<unknown>) => run(),
    onSuccess: () => {
      setName('');
      client.invalidateQueries({ queryKey: ['categories'] });
      client.invalidateQueries({ queryKey: ['messages'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const create = () => {
    if (name.trim()) action.mutate(() => api.post(base, { name: name.trim() }));
  };
  return (
    <div style={{ padding: 24 }}>
      <Typography.Title level={2}>外链分类</Typography.Title>
      <Space.Compact style={{ width: '100%', maxWidth: 480 }}>
        <Input placeholder="新外链分类名称" value={name} maxLength={100} onChange={e => setName(e.target.value)} onPressEnter={create} />
        <Button onClick={create} disabled={!name.trim()} loading={action.isPending}>创建外链分类</Button>
      </Space.Compact>
      <List dataSource={categories.data} loading={categories.isLoading} locale={{ emptyText: '暂无外链分类' }}
        renderItem={item => <List.Item><Space wrap>
          <Typography.Text strong>{item.name}</Typography.Text>
          {item.url ? <>
            <Typography.Link target="_blank" rel="noreferrer" href={item.url}>打开外链</Typography.Link>
            <Typography.Text copyable={{ text: new URL(item.url, location.href).href }}>复制链接</Typography.Text>
            <Button size="small" onClick={() => action.mutate(() => api.delete(base + '/' + item.id + '/share'))}>关闭外链</Button>
          </> : <Button size="small" onClick={() => action.mutate(() => api.post(base + '/' + item.id + '/share'))}>生成外链</Button>}
          <Popconfirm title="删除分类并关闭外链？消息会保留。" onConfirm={() => action.mutate(() => api.delete(base + '/' + item.id))}>
            <Button type="text" size="small" danger>删除</Button>
          </Popconfirm>
        </Space></List.Item>} />
    </div>
  );
}
