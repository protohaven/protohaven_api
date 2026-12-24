// TypeScript interfaces for instructor_list.svelte
export interface Instructor {
	neon_id: string | null;
	name: string;
	email: string;
	clearances: string[];
	volunteer_bio?: string;
	volunteer_picture?: string;
}

export interface SearchResult {
	neon_id: string;
	name: string;
	email: string;
}

export interface ToastMessage {
	color: 'success' | 'warning' | 'danger' | 'info';
	msg: string;
	title: string;
}

export type SortType = 'clearances_desc' | 'clearances_asc' | 'name';

export interface InstructorListData {
	enrollment_map: Record<string, string>;
	capabilities?: InstructorCapability[];
	classes?: ClassTemplate[];
}

export interface InstructorCapability {
	id: string;
	name: string;
	email: string;
	neon_id: string | null;
	active: boolean;
	w9?: string;
	direct_deposit?: string;
	bio?: string;
	notes?: string;
	profile_pic?: string;
	classes: Record<string, string>;
	private_instruction?: string[];
	private_instruction_codes?: string[];
	private_instruction_names?: string[];
}

export interface ClearanceCodeOption {
	id: string;
	code?: string | null;
	name?: string | null;
	area?: string | null;
}

export interface PrivateInstructionData {
	options: ClearanceCodeOption[];
	selected: string[];
	airtable_id?: string | null;
	neon_id?: string | null;
}

export interface ClassTemplate {
	name: string;
	approved: boolean;
	schedulable: boolean;
	'clearances earned': string[];
	'age requirement': string;
	capacity: number;
	supply_cost: number;
	price: number;
	hours: number;
	period: string;
	'name (from area)': string;
	'image link': string;
}

export interface InstructorReadiness {
	active_membership?: string;
	capabilities_listed?: string;
	paperwork?: string;
	discord_user?: string;
	[key: string]: unknown;
}

export function is_instructor_onboarded(p: InstructorReadiness | null | undefined): boolean {
	if (!p) {
		return false;
	}
	for (const k of [
		'active_membership',
		'capabilities_listed',
		'paperwork',
		'discord_user'
	] as const) {
		if (
			String(p[k] ?? '')
				.toLowerCase()
				.indexOf('ok') === -1
		) {
			return false;
		}
	}
	return true;
}

export interface WikiDocIssue {
	code: string;
	name: string;
	kind: string;
	label: string;
	category: string;
	message: string;
	url?: string | null;
}

export interface WikiDocState {
	email?: string;
	clearances?: string[];
	issues?: WikiDocIssue[];
	counts?: Record<string, number>;
	total_issues?: number;
	approvals_url?: string;
}

export interface LogFormSession {
	start: string;
	end: string;
	hours: number;
}

export interface LogFormClass {
	schedule_id: string;
	name: string;
	sessions: LogFormSession[];
	/// Google Form checkbox labels this class is scheduled to grant
	tools: string[];
	volunteer: boolean;
	logged: string[];
	prefill?: string;
}

export interface LogFormToolOption {
	value: string;
	code: string;
	name: string;
}

export interface LogFormToolArea {
	area: string;
	options: LogFormToolOption[];
}

export interface LogFormFeedbackQuestion {
	key: string;
	prompt: string;
	options: string[];
	/// Wording for every rating on the scale, e.g. {"1": "Not Confident",
	/// "3": "Neither confident nor unconfident", "5": "Very Confident"}
	labels?: Record<string, string>;
}

export interface LogFormData {
	instructor: { name: string; email: string };
	classes: LogFormClass[];
	fallback_url: string;
	hours: string[];
	session_types: string[];
	session_type_defaults: { single?: string; continue?: string; wrapup?: string };
	tool_areas: LogFormToolArea[];
	feedback: LogFormFeedbackQuestion[];
}

export interface LogFormAttendee {
	name?: string;
	email: string;
	registration_status?: string;
	membership_status?: string;
	roles?: string[];
}

export interface EmailSuggestion {
	email: string;
	name?: string;
	score: number;
}

export interface StudentLookup {
	/// What was typed into the "add a student" box
	query: string;
	/// Whether the query looked like an email address; anything else is a name
	/// search against cached Neon accounts
	is_email: boolean;
	email?: string | null;
	found: boolean;
	name?: string | null;
	membership_status?: string | null;
	roles?: string[];
	error?: string;
	suggestions?: EmailSuggestion[];
}

export interface LogFormStudent {
	email: string;
	name?: string;
	membership_status?: string;
	mark: 'pass' | 'fail';
	attendee: boolean;
}
