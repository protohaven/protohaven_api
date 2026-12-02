import { dateFromInputValue, extraFromName, fetch_events, LEVELS, process } from './lib';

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

describe('dateFromInputValue', () => {
	test('returns null for an empty value', () => {
		expect(dateFromInputValue('')).toBeNull();
		expect(dateFromInputValue(null)).toBeNull();
	});

	test('parses yyyy-mm-dd as local midnight', () => {
		const d = dateFromInputValue('2024-10-24');
		expect(d.getFullYear()).toBe(2024);
		expect(d.getMonth()).toBe(9); // October is zero-indexed
		expect(d.getDate()).toBe(24);
		expect(d.getHours()).toBe(0);
		expect(d.getMinutes()).toBe(0);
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
