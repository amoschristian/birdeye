import { useState } from 'preact/hooks';
import type { AppConfig, Todo } from '../../types';
import { formatRelativeTime } from '../../utils/time';

interface Props {
  mode: 'detail' | 'add' | 'propose';
  todo: Todo | null;
  apps: AppConfig[];
  onClose: () => void;
  onOpenChat: (todo: Todo) => void;
  onDone: (id: number) => void;
  onAccept: (id: number) => void;
  onDismiss: (id: number) => void;
  onSnooze: (id: number) => void;
  onAdd: (title: string, kind: 'check' | 'solve') => void;
}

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
 * Single-todo popup over Home (which stays mounted behind it): either the
 * detail of one specific todo tapped on Home, or the manual-add form opened
 * from the Home FAB. The full list lives on Home itself. Reading a todo
 * never completes it — Done/Dismiss/Snooze are explicit taps (and close the
 * popup), and a dismissal is the label future thresholds tune from.
 */
export function TodosModal({ mode, todo, apps, onClose, onOpenChat, onDone, onAccept, onDismiss, onSnooze, onAdd }: Props) {
  const [draft, setDraft] = useState('');
  const [draftKind, setDraftKind] = useState<'check' | 'solve'>('check');

  if (mode !== 'add' && !todo) return null;

  const submitAdd = () => {
    const text = draft.trim();
    if (!text) return;
    onAdd(text, draftKind);
    setDraft('');
    onClose();
  };

  let body;
  if (mode === 'detail' && todo) {
    // Chat titles are "sender: <ask line>"; when the snippet is that same
    // line, showing both is pure repetition.
    const titleCore = todo.title.includes(': ')
      ? todo.title.slice(todo.title.indexOf(': ') + 2).trim()
      : todo.title.trim();
    const showSnippet =
      todo.snippet.trim().length > 0 && todo.snippet.trim() !== titleCore;
    const act = (fn: (id: number) => void) => () => {
      fn(todo.id);
      onClose();
    };
    body = (
      <>
        <header class="todos-modal__head">
          <span class="screen__title">{todo.ticket_key || 'Todo'}</span>
          <span class={'todo-kind todo-kind--' + todo.kind}>
            {todo.kind === 'solve' ? 'SOLVE' : 'CHECK'}
          </span>
          <span class="spacer" />
          <button type="button" class="btn btn--sm" onClick={onClose} aria-label="Close todos">
            Close
          </button>
        </header>

        <div class={'detail-head todo-detail-head todo-detail-head--' + todo.attention_band}>
          <span class="detail-head__title">{todo.title}</span>
          <span class="detail-head__meta">
            {sourceLabel(todo, apps)} · {formatRelativeTime(todo.updated_at)} ago ·{' '}
            {todo.attention_band}
          </span>
        </div>

        <div class="todo-detail">
          {showSnippet && <SnippetLines snippet={todo.snippet} />}
          <div class="todo-actions">
            {todo.source_type === 'jira_comment' ? (
              todo.url && (
                <button
                  type="button"
                  class="ack-btn todo-action todo-action--primary"
                  onClick={() => window.open(todo.url, '_blank', 'noopener,noreferrer')}
                  aria-label={`Open ${todo.ticket_key} in Jira`}
                >
                  Open ticket ↗
                </button>
              )
            ) : todo.source_type === 'chat' ? (
              <button
                type="button"
                class="ack-btn todo-action todo-action--primary"
                onClick={() => onOpenChat(todo)}
                aria-label={`Open chat for ${todo.conversation}`}
              >
                Open chat
              </button>
            ) : null}
            {todo.state === 'pending' && (
              <button type="button" class="ack-btn todo-action todo-action--primary" onClick={act(onAccept)} aria-label="Add this todo">
                Add todo
              </button>
            )}
            <button type="button" class="ack-btn todo-action todo-action--done" onClick={act(onDone)} aria-label="Mark todo done">
              ✓ Done
            </button>
            <button type="button" class="ack-btn todo-action" onClick={act(onSnooze)} aria-label="Snooze todo for a day">
              Snooze 1d
            </button>
            <button type="button" class="ack-btn todo-action todo-action--dismiss" onClick={act(onDismiss)} aria-label="Dismiss todo">
              Dismiss
            </button>
          </div>
        </div>
      </>
    );
  } else if (mode === 'propose' && todo) {
    const titleCore = todo.title.includes(': ')
      ? todo.title.slice(todo.title.indexOf(': ') + 2).trim()
      : todo.title.trim();
    const showSnippet =
      todo.snippet.trim().length > 0 && todo.snippet.trim() !== titleCore;
    body = (
      <>
        <header class="todos-modal__head">
          <span class="screen__title">{todo.ticket_key || 'Todo'}</span>
          <span class={'todo-kind todo-kind--' + todo.kind}>
            {todo.kind === 'solve' ? 'SOLVE' : 'CHECK'}
          </span>
          <span class="spacer" />
        </header>

        <div class={'detail-head todo-detail-head todo-detail-head--' + todo.attention_band}>
          <span class="detail-head__title">{todo.title}</span>
          <span class="detail-head__meta">
            {sourceLabel(todo, apps)} · {formatRelativeTime(todo.updated_at)} ago ·{' '}
            {todo.attention_band}
          </span>
        </div>

        <div class="todo-detail">
          {showSnippet && <SnippetLines snippet={todo.snippet} />}
          <div class="todo-actions">
            <button
              type="button"
              class="ack-btn todo-action"
              onClick={() => { onDismiss(todo.id); onClose(); }}
              aria-label="Dismiss todo suggestion"
            >
              Dismiss
            </button>
            <button
              type="button"
              class="ack-btn todo-action"
              onClick={() => { onAccept(todo.id); onClose(); }}
              aria-label="Add this todo"
            >
              Add todo
            </button>
          </div>
        </div>
      </>
    );
  } else {
    body = (
      <>
        <header class="todos-modal__head">
          <span class="todo-modal__title">Add a todo</span>
          <span class="spacer" />
          <button type="button" class="btn btn--sm" onClick={onClose} aria-label="Close todos">
            Close
          </button>
        </header>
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
            if (event.key === 'Escape') onClose();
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
            onClick={onClose}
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
      </>
    );
  }

  return (
    <div class="todos-backdrop" onClick={mode === 'propose' ? undefined : onClose}>
      <div
        class="todos-modal"
        role="dialog"
        aria-modal="true"
        aria-label={mode === 'add' ? 'Add a todo' : mode === 'propose' ? 'New todo suggestion' : 'Todo detail'}
        onClick={(event) => event.stopPropagation()}
      >
        {body}
      </div>
    </div>
  );
}
