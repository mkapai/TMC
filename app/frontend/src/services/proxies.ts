import { api } from './api';

export interface ProxyConfig {
  name: string;
  protocol: 'http' | 'socks4' | 'socks5';
  host: string;
  port: number;
  username?: string;
  password?: string;
}

export interface SavedProxy extends Omit<ProxyConfig, 'password'> {
  id: number;
  has_password: boolean;
  clients: string[];
}

const base = '/api/proxies';
export const proxiesApi = {
  list: () => api.get<SavedProxy[]>(base),
  create: (input: ProxyConfig) => api.post(base, input),
  update: (id: number, input: ProxyConfig) => api.put(base + '/' + id, input),
  remove: (id: number) => api.delete(base + '/' + id),
  test: (id: number) => api.post(base + '/' + id + '/test'),
  bind: (client: string, proxy_id: number | null) =>
    api.put('/api/clients/' + encodeURIComponent(client) + '/proxy', { proxy_id }),
};
