import { afterEach, describe, expect, it } from 'vitest';
import { format_sessions } from './sessions_display';

describe('schedule session formatting', () => {
	const original_tz = process.env.TZ;

	afterEach(() => {
		process.env.TZ = original_tz;
	});

	it('formats sessions in America/New_York regardless of the runtime time zone', () => {
		process.env.TZ = 'UTC';
		expect(format_sessions([['2030-01-05T23:00:00Z', '2030-01-06T02:00:00Z']])).toBe(
			'1/5/2030, 6:00:00 PM - 9:00:00 PM'
		);
	});

	it('formats sessions in America/New_York from another runtime time zone', () => {
		process.env.TZ = 'Asia/Tokyo';
		expect(format_sessions([['2030-01-05T18:00:00-05:00', '2030-01-05T21:00:00-05:00']])).toBe(
			'1/5/2030, 6:00:00 PM - 9:00:00 PM'
		);
	});

	it('handles several sessions and no sessions', () => {
		process.env.TZ = 'UTC';
		const sessions: [string, string][] = [
			['2030-07-05T22:00:00Z', '2030-07-06T01:00:00Z'],
			['2030-07-06T22:00:00Z', '2030-07-07T01:00:00Z']
		];
		expect(format_sessions(sessions)).toBe(
			'7/5/2030, 6:00:00 PM - 9:00:00 PM; 7/6/2030, 6:00:00 PM - 9:00:00 PM'
		);
		expect(format_sessions([])).toBe('');
	});
});
