import { describe, expect, it } from 'vitest';
import {
	CUSTOM_AREA,
	area_disabled,
	area_label,
	area_options,
	draft_error,
	format_area_lead,
	format_shift,
	parse_shift,
	resolve_area_lead
} from './roster_fields';

describe('shift parsing', () => {
	it('parses weekday names case-insensitively', () => {
		expect(parse_shift('Tuesday PM')).toEqual({ day: 'Tuesday', ap: 'PM' });
		expect(parse_shift(['Sunday', 'AM'])).toEqual({ day: 'Sunday', ap: 'AM' });
		expect(parse_shift('tuesDAY pm')).toEqual({ day: 'Tuesday', ap: 'PM' });
	});

	it('treats missing, abbreviated or unrecognized shifts as None', () => {
		expect(parse_shift('')).toEqual({ day: '', ap: '' });
		expect(parse_shift([null, null])).toEqual({ day: '', ap: '' });
		expect(parse_shift('Funday AM')).toEqual({ day: '', ap: '' });
		expect(parse_shift(['Sun', 'AM'])).toEqual({ day: '', ap: '' });
		expect(parse_shift('Tues PM')).toEqual({ day: '', ap: '' });
	});

	it('round trips through format_shift', () => {
		expect(format_shift({ day: 'Monday', ap: 'PM' })).toEqual('Monday PM');
		expect(format_shift({ day: '', ap: 'PM' })).toEqual('');
		expect(format_shift(parse_shift('Saturday AM'))).toEqual('Saturday AM');
	});
});

describe('area lead options', () => {
	const options = area_options({
		Woodshop: [{ name: 'John Doe', email: 'John@Example.com' }],
		'Metal Shop': [],
		'Laser Shop': [{ name: 'Jane Doe' }, { name: 'John Doe', email: 'john@example.com' }]
	});

	it('sorts areas and collects their leads', () => {
		expect(options.map((o) => o.name)).toEqual(['Laser Shop', 'Metal Shop', 'Woodshop']);
		expect(options[0].lead_names).toEqual(['Jane Doe', 'John Doe']);
		expect(options[2].lead_emails).toEqual(['john@example.com']);
	});

	it('labels areas with their existing leads', () => {
		expect(area_label(options[1])).toEqual('Metal Shop');
		expect(area_label(options[2])).toEqual('Woodshop (John Doe)');
		expect(area_label(options[0])).toEqual('Laser Shop (Jane Doe, John Doe)');
	});

	it('disables areas led by someone else', () => {
		expect(area_disabled(options[1], 'john@example.com')).toBe(false);
		expect(area_disabled(options[2], 'john@example.com')).toBe(false);
		expect(area_disabled(options[2], 'ada@example.com')).toBe(true);
		expect(area_disabled(options[0], 'ada@example.com')).toBe(true);
	});

	it('maps stored values onto the dropdown and back', () => {
		expect(resolve_area_lead('Woodshop', options)).toEqual({
			select: 'Woodshop',
			custom: ''
		});
		expect(resolve_area_lead('woodshop', options)).toEqual({
			select: 'Woodshop',
			custom: ''
		});
		expect(resolve_area_lead('', options)).toEqual({ select: '', custom: '' });
		expect(resolve_area_lead('Bike Shop', options)).toEqual({
			select: CUSTOM_AREA,
			custom: 'Bike Shop'
		});
		expect(resolve_area_lead(['Woodshop', 'Bike Shop'], options)).toEqual({
			select: CUSTOM_AREA,
			custom: 'Woodshop, Bike Shop'
		});
	});

	it('serializes the dropdown selection', () => {
		expect(format_area_lead('Metal Shop', 'ignored')).toEqual('Metal Shop');
		expect(format_area_lead(CUSTOM_AREA, '  Bike Shop ')).toEqual('Bike Shop');
		expect(format_area_lead('', '')).toEqual('');
	});
});

describe('draft validation', () => {
	const base = {
		shop_tech_first_day: '',
		shop_tech_last_day: '',
		area_lead_select: '',
		area_lead_custom: ''
	};

	it('accepts a blank or well-ordered draft', () => {
		expect(draft_error(base)).toEqual('');
		expect(
			draft_error({
				...base,
				shop_tech_first_day: '2024-06-01',
				shop_tech_last_day: '2024-06-01'
			})
		).toEqual('');
		expect(draft_error({ ...base, area_lead_select: 'Woodshop' })).toEqual('');
	});

	it('requires custom area lead text when Custom is selected', () => {
		expect(draft_error({ ...base, area_lead_select: CUSTOM_AREA })).toContain('custom area');
		expect(
			draft_error({ ...base, area_lead_select: CUSTOM_AREA, area_lead_custom: 'Bike Shop' })
		).toEqual('');
	});

	it('rejects a last day before the first day', () => {
		expect(
			draft_error({
				...base,
				shop_tech_first_day: '2024-06-01',
				shop_tech_last_day: '2024-01-01'
			})
		).toContain('Last day');
	});

	it('rejects dates that are not YYYY-MM-DD', () => {
		// Browsers localize how a date picker looks, but its value is always ISO;
		// anything else should never reach the API.
		expect(draft_error({ ...base, shop_tech_first_day: '06/01/2024' })).toContain('First day');
		expect(draft_error({ ...base, shop_tech_last_day: '2024-6-1' })).toContain('Last day');
	});
});
