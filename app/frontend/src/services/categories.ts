import { useQuery } from '@tanstack/react-query';
import { api } from './api';

export interface Category {
  id: number;
  name: string;
  display_name: string | null;
  avatar_url: string | null;
  url: string | null;
}
export const categoriesPath = '/api/categories';
export const useCategories = () => useQuery({
  queryKey: ['categories'], queryFn: () => api.get<Category[]>(categoriesPath),
});
