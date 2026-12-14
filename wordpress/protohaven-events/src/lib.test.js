import { dateEndFromInputValue, dateFromInputValue, ET_TIME_ZONE, extraFromName, fetch_events, LEVELS, process } from './lib';

describe('extraFromName', () => {
	test('parses area, level, title, and parenthetical suffix', () => {
		expect(extraFromName('Graphics 111: Printed Mugs (Dye Sublimation Clearance)')).toEqual({
			area: 'Graphics',
			level: 111,
			levelDesc: 'Beginner Project',
			title: 'Printed Mugs',
		});
	});

	test('parses names without a numeric level', () => {
		expect(extraFromName('Graphics: Printed Mugs')).toEqual({
			area: 'Graphics',
			level: null,
			levelDesc: '',
			title: 'Printed Mugs',
		});
	});

	test('marks uncategorized names as special events', () => {
		expect(extraFromName('Printed Mugs')).toEqual({
			area: 'Special Event',
			level: null,
			title: 'Printed Mugs',
		});
	});
});

describe('LEVELS', () => {
	test('maps levels from highest to lowest', () => {
		expect(LEVELS).toEqual([
			[200, 'Intermediate'],
			[110, 'Beginner Project'],
			[100, 'Beginner Skills'],
		]);
	});
});

function easternParts(d) {
	const parts = new Intl.DateTimeFormat('en-US', {
		timeZone: ET_TIME_ZONE,
		year: 'numeric',
		month: '2-digit',
		day: '2-digit',
		hour: '2-digit',
		minute: '2-digit',
		second: '2-digit',
		hour12: false,
	}).formatToParts(d);
	return Object.fromEntries(parts.map((p) => [p.type, p.value]));
}

describe('dateFromInputValue', () => {
	test('returns null for an empty value', () => {
		expect(dateFromInputValue('')).toBeNull();
		expect(dateFromInputValue(null)).toBeNull();
	});

	test('parses yyyy-mm-dd as midnight in Eastern time', () => {
		const d = dateFromInputValue('2024-10-24');
		const parts = easternParts(d);
		expect(parts.year).toBe('2024');
		expect(parts.month).toBe('10');
		expect(parts.day).toBe('24');
		expect(parts.hour).toBe('00');
		expect(parts.minute).toBe('00');
		expect(parts.second).toBe('00');
	});

	test('parses yyyy-mm-dd end dates as the last millisecond in Eastern time', () => {
		const d = dateEndFromInputValue('2024-10-24');
		const parts = easternParts(d);
		expect(parts.year).toBe('2024');
		expect(parts.month).toBe('10');
		expect(parts.day).toBe('24');
		expect(parts.hour).toBe('23');
		expect(parts.minute).toBe('59');
		expect(parts.second).toBe('59');
	});
});

describe('fetch_events', () => {
	const originalFetch = global.fetch;

	afterEach(() => {
		global.fetch = originalFetch;
	});

	test('returns event data from the first successful fetch', async () => {
		const events = [{ name: 'Wood 101' }];
		global.fetch = jest.fn().mockResolvedValue({
			ok: true,
			json: async () => ({ events }),
		});

		await expect(fetch_events(3, 1000)).resolves.toEqual({ events });
	});
});

describe('process', () => {
	test('skips multi-session events after they have started', () => {
		const now = new Date('2025-01-15T12:00:00-05:00');
		const events = [
			{
				id: 'started-multi-session',
				name: 'Wood 101: Intro',
				description: '<p>Learn woodworking</p>',
				start: '2025-01-10T18:00:00-05:00',
				end: '2025-01-20T21:00:00-05:00',
				capacity: 6,
				url: 'https://example.com/started',
				image_url: null,
				humanized_session_info: '2 Sessions, 3h Each',
				humanized_start: 'Sat, Jan 11, 06:00PM',
			},
			{
				id: 'future-single-session',
				name: 'Wood 101: Intro',
				description: '<p>Learn woodworking</p>',
				start: '2025-02-01T18:00:00-05:00',
				end: '2025-02-01T21:00:00-05:00',
				capacity: 6,
				url: 'https://example.com/future',
				image_url: null,
				humanized_session_info: 'Single 3h Class',
				humanized_start: 'Sat, Feb 01, 06:00PM',
			},
		];

		const [classes] = process(events, {}, new Set(), new Set(), now);

		expect(Object.keys(classes)).toEqual(['Wood 101: Intro']);
		expect(Object.keys(classes['Wood 101: Intro'].times)).toEqual([
			'future-single-session',
		]);
	});
});
