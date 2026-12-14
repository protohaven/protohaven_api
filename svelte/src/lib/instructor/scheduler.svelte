<script type="typescript" lang="ts">
	import { post } from '$lib/api.ts';
	import SchedulerModal from '$lib/scheduler/scheduler_modal.svelte';
	import type { ProposalPayload, Templates, ValidationResult } from '$lib/scheduler/types';

	export let open: boolean;
	export let templates: Templates = {};
	export let classes: Record<string, string> = {};
	export let email: string;

	function class_label(id: string) {
		return classes[id] || id;
	}

	function validate(
		payload: ProposalPayload,
		signal: AbortSignal | null
	): Promise<ValidationResult> {
		return post('/instructor/validate?email=' + encodeURIComponent(email), payload, signal);
	}

	function save(payload: ProposalPayload): Promise<ValidationResult> {
		return post('/instructor/push_class?email=' + encodeURIComponent(email), payload);
	}
</script>

<SchedulerModal title="Class Scheduler" {open} {templates} {class_label} {validate} {save} />
