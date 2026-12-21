import { useState } from 'preact/hooks';
import type { AppConfig, Todo } from '../../types';
import { formatRelativeTime } from '../../utils/time';
import { pageSlice } from '../helpers';
import { Pager } from './Pager';

interface Props {
  todos: Todo[];
  apps: AppConfig[];
  onBack: () => void;
  onOpenChat: (todo: Todo) => void;
  onDone: (id: number) => void;
  onDismiss: (id: number) => void;
  onSnooze: (id: number) => void;
  onAdd: (title: string, kind: 'check' | 'solve') => void;
}

const PER_PAGE = 4;

/** Burst lines as quiet chat rows: sender in mono small caps, your own
 *  lines set apart to the right so the exchange reads at a glance. */
function SnippetLines({ snippet }: { snippet: string }) {
  const lines = snippet.split('\n').filter((line) => line.trim().length > 0);
  return (
    <div class="todo-snippet" aria-label="Conversation">
      {lines.map((line, index) => {
        const mine = line.startsWith('[me] ');
        const rest = mine ? line.slice(5) : line;
        const splitAt = rest.indexOf(': ');
        const sender = splitAt > 0 ? rest.slice(0, splitAt) : '';
        const text = splitAt > 0 ? rest.slice(splitAt + 2) : rest;
        return (
          <div key={index} class={'todo-line' + (mine ? ' todo-line--mine' : '')}>
            {sender && <span class="todo-line__sender">{sender}</span>}
            <span class="todo-line__text">{text}</span>
          </div>
        );
      })}
    </div>
  );
}

/** Where an ask came from, in the panel's own vocabulary. */
function sourceLabel(todo: Todo, apps: AppConfig[]): string {
  if (todo.source_type === 'manual') return 'Manual';
  if (todo.source_type === 'jira_comment') {
    return todo.ticket_key ? `Jira · ${todo.ticket_key}` : 'Jira comment';
  }
  const appName = apps.find((app) => app.id === todo.app_id)?.name ?? todo.app_id;
  const where = todo.conversation && todo.conversation !== todo.sender
    ? `${appName} · ${todo.conversation}`
    : appName;
  return todo.sender ? `${where} · ${todo.sender}` : where;
}

/**
 * The assistant's todo list: asks Jev judged worth tracking, score-sorted by
 * the server. Reading a todo never completes it — Done/Dismiss/Snooze are
 * explicit taps, and a dismissal is the label future thresholds tune from.
 */
export function TodosScreen({ todos, apps, onBack, onOpenChat, onDone, onDismiss, onSnooze, onAdd }: Props) {
  const [page, setPage] = useState(0);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState('');
  const [draftKind, setDraftKind] = useState<'check' | 'solve'>('check');

  const submitAdd = () => {
    const text = draft.trim();
    if (!text) return;
    onAdd(text, draftKind);
    setDraft('');
    setAdding(false);
  };

  const active = todos.filter((todo) => todo.state === 'open');
  const selected = active.find((todo) => todo.id === selectedId) ?? null;

  if (selected) {
    // Chat titles are "sender: <ask line>"; when the snippet is that same
    // line, showing both is pure repetition.
    const titleCore = selected.title.includes(': ')
      ? selected.title.slice(selected.title.indexOf(': ') + 2).trim()
      : selected.title.trim();
    const showSnippet =
      selected.snippet.trim().length > 0 && selected.snippet.trim() !== titleCore;
    const act = (fn: (id: number) => void) => () => {
      fn(selected.id);
      setSelectedId(null);
    };
    return (
      <section class="screen" aria-label="Todo detail">
        <header class="screen__head">
          <button type="button" class="btn btn--sm" onClick={() => setSelectedId(null)}>
            ‹ Back
          </button>
          <span class="screen__title">{selected.ticket_key || 'Todo'}</span>
          <span class={'todo-kind todo-kind--' + selected.kind}>
            {selected.kind === 'solve' ? 'SOLVE' : 'CHECK'}
          </span>
          <span class="spacer" />
          <button type="button" class="btn btn--sm" onClick={onBack}>
            Home
          </button>
        </header>

        <div class={'detail-head todo-detail-head todo-detail-head--' + selected.attention_band}>
          <span class="detail-head__title">{selected.title}</span>
          <span class="detail-head__meta">
            {sourceLabel(selected, apps)} · {formatRelativeTime(selected.updated_at)} ago ·{' '}
            {selected.attention_band}
          </span>
        </div>

        <div class="todo-detail">
          {showSnippet && <SnippetLines snippet={selected.snippet} />}
          <div class="todo-actions">
            {selected.source_type === 'jira_comment' ? (
              selected.url && (
                <button
                  type="button"
                  class="ack-btn todo-action"
                  onClick={() => window.open(selected.url, '_blank', 'noopener,noreferrer')}
                  aria-label={`Open ${selected.ticket_key} in Jira`}
                >
                  Open ticket ↗
                </button>
              )
            ) : selected.source_type === 'chat' ? (
              <button
                type="button"
                class="ack-btn todo-action"
                onClick={() => onOpenChat(selected)}
                aria-label={`Open chat for ${selected.conversation}`}
              >
                Open chat
              </button>
            ) : null}
            <button type="button" class="ack-btn todo-action" onClick={act(onDone)} aria-label="Mark todo done">
              ✓ Done
            </button>
            <button type="button" class="ack-btn todo-action" onClick={act(onSnooze)} aria-label="Snooze todo for a day">
              Snooze 1d
            </button>
            <button type="button" class="ack-btn todo-action" onClick={act(onDismiss)} aria-label="Dismiss todo">
              Dismiss
            </button>
          </div>
        </div>
      </section>
    );
  }

  const slice = pageSlice(active, page, PER_PAGE);

  return (
    <section class="screen" aria-label="Todos">
      <header class="screen__head">
        <button type="button" class="btn btn--sm" onClick={onBack}>
          ‹ Home
        </button>
        <span class="screen__title">Todos</span>
        <span class="screen__count">
          {active.length} open
        </span>
        <span class="spacer" />
        <button
          type="button"
          class="btn btn--sm"
          onClick={() => setAdding(true)}
          aria-label="Add a todo manually"
        >
          + Add
        </button>
        <Pager page={slice.page} pages={slice.pages} onChange={setPage} />
      </header>

      {adding && (
        <div class="todo-modal-backdrop" onClick={() => setAdding(false)}>
          <div
            class="todo-modal"
            role="dialog"
            aria-modal="true"
            aria-label="Add a todo"
            onClick={(event) => event.stopPropagation()}
          >
            <span class="todo-modal__title">Add a todo</span>
            <input
              class="todo-modal__input"
              type="text"
              value={draft}
              placeholder="What needs checking or solving?"
              maxlength={200}
              ref={(el) => { if (el) el.focus(); }}
              onInput={(event) => setDraft((event.currentTarget as HTMLInputElement).value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') submitAdd();
                if (event.key === 'Escape') setAdding(false);
              }}
              aria-label="Todo text"
            />
            <div class="todo-kind-toggle" role="group" aria-label="Todo kind">
              <button
                type="button"
                class={'ack-btn todo-action' + (draftKind === 'check' ? ' is-selected' : '')}
                aria-pressed={draftKind === 'check'}
                onClick={() => setDraftKind('check')}
              >
                Check
              </button>
              <button
                type="button"
                class={'ack-btn todo-action' + (draftKind === 'solve' ? ' is-selected' : '')}
                aria-pressed={draftKind === 'solve'}
                onClick={() => setDraftKind('solve')}
              >
                Solve
              </button>
            </div>
            <div class="todo-modal__actions">
              <button
                type="button"
                class="ack-btn todo-action"
                onClick={() => setAdding(false)}
                aria-label="Cancel adding a todo"
              >
                Cancel
              </button>
              <button
                type="button"
                class="ack-btn todo-action"
                onClick={submitAdd}
                disabled={!draft.trim()}
                aria-label="Add this todo"
              >
                Add todo
              </button>
            </div>
          </div>
        </div>
      )}

      <div class="rows">
        {slice.items.length === 0 ? (
          <div class="empty">Nothing tracking — Jev has not flagged an ask yet</div>
        ) : (
          slice.items.map((todo) => (
            <div class="row row--payroll" key={todo.id}>
              <button
                type="button"
                class="row__main"
                onClick={() => setSelectedId(todo.id)}
                aria-label={`${todo.kind}, ${todo.title}, ${sourceLabel(todo, apps)}`}
              >
                <span class={'todo-kind todo-kind--' + todo.kind}>
                  {todo.kind === 'solve' ? 'SOLVE' : 'CHECK'}
                </span>
                <span class="pay__body">
                  <span class="pay__title">{todo.title}</span>
                  <span class="pay__chips">
                    <span class="pay__chip">{sourceLabel(todo, apps)}</span>
                    <span class="pay__chip pay__chip--quiet">
                      {todo.attention_band}
                    </span>
                  </span>
                </span>
                <span class="row__time">{formatRelativeTime(todo.updated_at)}</span>
              </button>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
