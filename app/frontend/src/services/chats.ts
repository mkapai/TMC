import { api } from './api';
import { API_ROUTES } from './api-config';
import type { Chat, ChatsResponse, ClientInfo, PagePagination } from '../types/api';

export interface ChatGroups {
  [key: string]: Chat[];
}

export interface RefreshChatsResponse {
  success: boolean;
  message: string;
  updated_count: number;
}

export interface ChatListFilters {
  page: number;
  page_size: number;
  search: string;
  clientId: string;
  clientIds: string[];
  chatTypes: string[];
  visibility: string[];
}

export const chatsApi = {
  // 获取聊天列表
  getChats: async (): Promise<ChatsResponse> => {
    const response = await api.get<ChatsResponse>('/api/chats');
    return response;
  },

  list: (filters: ChatListFilters) => {
    const params = new URLSearchParams({
      page: String(filters.page),
      page_size: String(filters.page_size),
      search: filters.search,
    });
    if (filters.clientId) params.set('client_id', filters.clientId);
    for (const id of filters.clientIds) params.append('client_ids', id);
    for (const type of filters.chatTypes) params.append('chat_types', type);
    for (const value of filters.visibility) params.append('visibility', value);
    return api.get<{ chats: Chat[]; clients_info: ClientInfo[]; pagination: PagePagination }>(`/api/chats?${params}`);
  },

  // 刷新聊天列表
  refreshChats: async (): Promise<RefreshChatsResponse> => {
    const response = await api.post<RefreshChatsResponse>('/api/chats/refresh');
    return response;
  },

  // 导出聊天列表
  export: async (): Promise<Blob> => {
    try {
      const token = localStorage.getItem('access_token');
      const response = await fetch(API_ROUTES.chats.export, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { 'Authorization': `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({}),
      });
      
      if (!response.ok) {
        throw new Error(`导出失败: ${response.status}`);
      }
      
      return await response.blob();
    } catch (error) {
      console.error('导出聊天列表失败:', error);
      throw error;
    }
  },

  // 导入聊天列表
  import: async (formData: FormData): Promise<{ success: boolean; message: string; imported_count?: number }> => {
    return api.post<{ success: boolean; message: string; imported_count?: number }>('/api/chats/import', formData);
  },

  // 搜索聊天
  searchChats: (chats: Chat[], searchTerm: string): Chat[] => {
    if (!searchTerm.trim()) return chats;
    
    const term = searchTerm.toLowerCase();
    return chats.filter(chat => 
      (chat.title || '').toLowerCase().includes(term) ||
      chat.id.includes(term) ||
      (chat.username && chat.username.toLowerCase().includes(term)) ||
      (chat.description && chat.description.toLowerCase().includes(term))
    );
  },

  // 按类型筛选聊天
  filterChatsByType: (chats: Chat[], type?: string): Chat[] => {
    if (!type) return chats;
    return chats.filter(chat => chat.type === type);
  },

  // 排序聊天
  sortChats: (chats: Chat[], sortBy: 'name' | 'type' | 'id'): Chat[] => {
    return [...chats].sort((a, b) => {
      switch (sortBy) {
        case 'name':
          return (a.title || '').localeCompare(b.title || '');
        case 'type':
          return a.type.localeCompare(b.type);
        case 'id':
          return parseInt(a.id) - parseInt(b.id);
        default:
          return 0;
      }
    });
  },

  // 将聊天分组
  groupChats: (chats: Chat[]): ChatGroups => {
    const groups: ChatGroups = {};
    
    chats.forEach(chat => {
      if (!groups[chat.type]) {
        groups[chat.type] = [];
      }
      groups[chat.type].push(chat);
    });

    return groups;
  },

  // 导出聊天数据
  exportChats: (chats: Chat[]): void => {
    const chatData = chats.map(chat => ({
      id: chat.id,
      name: chat.title || chat.first_name || 'Unknown',
      type: chat.type,
      username: chat.username || '',
      description: chat.description || '',
      member_count: chat.members_count || 0
    }));

    const blob = new Blob([JSON.stringify(chatData, null, 2)], { 
      type: 'application/json' 
    });
    
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `telegram_chats_${new Date().toISOString().split('T')[0]}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  },

  // 复制到剪贴板
  copyToClipboard: async (text: string): Promise<boolean> => {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (err) {
      console.error('复制失败:', err);
      return false;
    }
  },

  // 生成创建规则的URL
  generateCreateRuleUrl: (chatId: string, chatTitle: string, clientId: string, clientType: string): string => {
    const params = new URLSearchParams({
      source_chat_id: chatId,
      client_id: clientId, client_type: clientType,
      source_chat_name: chatTitle
    });
    return `/rules/new?${params.toString()}`;
  }
};
