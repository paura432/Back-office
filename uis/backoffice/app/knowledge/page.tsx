import type { Metadata } from 'next';
import KnowledgeAssistant from './knowledge-assistant';
import './knowledge.css';

export const metadata: Metadata = {
  title: 'Asistente comercial — TrackFlow',
  description: 'Respuestas para account managers a partir de la documentación comercial de TrackFlow: SLA, devoluciones, transportistas y almacenamiento.',
};

export default function KnowledgePage() {
  return <KnowledgeAssistant />;
}
