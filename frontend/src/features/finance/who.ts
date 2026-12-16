// 14 Dec 2026: the signed-in person's name for the boards' "Records Ada Okafor and the time" lines. Outside the app frame (a test) there is none, and the line says "you".
import { useMe } from '@/shell/AppShell';

export function usePersonName(): string {
  try {
    return useMe().name || 'you';
  } catch {
    return 'you';
  }
}
