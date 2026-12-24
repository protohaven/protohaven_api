<script lang="ts">
	import { Alert, Button, Row, Col } from '@sveltestrap/sveltestrap';
	export let on_close;
	export let name;
	// Why the membership isn't active; see `get_inactive_reason` in
	// protohaven_api/automation/membership/sign_in.py
	export let reason = '';

	const RENEWAL_URL = 'https://protohaven.app.neoncrm.com/constituent/memberships';
	const CONTACT_URL = 'https://protohaven.org/contact/';
	const MEMBERSHIP_EMAIL = 'membership@protohaven.org';

	$: amp_unverified = reason === 'amp_unverified';
</script>

<Alert color={amp_unverified ? 'warning' : 'danger'} fade={false} isOpen={true}>
	<Row class="text-center justify-content-center">
		{#if amp_unverified}
			<h1>{name}, your membership needs confirmation.</h1>
			<h3>Your Income Based Rate (AMP) membership isn't confirmed yet.</h3>
			<p>
				Staff need to verify your income before this membership can be activated. Please contact our
				membership coordinator at
				<a href={`mailto:${MEMBERSHIP_EMAIL}`}>{MEMBERSHIP_EMAIL}</a>, or stop by during
				<a href={CONTACT_URL} target="_blank" rel="noreferrer">office hours</a>.
			</p>
		{:else}
			<h1>{name}, please see a tech on duty.</h1>
			<h3>Your membership is not listed as active.</h3>
			<p>
				If your membership has expired, you can
				<a href={RENEWAL_URL} target="_blank" rel="noreferrer">renew it online</a>. For anything
				else, see the whiteboard by the front desk for current on-duty techs.
			</p>
		{/if}
		<p>
			<em>Note: it may take up to 24 hours for changes in your membership to be processed.</em>
		</p>
	</Row>

	<Row class="justify-content-center">
		<Col sm={{ size: 'auto' }} class="my-3">
			<Button color={amp_unverified ? 'warning' : 'danger'} on:click={on_close}>Done</Button>
		</Col>
	</Row>
</Alert>
