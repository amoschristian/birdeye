import type { OlympusStatus } from '../../types';

interface Props {
  status: OlympusStatus | null;
  onAck: () => void;
}

/** `["uat"]` → `"UAT"`; empty when Olympus reported no environment. */
function envLabel(environments: string[] | undefined): string {
  return (environments ?? [])
    .filter(Boolean)
    .map((environment) => environment.toUpperCase())
    .join(', ');
}

/** One compact strip on Home: calm when Olympus is clear, flashing on new errors.
 *  The whole strip is the acknowledge target — it never opens Olympus. */
export function OlympusWidget({ status, onAck }: Props) {
  const available = status?.available ?? false;
  const issues = status?.issues ?? 0;
  const unacked = status?.unacked_issues ?? 0;
  const alert = status !== null && available && unacked > 0;
  const acked = status !== null && available && issues > 0 && unacked === 0;
  const ok = status !== null && available && issues === 0;
  const offline = status !== null && !available;

  const tone = alert
    ? 'olympus-widget--alert'
    : acked || ok
      ? 'olympus-widget--ok'
      : 'olympus-widget--offline';

  let title = 'Olympus';
  let main = 'Checking…';
  let detail = '';
  let label = 'Olympus, checking status';

  if (alert && status) {
    const span = status.range || '24h';
    const env = envLabel(status.top_issue?.environments);
    title = '⚠ Payroll errors';
    main = `${status.unacked_occurrences} new occurrences · ${span}`;
    detail = status.top_issue
      ? `${status.top_issue.exception_type} — ${status.top_issue.endpoint}${env ? ` · ${env}` : ''}`
      : '';
    label = `Olympus, ${unacked} new payroll error${unacked === 1 ? '' : 's'}, `
      + `${status.unacked_occurrences} occurrences`
      + (status.top_issue ? `, ${status.top_issue.exception_type} at ${status.top_issue.endpoint}${env ? ` on ${env}` : ''}` : '')
      + '. Tap to acknowledge';
  } else if (acked && status) {
    // Acknowledged errors stay on the strip: acknowledging stops the flashing,
    // it does not clear the errors.
    const env = envLabel(status.top_issue?.environments);
    title = 'Payroll errors';
    main = `${issues} known · acknowledged`;
    detail = status.top_issue
      ? `${status.top_issue.exception_type} — ${status.top_issue.endpoint}${env ? ` · ${env}` : ''} · All seen`
      : 'All seen';
    label = `Olympus, ${issues} payroll error${issues === 1 ? '' : 's'} acknowledged`
      + (env ? ` on ${env}` : '');
  } else if (ok) {
    main = 'No payroll errors';
    detail = 'All quiet';
    label = 'Olympus, no payroll errors';
  } else if (offline && status) {
    title = 'Olympus offline';
    main = status.error || 'Not reachable';
    label = `Olympus offline, ${main}`;
  }

  // Only a flashing strip acknowledges; everywhere else the tap is a no-op.
  const handleClick = () => {
    if (alert) onAck();
  };

  return (
    <button
      type="button"
      class={`olympus-widget ${tone}`}
      onClick={handleClick}
      aria-label={label}
    >
      <span class="olympus-widget__head">
        <span class="olympus-widget__lamp" aria-hidden="true" />
        <span class="olympus-widget__title">{title}</span>
        <span class="spacer" />
        {alert ? <span class="olympus-widget__count">{unacked}</span> : null}
      </span>
      <span class="olympus-widget__main">{main}</span>
      {detail && <span class="olympus-widget__detail">{detail}</span>}
    </button>
  );
}
