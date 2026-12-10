<script type="typescript" lang="ts">
	import { post } from '$lib/api.ts';
	import SchedulerModal from '$lib/scheduler/scheduler_modal.svelte';
	import type {
		ClassTemplate,
		InstructorOption,
		ProposalPayload,
		ValidationResult
	} from '$lib/scheduler/types';

	export let open: boolean;
	export let templates: Record<string, ClassTemplate> = {};
	export let instructors: InstructorOption[] = [];
	export let onScheduled: () => void = () => {};

	function class_label(id: string) {
		return templates[id]?.name || id;
	}

	function validate(
		payload: ProposalPayload,
		signal: AbortSignal | null
	): Promise<ValidationResult> {
		return post('/edu_lead/validate', payload, signal);
	}

	function save(payload: ProposalPayload): Promise<ValidationResult> {
		return post('/edu_lead/push_class', payload);
	}
</script>

<SchedulerModal
	title="Education Lead Class Scheduler"
	show_instructor={true}
	show_class_status={true}
	{open}
	{templates}
	{instructors}
	{class_label}
	on_scheduled={onScheduled}
	{validate}
	{save}
/>
