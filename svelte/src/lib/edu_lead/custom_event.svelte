<script type="typescript" lang="ts">
	import { onMount } from 'svelte';
	import {
		Alert,
		Button,
		Card,
		CardHeader,
		CardTitle,
		CardBody,
		Col,
		Form,
		FormGroup,
		Icon,
		Input,
		InputGroup,
		InputGroupText,
		Label,
		Row,
		Spinner,
		Tooltip
	} from '@sveltestrap/sveltestrap';
	import { get, post } from '$lib/api.ts';
	import type { InstructorListData } from '$lib/instructor/types';
	import MultiSelectChips from './multi_select_chips.svelte';

	export let visible: boolean;
	export let data: InstructorListData | null = null;
	export let instructors_loading = false;
	export let instructors_error: Error | null = null;
	export let on_created: () => void = () => {};

	interface InstructorOption {
		neon_id: string;
		name: string;
		email: string;
	}

	interface CustomEventOption {
		id: string;
		name?: string | null;
		code?: string | null;
	}

	interface CustomEventOptions {
		areas: CustomEventOption[];
		clearance_codes: CustomEventOption[];
		levels?: string[];
	}

	interface CustomEventForm {
		name: string;
		summary: string;
		short_description: string;
		what_you_will_create: string;
		what_to_bring_wear: string;
		clearances_earned: string;
		age_requirement: string;
		price: number;
		supply_cost: number;
		published: boolean;
		capacity: number;
		hours: number;
		start: string;
		areas: string[];
		clearances: string[];
		image_link: string;
		category: string;
		level: string;
		instructor_id: string;
	}

	let instructors: InstructorOption[] = [];
	let area_options: CustomEventOption[] = [];
	let clearance_options: CustomEventOption[] = [];
	let options_loading = true;
	let level_options: string[] = ['Workshop', 'Beginner Project', 'Beginner Skills', 'Intermediate'];
	let options_error: Error | null = null;
	let submitting = false;
	let error: Error | null = null;
	let validation_errors: string[] = [];
	let success = false;

	let form: CustomEventForm = {
		name: '',
		summary: '',
		short_description: '',
		what_you_will_create: '',
		what_to_bring_wear: '',
		clearances_earned: '',
		age_requirement: '16+',
		price: 0,
		supply_cost: 0,
		published: false,
		capacity: 6,
		hours: 3,
		start: '',
		areas: [],
		clearances: [],
		image_link: '',
		category: '',
		level: 'Workshop',
		instructor_id: ''
	};

	$: sorted_instructors = [...instructors].sort((a, b) => a.name.localeCompare(b.name));

	$: {
		if (data) {
			instructors = (data.capabilities || [])
				.filter((c) => Boolean(c.neon_id && c.email))
				.map((c) => ({
					neon_id: String(c.neon_id),
					name: c.name,
					email: c.email
				}));
		}
	}

	onMount(() => {
		options_loading = true;
		get('/edu_lead/custom_event_options')
			.then((data: CustomEventOptions) => {
				area_options = data.areas || [];
				clearance_options = data.clearance_codes || [];
				if (data.levels && data.levels.length > 0) {
					level_options = data.levels.includes('Workshop')
						? data.levels
						: ['Workshop', ...data.levels];
				}
			})
			.catch((err) => {
				options_error = err;
			})
			.finally(() => {
				options_loading = false;
			});
	});

	function prefill_techs_defaults() {
		form = {
			...form,
			name: '',
			capacity: 6,
			hours: 3,
			start: '',
			published: false,
			areas: [],
			clearances: []
		};
		validation_errors = [];
		error = null;
		success = false;
	}

	function submit() {
		validation_errors = [];
		error = null;
		success = false;
		if (!form.name.trim().length) {
			validation_errors = ['Name is required'];
			return;
		}
		if (!form.instructor_id) {
			validation_errors = ['Instructor is required'];
			return;
		}
		if (!form.start) {
			validation_errors = ['Start date and time is required'];
			return;
		}
		submitting = true;
		const areas = form.areas.map((id) => area_options.find((opt) => opt.id === id)?.name || id);
		const clearances = form.clearances.map((id) => {
			const opt = clearance_options.find((o) => o.id === id);
			return opt?.name || opt?.code || id;
		});
		post('/edu_lead/custom_event', {
			name: form.name.trim(),
			summary: form.summary,
			short_description: form.short_description,
			what_you_will_create: form.what_you_will_create,
			what_to_bring_wear: form.what_to_bring_wear,
			clearances_earned: form.clearances_earned,
			age_requirement: form.age_requirement,
			price: form.price,
			supply_cost: form.supply_cost,
			published: form.published,
			capacity: form.capacity,
			hours: form.hours,
			start: form.start,
			areas,
			clearances,
			image_link: form.image_link,
			category: form.category,
			level: form.level,
			instructor_id: form.instructor_id
		})
			.then((rep) => {
				if (!rep.valid) {
					validation_errors = rep.errors || [];
					return;
				}
				success = true;
				on_created();
			})
			.catch((err) => {
				error = err;
			})
			.finally(() => (submitting = false));
	}
</script>

{#if visible}
	<Card>
		<CardHeader>
			<CardTitle>Custom Event</CardTitle>
		</CardHeader>
		<CardBody>
			<p>
				Create a one-off event directly on the Schedule table. No Class Template is required; the
				normal class scheduling validation still applies.
			</p>

			<div class="mb-3">
				<Button color="secondary" on:click={prefill_techs_defaults}>
					Use /techs event defaults
				</Button>
			</div>

			{#if error}
				<Alert color="danger">{String(error)}</Alert>
			{/if}
			{#if instructors_error}
				<Alert color="danger">Failed to load instructors: {String(instructors_error)}</Alert>
			{/if}
			{#if options_error}
				<Alert color="danger"
					>Failed to load Areas and Clearances options: {String(options_error)}</Alert
				>
			{/if}
			{#if success}
				<Alert color="success">
					Custom event added to the Schedule table. It will be posted by the next
					<strong>post_classes</strong> run.
				</Alert>
			{/if}
			{#if validation_errors.length > 0}
				<Alert color="danger">
					<ul class="mb-0">
						{#each validation_errors as e}
							<li>{e}</li>
						{/each}
					</ul>
				</Alert>
			{/if}

			<Form>
				<FormGroup>
					<Row>
						<Col md="6">
							<Label for="custom_event_name">Name</Label>
							<Input id="custom_event_name" bind:value={form.name} />
						</Col>
						<Col md="6">
							<Label for="custom_event_instructor">Instructor</Label>
							{#if instructors_loading}
								<div class="d-flex align-items-center gap-2 py-2" aria-live="polite">
									<Spinner size="sm" aria-label="Loading instructors..." />
									<span class="text-muted">Loading instructors...</span>
								</div>
							{:else}
								<Input type="select" id="custom_event_instructor" bind:value={form.instructor_id}>
									<option value="">Select instructor...</option>
									{#each sorted_instructors as inst}
										<option value={inst.neon_id}>{inst.name} ({inst.email})</option>
									{/each}
								</Input>
							{/if}
						</Col>
					</Row>
					<Row>
						<Col md="3">
							<Label for="custom_event_start">Start</Label>
							<Input type="datetime-local" id="custom_event_start" bind:value={form.start} />
						</Col>
						<Col md="3">
							<Label for="custom_event_hours">Duration (hours)</Label>
							<Input type="number" id="custom_event_hours" bind:value={form.hours} />
						</Col>
						<Col md="3">
							<Label for="custom_event_capacity">Capacity</Label>
							<Input type="number" id="custom_event_capacity" bind:value={form.capacity} />
						</Col>
						<Col md="3">
							<Label for="custom_event_price">Price</Label>
							<InputGroup>
								<InputGroupText>$</InputGroupText>
								<Input
									type="number"
									min="0"
									step="1"
									id="custom_event_price"
									bind:value={form.price}
								/>
							</InputGroup>
						</Col>
					</Row>
					<Row>
						<Col md="3">
							<Label for="custom_event_supply_cost">Supply Cost</Label>
							<InputGroup>
								<InputGroupText>$</InputGroupText>
								<Input
									type="number"
									min="0"
									step="1"
									id="custom_event_supply_cost"
									bind:value={form.supply_cost}
								/>
							</InputGroup>
						</Col>
						<Col md="3">
							<Label for="custom_event_published" class="d-block">Visibility</Label>
							<Input
								type="checkbox"
								id="custom_event_published"
								label="Public / listed"
								bind:checked={form.published}
							/>
						</Col>
						<Col md="6">
							<MultiSelectChips
								label="Areas"
								input_id="custom_event_areas"
								search_label="Search areas"
								options={area_options}
								loading={options_loading}
								bind:selected={form.areas}
							/>
						</Col>
					</Row>
					<Row>
						<Col md="6">
							<MultiSelectChips
								label="Clearances"
								input_id="custom_event_clearances"
								search_label="Search clearances"
								help_text="Prepopulates the instructor log form with tool clearance codes."
								options={clearance_options}
								loading={options_loading}
								bind:selected={form.clearances}
							/>
						</Col>
						<Col md="6">
							<Label for="custom_event_image_link">Image Link</Label>
							<Input id="custom_event_image_link" bind:value={form.image_link} />
						</Col>
					</Row>
					<Row>
						<Col md="6">
							<Label for="custom_event_summary">Summary (max 140 chars)</Label>
							<Input type="textarea" id="custom_event_summary" bind:value={form.summary} />
						</Col>
						<Col md="6">
							<Label for="custom_event_short_description">Short Description</Label>
							<Input
								type="textarea"
								id="custom_event_short_description"
								bind:value={form.short_description}
							/>
						</Col>
					</Row>
					<Row>
						<Col md="6">
							<Label for="custom_event_what_you_will_create">What you Will Create</Label>
							<Input
								type="textarea"
								id="custom_event_what_you_will_create"
								bind:value={form.what_you_will_create}
							/>
						</Col>
						<Col md="6">
							<Label for="custom_event_what_to_bring_wear">What to Bring/Wear</Label>
							<Input
								type="textarea"
								id="custom_event_what_to_bring_wear"
								bind:value={form.what_to_bring_wear}
							/>
						</Col>
					</Row>
					<Row>
						<Col md="6">
							<Label for="custom_event_clearances_earned">Clearances Earned</Label>
							<Input
								type="textarea"
								id="custom_event_clearances_earned"
								bind:value={form.clearances_earned}
							/>
							<div class="form-text">Text shown in the class description.</div>
						</Col>
						<Col md="6">
							<Label for="custom_event_age_requirement">Age Requirement</Label>
							<Input
								type="textarea"
								id="custom_event_age_requirement"
								bind:value={form.age_requirement}
							/>
						</Col>
					</Row>
					<Row>
						<Col md="6">
							<Label for="custom_event_category">
								Category
								<span
									id="custom_event_category_info"
									class="ms-1 text-muted"
									style="cursor: help;"
									tabindex="0"
									role="button"
									aria-label="Category info"
									title="Text shown over the class image on protohaven.org/events"
								>
									<Icon name="info-circle" />
								</span>
							</Label>
							<Tooltip target="custom_event_category_info" placement="top">
								Text shown over the class image on protohaven.org/events
							</Tooltip>
							<Input id="custom_event_category" bind:value={form.category} />
						</Col>
						<Col md="6">
							<Label for="custom_event_level">Level</Label>
							<Input type="select" id="custom_event_level" bind:value={form.level}>
								<option value="">Select level...</option>
								{#each level_options as lvl}
									<option value={lvl}>{lvl}</option>
								{/each}
							</Input>
						</Col>
					</Row>
					<div class="d-flex justify-content-end">
						<Button color="primary" on:click={submit} disabled={submitting}>
							{#if submitting}<Spinner size="sm" />{/if}
							Create Custom Event
						</Button>
					</div>
				</FormGroup>
			</Form>
		</CardBody>
	</Card>
{/if}
