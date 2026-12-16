<script type="typescript" lang="ts">
	import { onMount } from 'svelte';
	import {
		Dropdown,
		DropdownMenu,
		DropdownItem,
		DropdownToggle,
		Row,
		Col,
		Button,
		Icon,
		Input,
		Modal,
		ModalHeader,
		ModalBody,
		ModalFooter,
		Spinner,
		ListGroup,
		ListGroupItem,
		Badge,
		Alert
	} from '@sveltestrap/sveltestrap';
	import type {
		ClassTemplate,
		InstructorOption,
		ProposalPayload,
		SchedulerInitial,
		SelectedClass,
		Templates,
		ValidationResult
	} from './types';

	export let open: boolean;
	export let title = 'Class Scheduler';
	export let templates: Templates = {};
	export let class_label: (id: string) => string = (id) => id;
	export let instructors: InstructorOption[] = [];
	export let show_instructor = false;
	export let show_class_status = false;
	export let validate: (
		payload: ProposalPayload,
		signal: AbortSignal | null
	) => Promise<ValidationResult> = async () => ({
		valid: false,
		errors: ['Validation is not configured']
	});
	export let save: (payload: ProposalPayload) => Promise<ValidationResult> = async () => ({
		valid: false,
		errors: ['Save is not configured']
	});
	export let on_scheduled: () => void = () => {};
	export let initial: SchedulerInitial | null = null;

	function as_promise(value: Templates): Promise<Record<string, ClassTemplate>> {
		return value instanceof Promise ? value : Promise.resolve(value);
	}

	$: template_promise = as_promise(templates);

	let ovr = false;
	let validation_override = '';
	$: ovr = validation_override.length > 32;

	function day_of_week(date: string) {
		const days = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
		return days[new Date(`${date} 12:00pm`).getDay()];
	}

	function human_time(timestr: string) {
		const sp = timestr.split(':');
		const hour = parseInt(sp[0], 10);
		const h12 = hour < 13 ? hour : hour % 12;
		const h = h12.toString().padStart(2, '0');
		const ap = hour < 12 ? 'AM' : 'PM';
		return `${h}:${sp[1].trim()}${ap}`;
	}

	function candidate_times() {
		const times: string[] = [];
		const MAX_HR = 24;
		const MIN_HR = 0;
		for (let hour = MIN_HR; hour <= MAX_HR; hour++) {
			for (const minute of hour < MAX_HR ? [0, 30] : [0]) {
				const h = hour.toString().padStart(2, '0');
				const m = minute.toString().padStart(2, '0');
				times.push(`${h}:${m}`);
			}
		}
		return times;
	}

	let selected_instructor: InstructorOption | null = null;
	let selected: SelectedClass | null = null;

	$: sorted_instructors = [...instructors].sort((a, b) => a.name.localeCompare(b.name));

	function sorted_templates(values: ClassTemplate[]) {
		return [...values].sort((a, b) => a.name.localeCompare(b.name));
	}

	let running = false;

	function default_starts(hours: number[]) {
		return Array.from({ length: hours.length || 1 }, (_, i) => {
			const date = new Date();
			date.setDate(date.getDate() + 14 + i);
			return [date.toISOString().split('T')[0].slice(0, 10), '18:00'] as [string, string];
		});
	}

	async function prefill(init: SchedulerInitial) {
		reset();
		const tt = await template_promise;
		const tmpl = tt[init.cls_id];
		if (!tmpl) {
			validation_result = {
				valid: false,
				errors: [`Class template not found: ${init.cls_id}`]
			};
			return;
		}

		selected_instructor = instructors.find((inst) => inst.neon_id === init.instructor_id) || null;
		const n = tmpl.hours.length || init.sessions.length || 1;
		const starts = default_starts(tmpl.hours).slice(0, n);
		init.sessions.forEach(([date, time], i) => {
			if (i < n) {
				starts[i] = [date, time];
			}
		});
		selected = {
			id: init.cls_id,
			tmpl,
			starts
		};
		do_validate();
	}

	onMount(() => {
		if (initial) {
			prefill(initial);
		}
	});

	async function select(cls_id: string) {
		const tt = await template_promise;
		const tmpl = tt[cls_id];
		selected = {
			id: cls_id,
			tmpl,
			starts: default_starts(tmpl.hours)
		};
		do_validate();
	}

	function set_start_time(i: number, time: string) {
		if (selected) {
			selected.starts[i][1] = time;
		}
	}

	function post_data(): ProposalPayload {
		if (!selected) {
			throw new Error('No class selected');
		}
		if (show_instructor && !selected_instructor) {
			throw new Error('No instructor selected');
		}
		const sel = selected;
		const sessions = sel.starts.map(([date, time], i) => {
			return [date, time, sel.tmpl.hours[i]] as [string, string, number];
		});
		return {
			cls_id: sel.id,
			sessions,
			skip_validation: ovr,
			...(selected_instructor ? { instructor_id: selected_instructor.neon_id } : {})
		};
	}

	const DEBOUNCE_MS = 1000;
	let debounce_timeout: ReturnType<typeof setTimeout> | null = null;
	let controller = new AbortController();
	function do_validate_debounced() {
		if (controller) {
			controller.abort();
			controller = new AbortController();
		}
		if (debounce_timeout) {
			clearTimeout(debounce_timeout);
			debounce_timeout = null;
		}
		debounce_timeout = setTimeout(do_validate, DEBOUNCE_MS);
	}

	let validation_result: ValidationResult = { valid: false, errors: [] };
	function do_validate() {
		running = true;
		validate(post_data(), controller ? controller.signal : null)
			.then((data) => {
				validation_result = { valid: data.valid, errors: data.errors };
			})
			.catch((err) => {
				if (err.toString().startsWith('AbortError')) {
					console.error(err);
				} else {
					validation_result = {
						valid: false,
						errors: [`Validation request error: ${err}`, 'Contact #software channel in Discord']
					};
				}
			})
			.finally(() => (running = false));
	}

	function reset() {
		selected = null;
		selected_instructor = null;
		validation_override = '';
		validation_result = { valid: false, errors: [] };
	}

	function save_schedule() {
		running = true;
		save(post_data())
			.then((rep) => {
				if (rep.valid) {
					open = false;
					reset();
					on_scheduled();
				} else {
					validation_result = rep;
				}
			})
			.catch((err) => {
				validation_result = {
					valid: false,
					errors: [`Save error: ${err}`, 'Contact #software channel in Discord']
				};
			})
			.finally(() => (running = false));
	}
</script>

<Modal size="lg" isOpen={open}>
	<ModalHeader>{title}</ModalHeader>
	<ModalBody>
		{#if show_instructor}
			<h5>Instructor</h5>
			<Dropdown autoClose={true} class="my-3">
				<DropdownToggle caret disabled={instructors.length === 0}>
					{#if !selected_instructor}
						{instructors.length} instructor(s)
					{:else}
						{selected_instructor.name} ({selected_instructor.email})
					{/if}
				</DropdownToggle>
				<DropdownMenu>
					{#each sorted_instructors as inst}
						<DropdownItem
							on:click={() => {
								selected_instructor = inst;
								selected = null;
								validation_result = { valid: false, errors: [] };
							}}
						>
							{inst.name} ({inst.email})
						</DropdownItem>
					{/each}
				</DropdownMenu>
			</Dropdown>
		{/if}

		<h5>Select a class to schedule</h5>
		{#if show_instructor && !selected_instructor}
			<Alert color="info">Select an instructor above to schedule on their behalf.</Alert>
		{:else}
			{#await template_promise}
				<Spinner /> Loading...
			{:then tt}
				{#if Object.keys(tt).length === 0}
					<Alert color="warning">No class templates loaded.</Alert>
				{:else}
					<Dropdown autoClose={true} class="my-3">
						<DropdownToggle caret>
							{#if !selected}
								{Object.keys(tt).length} option(s)
							{:else}
								{class_label(selected.id)}
							{/if}
						</DropdownToggle>
						<DropdownMenu>
							{#each sorted_templates(Object.values(tt)) as t}
								<DropdownItem on:click={() => select(t.class_id)}>
									{t.name}
									{#if show_class_status && !t.schedulable}
										<Badge
											color="warning"
											class="ms-1"
											title="This badge is shown when the Airtable Class Templates 'Schedulable' checkbox is unchecked."
										>
											Not schedulable by instructors
										</Badge>
									{/if}
									{#if show_class_status && !t.approved}
										<Badge
											color="secondary"
											class="ms-1"
											title="This badge is shown when the Airtable Class Templates 'Approved' checkbox is unchecked."
										>
											Not approved
										</Badge>
									{/if}
								</DropdownItem>
							{/each}
						</DropdownMenu>
					</Dropdown>
				{/if}
			{:catch error}
				<Alert color="danger">{error.message.replace('Invalid reply from server: ', '')}</Alert>
			{/await}
		{/if}

		{#if selected}
			<div><strong>Session Hours:</strong> {selected.tmpl.hours.join(', ')}</div>
			<div><strong>Capacity:</strong> {selected.tmpl.capacity}</div>
			<div><strong>Price:</strong> ${selected.tmpl.price}</div>
			<div><strong>Min days between runs:</strong> {selected.tmpl.period}</div>
			<div><strong>Areas:</strong> {selected.tmpl.areas.join(', ')}</div>
			<div><strong>Clearances earned:</strong></div>
			{#if selected.tmpl.clearances.length > 0}
				<ListGroup>
					{#each selected.tmpl.clearances as clr}
						<ListGroupItem>{clr}</ListGroupItem>
					{/each}
				</ListGroup>
			{:else}
				None
			{/if}

			{#if show_class_status && !selected.tmpl.schedulable}
				<Alert
					color="warning"
					class="mt-3"
					title="This message is shown when the Airtable Class Templates 'Schedulable' checkbox is unchecked."
				>
					This class is not marked as Schedulable by instructors. Education Leads may still schedule
					it here.
				</Alert>
			{/if}

			<h5>Select times for each session</h5>
			{#each selected.starts as start, i}
				<Row>
					<Col>
						{day_of_week(start[0])}
					</Col>
					<Col>
						<Input
							type="date"
							placeholder="Start"
							bind:value={selected.starts[i][0]}
							on:change={do_validate_debounced}
						/>
					</Col>
					<Col>
						<Dropdown autoClose={true}>
							<DropdownToggle caret>
								{human_time(start[1])}
							</DropdownToggle>
							<DropdownMenu class="dropdown-menu-scrollable">
								{#each candidate_times() as time}
									<DropdownItem
										on:click={() => {
											set_start_time(i, time);
											do_validate_debounced();
										}}
										active={start[1] === time}
									>
										{human_time(time)}
									</DropdownItem>
								{/each}
							</DropdownMenu>
						</Dropdown>
					</Col>
					<Col xs="auto">
						({selected.tmpl.hours[i]}hr session)
					</Col>
				</Row>
			{/each}
		{/if}

		{#if validation_result.errors.length > 0}
			<h5 class="my-3">Validation errors found:</h5>
			<ListGroup>
				{#each validation_result.errors as e}
					<ListGroupItem color="warning">{e}</ListGroupItem>
				{/each}
			</ListGroup>
			<p>
				<em
					>Type "I own the consequences of my actions" into the box below to ignore all errors and
					proceed.</em
				>
			</p>
			<Input class="my-3" type="text" placeholder="" bind:value={validation_override} />
			{#if validation_override}
				<p>
					<em
						>An automated message will be sent to the Education Leads, but <strong
							>you are responsible for telling them about this class being scheduled without
							validation.</strong
						></em
					>
				</p>
			{/if}
		{/if}
	</ModalBody>
	<ModalFooter>
		{#if running}<Spinner />Validating....{/if}
		{#if !running && validation_result.valid}All validation checks passed <Icon
				name="check-all"
			/>{/if}
		{#if selected && (!show_instructor || selected_instructor) && !running && !validation_result.valid}
			Some validation checks failed <Icon name="exclamation-triangle" />
			{#if ovr}<strong> proceed anyways?</strong>{/if}
		{/if}
		<Button
			on:click={save_schedule}
			disabled={!selected ||
				(show_instructor && !selected_instructor) ||
				(!ovr && (running || !validation_result.valid))}
		>
			Save
		</Button>
		<Button on:click={() => (open = false)} disabled={running}>Close</Button>
	</ModalFooter>
</Modal>

<style>
	h5 {
		margin-top: 20px;
	}
	:global(.dropdown-menu-scrollable) {
		max-height: 300px;
		overflow-y: auto;
	}
</style>
