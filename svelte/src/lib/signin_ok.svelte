<script type="typescript" lang="ts">
	import {
		Alert,
		Icon,
		Input,
		Image,
		Button,
		Row,
		Col,
		Card,
		CardHeader,
		CardTitle,
		CardSubtitle,
		CardBody,
		Badge,
		Tooltip
	} from '@sveltestrap/sveltestrap';
	import { post } from '$lib/api.ts';

	type Announcement = {
		Title: string;
		Message: string;
	};

	type Violation = {
		fields: {
			Calculation: string;
			'Section (from Relevant Sections)': string;
			Notes: string;
			Evidence?: Array<{ thumbnails: { large: { url: string } } }>;
		};
	};

	type Reservation = {
		id: string | number;
		is_signed_in_member: boolean;
		area: string;
		resource: string;
		start: string;
		end: string;
		name: string;
	};

	type ReservationGroup = Record<string, Reservation[]>;

	type Recommendation = {
		id: string;
		name: string;
		description: string;
		start: string;
		humanized_start: string;
		areas: string[];
		clearances: string[];
		url: string;
		image_url: string | null;
		price: number | null;
		discount_pct: number;
		discounted_price: number | null;
	};

	const PRIVATE_INSTRUCTION_URL =
		'https://form.asana.com/?k=YXgO7epJe3brNGLS6sOw7A&d=1199692158232291';

	export let on_close: (response: string | null) => void;
	export let on_enroll: () => void;
	export let name: string;
	export let guest: boolean = false;
	export let radioGroup: string | null = null;
	export let announcements: Announcement[] = [];
	export let violations: Violation[] = [];
	export let reservations: Reservation[] = [];
	export let recommendations: Recommendation[] = [];
	export let nfc_token_ids: string[] = [];
	export let enable_nfc_enroll = false;
	export let neon_id: string = '';
	export let email: string | null = null;

	let count = 15;
	let opted_out = false;
	let pre_opt_out_recommendations: Recommendation[] = [];
	function updateTimer() {
		count = count - 1;
	}
	function extendTimer() {
		count = 45;
	}
	addEventListener('keypress', extendTimer);
	addEventListener('mousemove', extendTimer);

	// Group reservations by owner and area
	$: groupedReservations = ((): [ReservationGroup, ReservationGroup] => {
		const grouped: [ReservationGroup, ReservationGroup] = [{}, {}];
		for (const r of reservations) {
			const k = r.is_signed_in_member ? 0 : 1;
			if (!grouped[k][r.area]) {
				grouped[k][r.area] = [];
			}
			grouped[k][r.area].push(r);
		}
		return grouped;
	})();

	let interval = setInterval(updateTimer, 1000);
	$: if (count === 0) {
		clearInterval(interval);
		on_close(radioGroup);
	}

	function fmtPrice(price: number | null) {
		if (price === null) return '';
		return price.toLocaleString('en-US', { style: 'currency', currency: 'USD' });
	}

	async function opt_out_from_recommendations() {
		try {
			pre_opt_out_recommendations = recommendations;
			await post('/welcome/recommendations_opt_out', {
				email,
				neon_id
			});
			recommendations = [];
			opted_out = true;
		} catch (err) {
			console.error(err);
		}
	}

	async function opt_in_to_recommendations() {
		try {
			await post('/welcome/recommendations_opt_in', {
				email,
				neon_id
			});
			if (pre_opt_out_recommendations.length > 0) {
				recommendations = pre_opt_out_recommendations;
				pre_opt_out_recommendations = [];
			}
			opted_out = false;
		} catch (err) {
			console.error(err);
		}
	}
</script>

<Card>
	<Row class="text-center my-3">
		{#if !guest}
			<h2>Welcome, {name}!</h2>
			{#if announcements.length == 0 && violations.length == 0 && nfc_token_ids.length > 0}<p>
					You're all set!
				</p>{/if}
		{:else}
			<h2>Welcome guest!</h2>
			<p>You're all set! But if you have a moment, we'd appreciate your feedback...</p>
		{/if}
	</Row>

	{#if !guest && nfc_token_ids.length === 0 && enable_nfc_enroll}
		<Alert color="info" class="text-center">
			<h4 class="my-2">Want to sign in faster?</h4>
			<p class="mb-3">Enroll an NFC tag to sign in with just a tap.</p>
			<Row class="justify-content-center mb-2">
				<Col sm={{ size: 'auto' }}>
					<Button
						color="success"
						size="lg"
						on:click={() => {
							clearInterval(interval);
							on_enroll();
						}}
					>
						<Icon name="circle-square" />
						Enroll NFC Tag
					</Button>
				</Col>
			</Row>
		</Alert>
	{/if}

	{#if guest}
		<Row class="text-left justify-content-center my-3">
			<Col sm={{ size: 'auto' }}>
				<h4>How did you hear about us?</h4>
				{#each ['Friend/colleague/family', 'Google search', 'Protohaven booth at community event', 'Social media', 'Legacy TechShop', 'Drove/biked/walked by', 'Gift', 'Other'] as value}
					<Input
						type="radio"
						bind:group={radioGroup}
						{value}
						label={value.charAt(0).toUpperCase() + value.slice(1)}
					/>
				{/each}
			</Col>
		</Row>
	{/if}

	{#if violations.length > 0}
		<Alert color="warning">
			<h4 class="my-2 text-center">You have one or more active policy violations:</h4>
			{#each violations as v}
				<Card class="m-2">
					<CardHeader><CardTitle>{v.fields.Calculation}</CardTitle></CardHeader>
					<CardBody>
						<p>Violations: <strong>{v.fields['Section (from Relevant Sections)']}</strong></p>
						<p>Notes: {v.fields.Notes}</p>
						{#if v.fields.Evidence}
							{#each v.fields.Evidence as e}
								<Image thumbnail style="height: 150px !important;" src={e.thumbnails.large.url} />
							{/each}
						{/if}
					</CardBody>
				</Card>
			{/each}
			<h4 class="text-center">Please see a shop tech or staff to resolve them.</h4></Alert
		>
	{/if}

	{#if announcements.length > 0}
		{#each announcements as a}
			<Card class="m-2">
				<CardHeader><CardTitle>{a.Title}</CardTitle></CardHeader>
				<CardBody>
					<div class="announcement-message">{a.Message}</div>
				</CardBody>
			</Card>
		{/each}
	{/if}

	{#if recommendations.length > 0}
		<Card class="m-2">
			<CardHeader>
				<CardTitle>Upcoming:</CardTitle>
				<CardSubtitle>Events you might be interested in.</CardSubtitle>
			</CardHeader>
			<CardBody>
				{#each recommendations as rec}
					<div class="recommendation mb-2">
						<a href={rec.url} target="_blank" rel="noreferrer">
							<strong>{rec.name}</strong>
						</a>
						<div class="text-muted">
							{rec.humanized_start}
						</div>
						{#if rec.clearances && rec.clearances.length > 0}
							<div class="text-muted">Clearances earned: {rec.clearances.join(', ')}</div>
						{/if}
						{#if rec.price !== null}
							<div>
								<strong>{fmtPrice(rec.price)}</strong>
								{#if rec.discount_pct > 0 && rec.discounted_price !== null}
									<span class="text-success">
										&middot; {fmtPrice(rec.discounted_price)} for members ({rec.discount_pct}% off)
									</span>
								{/if}
							</div>
						{/if}
					</div>
				{/each}
				{#if !guest}
					<div class="text-center mt-3">
						<Button
							color="link"
							size="sm"
							class="text-muted p-0"
							on:click={opt_out_from_recommendations}
						>
							Opt out from recommendations
						</Button>
					</div>
				{/if}
				<div class="text-muted mt-3">
					If you need a clearance fast, we offer
					<a href={PRIVATE_INSTRUCTION_URL} target="_blank" rel="noreferrer">
						Private Instruction
					</a>
				</div>
			</CardBody>
		</Card>
	{/if}

	{#if opted_out}
		<Alert color="success" class="text-center">
			Opt-out recorded. You won't see class recommendations on future sign-ins.
			<div class="mt-2">
				<Button color="link" size="sm" on:click={opt_in_to_recommendations}>Undo</Button>
			</div>
		</Alert>
	{/if}

	{#if !guest && reservations.length > 0}
		<Card class="m-2">
			<CardHeader>
				<CardTitle>Today's Reservations:</CardTitle>
				<CardSubtitle
					>Go to <strong>reserve.protohaven.org</strong>
					to reserve equipment before you visit.
				</CardSubtitle>
			</CardHeader>
			<CardBody>
				{#each groupedReservations as areas, idx}
					<div class="mb-3">
						<div class="mb-1">
							{#if idx === 0}
								<strong>Your Reservations</strong>
							{:else}
								<strong>Other Reservations</strong>
							{/if}
						</div>
						<div class="ms-3 mt-1">
							{#if Object.values(areas).length === 0}
								<em>None</em>
							{/if}
							{#each Object.entries(areas) as [area, areaReservations]}
								<div class="mb-2">
									<em>{area}</em>
									<div class="ms-3">
										{#each areaReservations as r}
											<Badge
												color={r.is_signed_in_member ? 'success' : 'warning'}
												pill
												class="me-2 mb-1"
												style="cursor:pointer"
												id={'res-' + r.id}
											>
												{r.resource} ({r.start})
											</Badge>
											<Tooltip target={'res-' + r.id}>
												<div>{r.resource}</div>
												<div>{r.start} - {r.end}</div>
												<div>{r.name}</div>
											</Tooltip>
										{/each}
									</div>
								</div>
							{/each}
						</div>
					</div>
				{/each}
			</CardBody>
		</Card>
	{/if}

	<Row class="justify-content-center my-3 text-center">
		{#if count >= 0 && count < 20}
			<em>Going back to sign-in form in {count}...</em>
		{/if}
		{#if opted_out}
			<Col xs="12" class="mb-2">
				<Button
					color="link"
					size="sm"
					class="text-muted fst-italic p-0"
					on:click={opt_in_to_recommendations}
				>
					You're opted out of recommendations. Click to opt back in.
				</Button>
			</Col>
		{/if}
		<Col sm={{ size: 'auto' }}>
			<Button
				color="primary"
				on:click={() => {
					count = 0;
				}}>Ok</Button
			>
		</Col>
	</Row>
</Card>

<style>
	.announcement-message {
		white-space: pre-line;
	}
</style>
