import { useState } from 'react';
import { AutoComplete, Button, Select, Space, message } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { clientsApi } from '../../services/clients';
import { chatsApi } from '../../services/chats';
import { deliveryTargetsApi } from '../../services/deliveryTargets';
import type { DeliveryTarget } from '../../types/delivery';

export function TelegramTargetPicker({ targets, onSelect }: { targets: DeliveryTarget[]; onSelect: (id: number) => void }) {
  const [client, setClient] = useState<string>();
  const [chat, setChat] = useState('');
  const clients = useQuery({ queryKey: ['clients'], queryFn: clientsApi.getClients });
  const chats = useQuery({ queryKey: ['chats'], queryFn: chatsApi.getChats });
  const queryClient = useQueryClient();
  const options = (chats.data?.chats || []).filter(item => item.client_id === client)
    .map(item => ({ value: String(item.id), label: (item.title || item.name || item.id) + ' (' + item.id + ')' }));
  const add = useMutation({
    mutationFn: async () => {
      const id = chat.trim();
      const existing = targets.find(t => t.is_active && t.target_type === 'telegram'
        && t.config.client_id === client && String(t.config.chat_id) === id);
      return existing || await deliveryTargetsApi.create({
        name: (client + ' / ' + (options.find(o => o.value === id)?.label || id)).slice(0, 100),
        target_type: 'telegram', is_active: true, config: { client_id: client, chat_id: id },
      });
    },
    onSuccess: async target => {
      await queryClient.invalidateQueries({ queryKey: ['delivery-targets'] });
      onSelect(target.id);
      setChat('');
    },
    onError: (error: Error) => message.error(error.message),
  });
  return <Space wrap style={{ marginBottom: 16 }}>
    <Select placeholder="发送客户端" aria-label="发送客户端" style={{ minWidth: 145 }} value={client}
      options={Object.keys(clients.data?.clients || {}).map(value => ({ value, label: value }))}
      onChange={value => { setClient(value); setChat(''); }} />
    <AutoComplete placeholder="目标聊天、ID 或 @用户名" style={{ width: 230 }} value={chat} onChange={setChat}
      options={options} filterOption={(value, option) => Boolean(option?.label.toLowerCase().includes(value.toLowerCase()))} />
    <Button disabled={!client || !chat.trim()} loading={add.isPending} onClick={() => add.mutate()}>加入发送目标</Button>
  </Space>;
}
