/** Helpers for the structured (non-free-text) editors used on the tech roster. */

export const SHIFT_DAYS = [
	'Sunday',
	'Monday',
	'Tuesday',
	'Wednesday',
	'Thursday',
	'Friday',
	'Saturday'
];

export const SHIFT_APS = ['AM', 'PM'];

/** Sentinel option value for the "Custom" entry in the area lead dropdown */
export const CUSTOM_AREA = '__custom__';

export interface Shift {
	day: string;
	ap: string;
}

export interface AreaOption {
	name: string;
	lead_names: string[];
	lead_emails: string[];
}

/** Matches a weekday name, tolerating abbreviations found in older data (e.g. "Sun") */
function match_day(raw: string): string {
	const v = (raw || '').trim().toLowerCase();
	if (!v) {
		return '';
	}
	const exact = SHIFT_DAYS.find((d) => d.toLowerCase() === v);
	if (exact) {
		return exact;
	}
	if (v.length >= 3) {
		const matches = SHIFT_DAYS.filter((d) => d.toLowerCase().startsWith(v));
		if (matches.length === 1) {
			return matches[0];
		}
	}
	return '';
}

/** Parses a shift ("Sunday AM", ["Sunday", "AM"], ...) into its parts. Unknown
 * or missing shifts return an empty day, which the UI renders as "None". */
export function parse_shift(raw: string | (string | null)[] | null | undefined): Shift {
	const text = Array.isArray(raw) ? raw.filter(Boolean).join(' ') : raw || '';
	const parts = text.trim().split(/\s+/).filter(Boolean);
	const day = match_day(parts[0] || '');
	if (!day) {
		return { day: '', ap: '' };
	}
	return { day, ap: (parts[1] || '').trim().toUpperCase() === 'PM' ? 'PM' : 'AM' };
}

/** Serializes a shift back to the "<Day> <AM|PM>" format stored in Neon */
export function format_shift(shift: Shift): string {
	if (!shift.day) {
		return '';
	}
	return `${shift.day} ${shift.ap === 'PM' ? 'PM' : 'AM'}`;
}

/** Builds dropdown options from the /techs/area_leads response, along with the
 * techs that already lead each area. */
export function area_options(
	area_leads: Record<string, { name?: string; email?: string }[]> | null | undefined
): AreaOption[] {
	return Object.entries(area_leads || {})
		.map(([name, leads]) => ({
			name,
			lead_names: (leads || []).map((l) => (l.name || l.email || '').trim()).filter(Boolean),
			lead_emails: (leads || []).map((l) => (l.email || '').trim().toLowerCase()).filter(Boolean)
		}))
		.sort((a, b) => a.name.localeCompare(b.name));
}

/** Dropdown label for an area, e.g. "Woodshop (John Doe)" when it already has a lead */
export function area_label(area: AreaOption): string {
	if (area.lead_names.length === 0) {
		return area.name;
	}
	return `${area.name} (${area.lead_names.join(', ')})`;
}

/** Areas that already have a lead can't be assigned to someone else */
export function area_disabled(area: AreaOption, tech_email: string | null | undefined): boolean {
	if (area.lead_names.length === 0) {
		return false;
	}
	return !area.lead_emails.includes((tech_email || '').trim().toLowerCase());
}

export interface AreaLeadSelection {
	select: string;
	custom: string;
}

/** Maps a stored area lead value onto the dropdown: a known area is selected
 * directly, anything else is shown via the "Custom" option. */
export function resolve_area_lead(
	current: string | string[] | null | undefined,
	options: AreaOption[]
): AreaLeadSelection {
	const v = (Array.isArray(current) ? current.join(', ') : current || '').trim();
	if (!v) {
		return { select: '', custom: '' };
	}
	const match = options.find((o) => o.name.toLowerCase() === v.toLowerCase());
	if (match) {
		return { select: match.name, custom: '' };
	}
	return { select: CUSTOM_AREA, custom: v };
}

/** Converts the dropdown selection (plus any custom text) back to a stored value */
export function format_area_lead(select: string, custom: string): string {
	if (select === CUSTOM_AREA) {
		return (custom || '').trim();
	}
	return select || '';
}

/** Returns a human-readable reason the draft can't be saved, or '' if it's valid */
export function draft_error(draft: {
	shop_tech_first_day: string;
	shop_tech_last_day: string;
	area_lead_select: string;
	area_lead_custom: string;
}): string {
	if (draft.area_lead_select === CUSTOM_AREA && !draft.area_lead_custom.trim()) {
		return 'Enter a custom area lead, or select an area from the list';
	}
	if (
		draft.shop_tech_first_day &&
		draft.shop_tech_last_day &&
		draft.shop_tech_last_day < draft.shop_tech_first_day
	) {
		return 'Last day must be on or after first day';
	}
	return '';
}
