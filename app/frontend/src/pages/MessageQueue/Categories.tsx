import { useState } from 'react';
import { Button, Modal, Popover, Radio, Select, Space, Tag, Tooltip, Typography, message } from 'antd';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../services/api';
import type { QueuedMessage } from '../../types/delivery';
import { categoriesPath as base, useCategories } from '../../services/categories';
import { summarizeCategories } from './helpers';

export function CategoryTagsCell({
  categories,
  onManage,
  maxVisible = 2,
}: {
  categories: { id: number; name: string }[];
  onManage: () => void;
  maxVisible?: number;
}) {
  const [popoverOpen, setPopoverOpen] = useState(false);

  if (!categories.length) {
    return (
      <Tag
        onClick={onManage}
        style={{ marginInlineEnd: 0, cursor: 'pointer', borderStyle: 'dashed', opacity: 0.78 }}
      >
        + 添加分类
      </Tag>
    );
  }

  const { visible, hiddenCount } = summarizeCategories(categories, maxVisible);
  const tagMaxWidth = visible.length === 1 ? 176 : 84;

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 4, flexWrap: 'nowrap' }}>
      {visible.map(category => (
        <Tooltip key={category.id} title={category.name}>
          <Tag
            style={{
              marginInlineEnd: 0,
              maxWidth: tagMaxWidth,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {category.name}
          </Tag>
        </Tooltip>
      ))}
      {hiddenCount > 0 && (
        <Popover
          open={popoverOpen}
          onOpenChange={setPopoverOpen}
          trigger={['hover', 'click']}
          title={
            <Space style={{ width: '100%', justifyContent: 'space-between' }}>
              <span>外链分类（共 {categories.length} 个）</span>
              <Button
                type="link"
                size="small"
                style={{ padding: 0, height: 'auto' }}
                onClick={() => {
                  setPopoverOpen(false);
                  onManage();
                }}
              >
                管理
              </Button>
            </Space>
          }
          content={
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, maxWidth: 280 }}>
              {categories.map(category => (
                <Tag key={category.id} style={{ marginInlineEnd: 0 }}>
                  {category.name}
                </Tag>
              ))}
            </div>
          }
        >
          <Tag color="blue" style={{ marginInlineEnd: 0, cursor: 'pointer', flexShrink: 0 }}>
            +{hiddenCount}
          </Tag>
        </Popover>
      )}
    </div>
  );
}

type AssignProps = ({ row: QueuedMessage; messageIds?: never } | { row?: never; messageIds: number[] }) & {
  onClose: () => void;
};

export function AssignCategories({ row, messageIds, onClose }: AssignProps) {
  const [ids, setIds] = useState<number[]>(row?.categories.map(category => category.id) || []);
  const [mode, setMode] = useState<'add' | 'remove' | 'replace'>('add');
  const categories = useCategories();
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: () => row
      ? api.put(base + '/messages/' + row.id, { category_ids: ids })
      : api.put(base + '/bulk/memberships', { message_ids: messageIds, category_ids: ids, mode }),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ['messages'] });
      client.invalidateQueries({ queryKey: ['message'] });
      message.success('外链分类已更新');
      onClose();
    },
    onError: (error: Error) => message.error(error.message),
  });
  return (
    <Modal
      open
      title={row ? '消息 #' + row.id + ' 的外链分类' : '批量修改 ' + messageIds.length + ' 条消息的外链分类'}
      onCancel={onClose}
      onOk={() => save.mutate()}
      confirmLoading={save.isPending}
      okButtonProps={{ disabled: !row && mode !== 'replace' && !ids.length }}
    >
      {!row && <Radio.Group value={mode} onChange={e => setMode(e.target.value)} style={{ marginBottom: 12 }}
        options={[{ label: '添加分类', value: 'add' }, { label: '移除分类', value: 'remove' }, { label: '替换全部', value: 'replace' }]} />}
      <Select
        mode="multiple"
        showSearch
        aria-label="外链分类"
        placeholder="搜索并选择外链分类"
        notFoundContent="暂无外链分类，请先在「外链分类」页面创建"
        style={{ width: '100%' }}
        options={categories.data?.map(c => ({ value: c.id, label: c.name }))}
        optionFilterProp="label"
        value={ids}
        onChange={setIds}
      />
      <Typography.Text type="secondary" style={{ display: 'block', marginTop: 8, fontSize: 12 }}>
        {!row && mode === 'replace' ? (ids.length ? '所选消息的原有分类将全部替换。' : '将清空所选消息的全部分类。') : `已选择 ${ids.length} 个外链分类`}
      </Typography.Text>
    </Modal>
  );
}
