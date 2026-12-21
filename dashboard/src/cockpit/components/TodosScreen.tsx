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
}

const PER_PAGE = 4;

/** Where an ask came from, in the panel's own vocabulary. */
function sourceLabel(todo: Todo, apps: AppConfig[]): string {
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
export function TodosScreen({ todos, apps, onBack, onOpenChat, onDone, onDismiss, onSnooze }: Props) {
  const [page, setPage] = useState(0);
  const [selectedId, setSelectedId] = useState<number | null>(null);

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

        <div class="detail-head">
          <span class="detail-head__title">{selected.title}</span>
          <span class="detail-head__meta">
            {sourceLabel(selected, apps)} · {formatRelativeTime(selected.updated_at)} ago ·{' '}
            {selected.attention_band}
          </span>
        </div>

        <div class="todo-detail">
          {showSnippet && <p class="todo-detail__snippet">{selected.snippet}</p>}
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
            ) : (
              <button
                type="button"
                class="ack-btn todo-action"
                onClick={() => onOpenChat(selected)}
                aria-label={`Open chat for ${selected.conversation}`}
              >
                Open chat
              </button>
            )}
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
        <Pager page={slice.page} pages={slice.pages} onChange={setPage} />
      </header>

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
