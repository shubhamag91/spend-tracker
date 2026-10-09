import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import client from '../api/client';

export interface NetWorthSnapshot { date: string; total: number; sheet_tab: string; }
export interface NetWorthImport {
  imported: number;
  skipped: string[];          // tabs that weren't a dated snapshot with a Total row
  first_date: string;
  last_date: string;
}

export function useNetWorth() {
  return useQuery<NetWorthSnapshot[]>({
    queryKey: ['net-worth'],
    queryFn: () => client.get('/net-worth').then((r) => r.data),
  });
}

// Importing the sheet replaces every snapshot — the sheet holds the whole history.
export function useImportNetWorth() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append('file', file);
      const res = await client.post<NetWorthImport>('/net-worth/import', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      return res.data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['net-worth'] }),
  });
}
