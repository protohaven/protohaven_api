export interface ClassTemplate {
	class_id: string;
	name: string;
	hours: number[];
	capacity: number;
	price: number;
	period: number;
	areas: string[];
	clearances: string[];
	approved?: boolean;
	schedulable?: boolean;
}

export interface InstructorOption {
	neon_id: string;
	name: string;
	email: string;
}

export interface SelectedClass {
	id: string;
	tmpl: ClassTemplate;
	starts: [string, string][];
}

export interface ValidationResult {
	valid: boolean;
	errors: string[];
}

export interface ProposalPayload {
	cls_id: string;
	sessions: [string, string, number][];
	skip_validation: boolean;
	instructor_id?: string;
	schedule_id?: string;
}

export interface SchedulerInitial {
	cls_id: string;
	instructor_id?: string;
	sessions: [string, string, number][];
}

export type Templates = Promise<Record<string, ClassTemplate>> | Record<string, ClassTemplate>;
