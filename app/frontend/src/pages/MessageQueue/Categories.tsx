import { useState } from 'react';
import { Button, Input, List, Modal, Popconfirm, Select, Space, Typography, message } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../services/api';
import type { QueuedMessage } from '../../types/delivery';

interface Category { id: number; name: string; url: string | null }
const base = '/api/categories';
export const useCategories = () => useQuery({
  queryKey: ['categories'], queryFn: () => api.get<Category[]>(base),
});

export function CategoryManager() {
  const [open, setOpen] = useState(false);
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
  return <><Button onClick={() => setOpen(true)}>管理分类与外链</Button>
    <Modal title="消息分类" open={open} footer={null} onCancel={() => setOpen(false)}>
      <Space.Compact style={{ width: '100%' }}>
        <Input placeholder="新分类名称" value={name} maxLength={100} onChange={e => setName(e.target.value)} onPressEnter={create} />
        <Button onClick={create} disabled={!name.trim()} loading={action.isPending}>创建分类</Button>
      </Space.Compact>
      <List dataSource={categories.data} loading={categories.isLoading} locale={{ emptyText: '暂无分类' }}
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
    </Modal></>;
}

export function AssignCategories({ row, onClose }: { row: QueuedMessage; onClose: () => void }) {
  const [ids, setIds] = useState(row.categories.map(category => category.id));
  const categories = useCategories();
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: () => api.put(base + '/messages/' + row.id, { category_ids: ids }),
    onSuccess: () => { client.invalidateQueries({ queryKey: ['messages'] }); onClose(); },
    onError: (error: Error) => message.error(error.message),
  });
  return <Modal open title={'消息 #' + row.id + ' 的分类'} onCancel={onClose} onOk={() => save.mutate()} confirmLoading={save.isPending}>
    <Select mode="multiple" aria-label="消息分类" placeholder="选择一个或多个分类" style={{ width: '100%' }}
      options={categories.data?.map(c => ({ value: c.id, label: c.name }))} optionFilterProp="label" value={ids} onChange={setIds} />
  </Modal>;
}
