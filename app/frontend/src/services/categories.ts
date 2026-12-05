import { useQuery } from '@tanstack/react-query';
import { api } from './api';

interface Category { id: number; name: string; url: string | null }
export const categoriesPath = '/api/categories';
export const useCategories = () => useQuery({
  queryKey: ['categories'], queryFn: () => api.get<Category[]>(categoriesPath),
});
