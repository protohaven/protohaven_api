export interface DocPage {
	url: string;
	approved_revision: boolean;
	thresh: number;
	approvals: Record<string, unknown>;
}

export interface DocsByCategory {
	[category: string]: DocPage[] | string | undefined;
}

export interface DocState {
	status: string;
	color: string;
	url?: string;
}

export interface ToolStateItem {
	name: string;
	code: string | null;
	clearance_code?: string | null;
	reservable?: boolean;
	status: string;
	message: string;
	date: string;
	modified: number;
	area: string[];
	docs_err?: boolean;
	clearance_doc?: DocState | null;
	tutorial_doc?: DocState | null;
}

export const TOOL_STATUSES = [
	{
		label: 'Red',
		color: 'danger',
		description: 'Tools marked Red (non-functional or unsafe); excludes Grey (N/A) tools'
	},
	{
		label: 'Yellow',
		color: 'warning',
		description: 'Tools marked Yellow (usable with caution); excludes Grey (N/A) tools'
	},
	{
		label: 'Blue',
		color: 'info',
		description: 'Tools marked Blue (needs set-up); excludes Grey (N/A) tools'
	},
	{
		label: 'Green',
		color: 'success',
		description: 'Tools marked Green (fully operational); excludes Grey (N/A) tools'
	},
	{
		label: 'Unknown',
		color: 'secondary',
		description: 'Tools with unknown maintenance status; excludes Grey (N/A) tools'
	}
] as const;

export const DOC_STATUSES = [
	{
		label: 'Missing',
		color: 'danger',
		description:
			'Clearance tools (matched in Clearance Codes) missing a clearance doc, plus reservable tools missing a tutorial doc'
	},
	{
		label: 'No approval',
		color: 'warning',
		description:
			'Clearance docs on clearance tools or tutorial docs on any tool lacking required approvals'
	},
	{
		label: 'Duplicate',
		color: 'purple',
		description:
			'Clearance or tutorial docs matching multiple BookStack pages for the same tool code (expecting exactly 1 page)'
	},
	{
		label: 'Approved',
		color: 'success',
		description:
			'Approved clearance docs on clearance tools and approved tutorial docs on any tool (including non-reservable tools)'
	},
	{
		label: 'Unexpected',
		color: 'orange',
		description:
			'Clearance docs linked to tools with no matching code in the Airtable Clearance Codes table'
	}
] as const;

export function tool_status_label(status: string): string {
	const s = status.toLowerCase();
	if (s.startsWith('red')) {
		return 'Red';
	}
	if (s.startsWith('yellow')) {
		return 'Yellow';
	}
	if (s.startsWith('blue')) {
		return 'Blue';
	}
	if (s.startsWith('green')) {
		return 'Green';
	}
	return 'Unknown';
}

export function doc_status_label(doc?: { status: string; color?: string } | null): string | null {
	if (!doc) {
		return null;
	}
	if (doc.color === 'orange' || doc.status.startsWith('unexpected')) {
		return 'Unexpected';
	}
	if (doc.status.startsWith('expecting exactly 1 page')) {
		return 'Duplicate';
	}
	if (doc.status === 'approved') {
		return 'Approved';
	}
	if (doc.status === 'missing') {
		return 'Missing';
	}
	return 'No approval';
}
