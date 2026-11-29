import type { Metadata } from 'next';
import { EvalsView } from '@/components/evals/EvalsView';

export const metadata: Metadata = { title: 'Evals · First Pass' };

export default function EvalsPage() {
  return <EvalsView />;
}
