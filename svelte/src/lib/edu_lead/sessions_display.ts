// Protohaven operates out of Pennsylvania, so class session times must always be
// displayed in Eastern time rather than the browser's locale/time zone.
export const SCHEDULE_TZ = 'America/New_York';

export function format_sessions(sessions: [string, string][]): string {
	return (sessions || [])
		.map(([start, end]) => {
			const start_str = new Date(start).toLocaleString('en-US', { timeZone: SCHEDULE_TZ });
			const end_str = new Date(end).toLocaleTimeString('en-US', { timeZone: SCHEDULE_TZ });
			return `${start_str} - ${end_str}`;
		})
		.join('; ');
}
