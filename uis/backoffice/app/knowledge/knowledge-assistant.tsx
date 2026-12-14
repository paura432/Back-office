'use client';

import { type FormEvent, type KeyboardEvent, useRef, useState } from 'react';
import { EXAMPLE_QUESTIONS, MAX_QUESTION_LENGTH, askKnowledge, questionProblem, splitSource } from '../../src/services/knowledge';

type State =
  | { status: 'idle' }
  | { status: 'loading'; question: string }
  | { status: 'answered'; question: string; answer: string }
  | { status: 'error'; question: string; message: string };

export default function KnowledgeAssistant() {
  const [question, setQuestion] = useState('');
  const [state, setState] = useState<State>({ status: 'idle' });
  const request = useRef(0);
  const loading = state.status === 'loading';

  const ask = async (text: string) => {
    if (questionProblem(text) || loading) return;
    const id = ++request.current;
    setState({ status: 'loading', question: text.trim() });
    const result = await askKnowledge(text);
    if (id !== request.current) return;
    setState(result.ok
      ? { status: 'answered', question: text.trim(), answer: result.answer }
      : { status: 'error', question: text.trim(), message: result.message });
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void ask(question);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      void ask(question);
    }
  };

  const pick = (example: string) => {
    setQuestion(example);
    void ask(example);
  };

  const parts = state.status === 'answered' ? splitSource(state.answer) : null;

  return (
    <main className="kb-page" lang="es">
      <div className="kb-inner">
        <header className="kb-header">
          <a className="kb-back" href="/">← Operations Backoffice</a>
          <h1>Asistente comercial</h1>
          <p>
            Pregunta lo que te pida una marca cliente o un prospecto. La respuesta se redacta a partir de la
            documentación comercial de TrackFlow (SLA de entrega, devoluciones, transportistas y tarifas de
            almacenamiento); si algo no está documentado, el asistente lo dice en lugar de inventarlo.
          </p>
        </header>

        <form className="kb-form" onSubmit={onSubmit}>
          <label htmlFor="kb-question">Pregunta</label>
          <textarea
            id="kb-question"
            value={question}
            maxLength={MAX_QUESTION_LENGTH}
            rows={3}
            placeholder="Por ejemplo: ¿qué transportista cubre mejor Aragón rural?"
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={onKeyDown}
          />
          <div className="kb-actions">
            <span className="kb-hint">Ctrl + Enter para enviar</span>
            <button type="submit" disabled={loading || questionProblem(question) !== null}>
              {loading ? 'Buscando…' : 'Preguntar'}
            </button>
          </div>
        </form>

        <div className="kb-examples" aria-label="Preguntas de ejemplo">
          {EXAMPLE_QUESTIONS.map((example) => (
            <button key={example} type="button" onClick={() => pick(example)} disabled={loading}>
              {example}
            </button>
          ))}
        </div>

        <section className="kb-result" aria-live="polite" aria-busy={loading}>
          {state.status === 'loading' && (
            <div className="kb-card kb-card--loading">
              <p className="kb-asked">{state.question}</p>
              <p className="kb-status"><span className="kb-spinner" aria-hidden="true" />Consultando la base de conocimiento…</p>
            </div>
          )}
          {state.status === 'answered' && parts && (
            <article className="kb-card">
              <p className="kb-asked">{state.question}</p>
              <p className="kb-answer">{parts.body}</p>
              {parts.source && <p className="kb-source">Fuente: {parts.source}</p>}
            </article>
          )}
          {state.status === 'error' && (
            <div className="kb-card kb-card--error" role="alert">
              <p className="kb-asked">{state.question}</p>
              <p className="kb-error">{state.message}</p>
              <button type="button" onClick={() => void ask(state.question)}>Reintentar</button>
            </div>
          )}
        </section>
      </div>
    </main>
  );
}
