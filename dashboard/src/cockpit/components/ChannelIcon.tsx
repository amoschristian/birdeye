import type { AppConfig } from '../../types';

const ICONS: Record<string, string> = {
  'discord-work': '/icons/discord.png',
  'google-chat': '/icons/google-chat.png',
};

export function ChannelIcon({ app }: { app?: AppConfig }) {
  const source = app ? ICONS[app.id] : undefined;
  if (source) return <img class="channel__icon-img" src={source} alt="" />;
  return <span class="channel__icon-emoji">{app?.icon ?? '•'}</span>;
}
