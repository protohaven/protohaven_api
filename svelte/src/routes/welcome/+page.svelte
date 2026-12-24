<script type="typescript" lang="ts">
	import '../../app.scss';
	import { onMount } from 'svelte';
	import { base_ws, post, open_ws } from '$lib/api.ts';
	import { Row, Toast, ToastHeader, ToastBody } from '@sveltestrap/sveltestrap';
	import Splash from '$lib/splash.svelte';
	import SigninOk from '$lib/signin_ok.svelte';
	import MembershipExpired from '$lib/membership_expired.svelte';
	import WrongTime from '$lib/wrong_time.svelte';
	import Waiver from '$lib/waiver.svelte';
	import MemberAgreement from '$lib/member_agreement.svelte';
	import NfcStatus from '$lib/nfc_status.svelte';
	import NfcEnroll from '$lib/nfc_enroll.svelte';

	type ToastMsg = {
		color: string;
		title: string;
		msg: string;
	} | null;

	type ProgressState = {
		pct: number;
		msg: string;
	} | null;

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

	type WelcomeResponse = {
		notfound: boolean;
		firstname: string;
		neon_id: string;
		nfc_token_ids: string[];
		announcements: Announcement[];
		violations: Violation[];
		reservations: Reservation[];
		recommendations: Recommendation[];
		waiver_signed: boolean;
		member_agreement_accepted: boolean;
		wrong_time: boolean;
		wrong_time_window: string;
		status: string;
		inactive_reason: string;
	};

	const state_titles = {
		splash: 'Sign In',
		waiver: 'Liability Waiver',
		member_agreement: 'Member Agreement',
		membership_expired: 'Membership Expired',
		signin_ok: 'Sign In Complete',
		enrolling_nfc: 'NFC Enrollment'
	};

	let state: string = 'splash';
	$: page_title =
		state === 'membership_expired' && inactive_reason === 'amp_unverified'
			? 'Sign-in Kiosk: Membership Pending Confirmation'
			: `Sign-in Kiosk: ${(state_titles as Record<string, string>)[state] || 'Sign In'}`;
	let name = 'member';
	let email: string | null = null;
	let person = 'member';
	let checking = false;
	let progress: ProgressState = null;
	let waiver_ack = false;
	let member_agreement_accepted = false;
	let dependent_info = '';
	let feedback: string | null = null;
	let referrer = '';
	let testing = false;
	let neon_id = '';
	let nfc_token_ids: string[] = [];

	let announcements: Announcement[] = [];
	let violations: Violation[] = [];
	let reservations: Reservation[] = [];
	let recommendations: Recommendation[] = [];
	let waiver_signed = false;
	let member_agreement_signed = false;
	let wrong_time = false;
	let wrong_time_acknowledged = false;
	let wrong_time_window = '';
	// Why an inactive membership isn't active; drives the message shown to the member
	let inactive_reason = '';

	let neon_ws: WebSocket | null = null;
	let neon_ws_connected = false;
	let server_mqtt_connected = false;
	let nfc_heartbeat_age_sec: number | null = null;
	let toast_msg: ToastMsg = null;
	let toast_timer: ReturnType<typeof setTimeout> | undefined;
	let enable_nfc = false;
	let enable_nfc_enroll = false;
	let nfc_enroll_ref: InstanceType<typeof NfcEnroll> | null = null;

	onMount(() => {
		console.log('Base WS:', base_ws());
		const params = new URLSearchParams(window.location.search);
		if (params.get('testing')) {
			testing = true;
			console.log('testing mode enabled; test announcements will be fetched');
		}
		enable_nfc = params.get('nfc') === '1';
		enable_nfc_enroll = params.get('enroll') === '1';
		if (enable_nfc) {
			// Establish persistent WebSocket for MQTT-based Neon ID badge scans
			console.log("'nfc' GET param seen; establishing persistent websocket for NFC tap");
			connect_neon_ws();
		}
		if (enable_nfc_enroll) {
			console.log('NFC enrollment prompt enabled');
		}
	});

	function connect_neon_ws() {
		if (neon_ws) {
			neon_ws.close();
		}
		neon_ws = open_ws('/welcome/neon_ws');
		neon_ws.onopen = () => {
			neon_ws_connected = true;
			console.log('Neon sign-in WS connected');
		};
		neon_ws.onclose = () => {
			neon_ws_connected = false;
			console.log('Neon sign-in WS disconnected; reconnecting in 5s...');
			// Reconnect after a delay
			setTimeout(connect_neon_ws, 5000);
		};
		neon_ws.onerror = (err) => {
			console.error('Neon sign-in WS error:', err);
		};
		neon_ws.onmessage = (event) => {
			let data = JSON.parse(event.data);

			if (data.type === 'status') {
				server_mqtt_connected = data.server_mqtt_connected;
				nfc_heartbeat_age_sec = data.nfc_heartbeat_age_sec;
			} else if (nfc_enroll_ref) {
				// Enrollment flow consumes all non-status messages until complete
				nfc_enroll_ref.on_mqtt_message(data);
			} else if (data.origin.endsWith('signin')) {
				console.log('Received sign in attempt via MQTT:', data.data);
				// If we're already showing sign-in result, restart the flow first
				if (state === 'signin_ok') {
					restart_flow();
				}
				// Prefer Neon ID when the reader provides it; the server falls
				// back to email if that ID cannot be resolved.
				neon_id =
					data.data?.neon_id !== undefined && data.data?.neon_id !== null
						? String(data.data.neon_id)
						: '';
				email = data.data?.email ?? null;
				console.log('Setting neon_id/email to', neon_id, email);
				person = 'member';
				feedback = null;
				setTimeout(submit, 0); // Delay submission to allow for repaint
				show_toast('primary', 'Badge detected', 'Signing in as member...');
			} else if (data.origin.endsWith('toast')) {
				console.log('Toast via MQTT:', data.data);
				show_toast(data.data.color, data.data.title, data.data.body);
			} else if (data.type === 'pong') {
				// Heartbeat response, connection is alive
			}
		};
	}

	function show_toast(color: string, title: string, body: string) {
		// Clear any existing toast timer
		if (toast_timer !== undefined) {
			clearTimeout(toast_timer);
		}
		toast_msg = { color, title, msg: body };
		// Auto-dismiss after 5 seconds
		toast_timer = setTimeout(() => {
			toast_msg = null;
			toast_timer = undefined;
		}, 5000);
	}

	async function on_splash_submit(p: string) {
		person = p;
		return await submit();
	}

	async function waiver_agreed() {
		waiver_ack = true;
		return await submit();
	}

	async function member_agreement_agreed() {
		member_agreement_accepted = true;
		return await submit();
	}

	function do_post(): Promise<WelcomeResponse> {
		// We capture the data at the time of invocation to prevent data from getting cleared asynchronously
		let capture = JSON.stringify({
			email,
			neon_id,
			person,
			waiver_ack,
			member_agreement_accepted,
			dependent_info,
			referrer,
			testing
		});
		return new Promise<WelcomeResponse>((resolve, reject) => {
			const socket = open_ws('/welcome/ws');
			let settled = false;
			let timer: ReturnType<typeof setTimeout>;
			const fail = () => {
				if (settled) return;
				settled = true;
				clearTimeout(timer);
				socket.close();
				reject(new Error('Sign-in connection lost'));
			};
			timer = setTimeout(fail, 15000);
			socket.addEventListener('open', () => {
				socket.send(capture);
			});
			socket.addEventListener('message', (event) => {
				let data = JSON.parse(event.data);
				if (data.pct !== undefined) {
					progress = data;
				} else {
					settled = true;
					clearTimeout(timer);
					progress = null;
					resolve(data as WelcomeResponse);
				}
			});
			socket.addEventListener('error', fail);
			socket.addEventListener('close', fail);
		});
	}

	function disable_nfc() {
		const url = new URL(window.location.href);
		url.searchParams.delete('nfc');
		url.searchParams.delete('enroll');
		window.location.assign(url.toString());
	}

	function restart_flow() {
		email = null;
		person = 'member';
		waiver_ack = false;
		member_agreement_accepted = false;
		waiver_signed = false;
		member_agreement_signed = false;
		wrong_time = false;
		wrong_time_acknowledged = false;
		wrong_time_window = '';
		inactive_reason = '';
		referrer = '';
		feedback = null;
		state = 'splash';
		announcements = [];
		violations = [];
		reservations = [];
		recommendations = [];
		neon_id = '';
		nfc_token_ids = [];
		nfc_enroll_ref = null;
	}

	function on_signin_return(survey_response?: string | null) {
		if (survey_response) {
			referrer = survey_response;
		} else {
			referrer = 'Not provided';
		}
		// We fire the guest registration off into the void and move on
		if (person == 'guest') {
			do_post();
		}
		if (person !== 'guest' && announcements) {
			// Acknowledge announcements
			post('/welcome/announcement_ack', { email });
		}

		restart_flow();
	}

	async function submit() {
		checking = true;
		let result: WelcomeResponse;
		try {
			result = await do_post();
		} catch (err) {
			console.error('Sign-in request failed', err);
			checking = false;
			feedback = 'Connection lost. Please try again or see staff for help.';
			return;
		}
		checking = false;
		if (result.notfound) {
			feedback =
				'Member not found; please try again. New memberships take up to 24 hours to process.';
			return;
		}
		name = result.firstname;
		neon_id = result.neon_id;
		nfc_token_ids = result.nfc_token_ids || [];
		announcements = result.announcements;
		violations = result.violations;
		reservations = result.reservations;
		recommendations = result.recommendations || [];
		waiver_signed = result.waiver_signed;
		member_agreement_signed = result.member_agreement_accepted;
		wrong_time = person !== 'guest' && result.wrong_time && !wrong_time_acknowledged;
		wrong_time_window = result.wrong_time_window || '';
		inactive_reason = result.inactive_reason || '';
		if (person !== 'guest' && result.status !== 'Active') {
			// Expired membership takes priority in notification
			state = 'membership_expired';
			return;
		}

		if (wrong_time) {
			state = 'wrong_time';
			return;
		}

		finish_signin_checks();
	}

	function continue_from_wrong_time() {
		wrong_time_acknowledged = true;
		finish_signin_checks();
	}

	function finish_signin_checks() {
		if (!waiver_signed) {
			state = 'waiver';
			return;
		}

		// Check member agreement for members only
		if (person === 'member' && !member_agreement_signed) {
			state = 'member_agreement';
			return;
		}

		// If everything else is good, we're good.
		// Put this in a setTimeout so that we escape the event
		// and don't accidentally trigger an enter-based return event
		setTimeout(() => (state = 'signin_ok'), 50);
	}

	function on_start_nfc_enroll() {
		// Transition from signin_ok to enrollment flow
		state = 'enrolling_nfc';
	}

	function on_nfc_enrollment_cancel() {
		// Return to splash screen after enrollment cancel/timeout
		on_signin_return();
	}
</script>

<svelte:head>
	<title>{page_title}</title>
</svelte:head>

<main>
	{#if toast_msg}
		<div style="position: fixed; top: 20px; right: 20px; z-index: 9999; min-width: 300px;">
			<Toast
				isOpen={toast_msg !== null}
				on:close={() => {
					toast_msg = null;
					if (toast_timer !== undefined) {
						clearTimeout(toast_timer);
						toast_timer = undefined;
					}
				}}
			>
				<ToastHeader icon={toast_msg.color}>{toast_msg.title}</ToastHeader>
				<ToastBody>{toast_msg.msg}</ToastBody>
			</Toast>
		</div>
	{/if}
	<Row class="mb-5">
		<img src="logo_color.svg" alt="logo" />
	</Row>
	<Row class="d-flex justify-content-center" style="max-width: 920px">
		{#if state == 'splash'}
			<Splash
				bind:email
				bind:dependent_info
				{feedback}
				{progress}
				on_member={() => on_splash_submit('member')}
				on_guest={() => on_splash_submit('guest')}
			/>
		{:else if state == 'waiver'}
			<Waiver on_submit={waiver_agreed} {checking} />
		{:else if state == 'member_agreement'}
			<MemberAgreement on_submit={member_agreement_agreed} {checking} />
		{:else if state == 'wrong_time'}
			<WrongTime
				{name}
				membership_window={wrong_time_window}
				on_continue={continue_from_wrong_time}
				on_close={restart_flow}
			/>
		{:else if state == 'membership_expired'}
			<MembershipExpired {name} reason={inactive_reason} on_close={restart_flow} />
		{:else if state == 'signin_ok'}
			<SigninOk
				{name}
				{nfc_token_ids}
				guest={person == 'guest'}
				{announcements}
				{violations}
				{reservations}
				{recommendations}
				{enable_nfc_enroll}
				{neon_id}
				{email}
				on_close={on_signin_return}
				on_enroll={on_start_nfc_enroll}
			/>
		{:else if state == 'enrolling_nfc'}
			<NfcEnroll
				{neon_id}
				email={email ?? ''}
				on_close={on_nfc_enrollment_cancel}
				bind:this={nfc_enroll_ref}
			/>
		{/if}
	</Row>
</main>

{#if enable_nfc}
	<NfcStatus
		client_ws_connected={neon_ws_connected}
		{server_mqtt_connected}
		{nfc_heartbeat_age_sec}
		on_disable_nfc={disable_nfc}
	/>
{/if}

<svelte:window
	on:keyup={(e) => {
		if (e.key == 'Enter' && state === 'signin_ok') {
			console.log('triggering on_signin_return from keypress');
			on_signin_return();
		}
	}}
/>

<style>
	img {
		max-width: 600px;
		margin-left: auto;
		margin-right: auto;
	}
	main {
		width: 100%;
		padding: 15px;
		margin: 0 auto;

		display: -ms-flexbox;
		display: -webkit-box;
		display: flex;
		flex-direction: column;
		-ms-flex-align: center;
		-ms-flex-pack: center;
		-webkit-box-align: center;
		align-items: center;
		-webkit-box-pack: center;
		justify-content: center;
		padding-top: 40px;
		padding-bottom: 40px;
		background-color: #f8f8f8;
	}
</style>
