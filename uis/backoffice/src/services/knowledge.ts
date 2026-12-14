// Client of POST /api/knowledge/query (services/knowledge) for the sales
// knowledge assistant page (/knowledge). Pure helpers, tested in tests/knowledge.test.ts.

export const MIN_QUESTION_LENGTH = 3;
export const MAX_QUESTION_LENGTH = 1000;
export const KNOWLEDGE_ENDPOINT = '/api/knowledge/query';

// Questions from the RAG BRIEFING (sections 5 and 7) that account managers can try.
export const EXAMPLE_QUESTIONS = [
  '¿Cuál es la ventana de devolución estándar?',
  '¿Qué transportista cubre mejor Aragón rural?',
  '¿Garantizáis los plazos de entrega durante el Black Friday?',
  '¿Podéis hacernos un descuento en el almacenamiento?',
] as const;

export type AskResult = { ok: true; answer: string } | { ok: false; message: string };

export function questionProblem(question: string): string | null {
  const length = question.trim().length;
  if (length < MIN_QUESTION_LENGTH) return 'Escribe una pregunta de al menos 3 caracteres.';
  if (length > MAX_QUESTION_LENGTH) return `La pregunta no puede superar los ${MAX_QUESTION_LENGTH} caracteres.`;
  return null;
}

export function errorMessage(status: number): string {
  if (status === 422) return 'La API no aceptó la pregunta. Revisa que tenga entre 3 y 1000 caracteres.';
  if (status === 503) {
    return 'El asistente no está disponible ahora mismo: la base de conocimiento o el modelo no responden. Inténtalo de nuevo en unos minutos.';
  }
  return `No se pudo obtener la respuesta (la API respondió ${status}).`;
}

export async function askKnowledge(question: string, fetchImpl: typeof fetch = fetch): Promise<AskResult> {
  const problem = questionProblem(question);
  if (problem) return { ok: false, message: problem };
  let response: Response;
  try {
    response = await fetchImpl(KNOWLEDGE_ENDPOINT, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: question.trim() }),
    });
  } catch {
    return { ok: false, message: 'No se pudo conectar con la API. Comprueba tu conexión e inténtalo de nuevo.' };
  }
  if (!response.ok) return { ok: false, message: errorMessage(response.status) };
  const body = (await response.json().catch(() => null)) as { answer?: unknown } | null;
  const answer = typeof body?.answer === 'string' ? body.answer.trim() : '';
  // An empty answer is an error, never shown as a blank reply.
  if (!answer) return { ok: false, message: 'La API respondió sin texto. Inténtalo de nuevo.' };
  return { ok: true, answer };
}

// The model ends each answer with a "Fuente: ..." line (data/pipelines/rag.py);
// the page shows it apart from the body.
export function splitSource(answer: string): { body: string; source: string | null } {
  const lines = answer.trimEnd().split('\n');
  const last = lines.length > 1 ? lines[lines.length - 1].trim() : '';
  const match = /^\**fuentes?\**\s*:\**\s*(.+)$/i.exec(last);
  if (!match) return { body: answer.trim(), source: null };
  return { body: lines.slice(0, -1).join('\n').trim(), source: match[1].replace(/\*+$/, '').trim() };
}
