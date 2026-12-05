import { useState } from 'react';
import { Modal, Select, message } from 'antd';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../services/api';
import type { QueuedMessage } from '../../types/delivery';
import { categoriesPath as base, useCategories } from '../../services/categories';

export function AssignCategories({ row, onClose }: { row: QueuedMessage; onClose: () => void }) {
  const [ids, setIds] = useState(row.categories.map(category => category.id));
  const categories = useCategories();
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: () => api.put(base + '/messages/' + row.id, { category_ids: ids }),
    onSuccess: () => { client.invalidateQueries({ queryKey: ['messages'] }); onClose(); },
    onError: (error: Error) => message.error(error.message),
  });
  return <Modal open title={'消息 #' + row.id + ' 的外链分类'} onCancel={onClose} onOk={() => save.mutate()} confirmLoading={save.isPending}>
    <Select mode="multiple" showSearch aria-label="外链分类" placeholder="搜索并选择外链分类" style={{ width: '100%' }}
      options={categories.data?.map(c => ({ value: c.id, label: c.name }))} optionFilterProp="label" value={ids} onChange={setIds} />
  </Modal>;
}
