import type { Settings } from './types';

export function parseAlarmTime(value: string): number | null {
  const match = /^(?:([01]\d|2[0-3])):([0-5]\d)$/.exec(value);
  return match ? Number(match[1]) * 60 + Number(match[2]) : null;
}

export async function syncGridAlertSubscription(
  settings: Settings,
  token: string,
  enabled: boolean,
  timezone: string,
): Promise<void> {
  const startMinute = parseAlarmTime(settings.gridAlarmStart);
  const endMinute = parseAlarmTime(settings.gridAlarmEnd);
  if (startMinute === null || endMinute === null || startMinute === endMinute) {
    throw new Error('Grid alert times must be valid and different.');
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 10000);
  try {
    const response = await fetch(`${settings.storeUrl}/v1/grid-alert/subscription`, {
      method: 'PUT',
      signal: controller.signal,
      headers: {
        'Content-Type': 'application/json',
        'X-API-Key': settings.readKey,
      },
      body: JSON.stringify({
        token,
        enabled,
        start_minute: startMinute,
        end_minute: endMinute,
        timezone,
      }),
    });
    if (!response.ok) {
      const message = await response.text();
      throw new Error(`Grid alert setup failed (HTTP ${response.status}): ${message.slice(0, 160)}`);
    }
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') {
      throw new Error('Grid alert setup timed out while contacting the data store.');
    }
    throw error;
  } finally {
    clearTimeout(timer);
  }
}
