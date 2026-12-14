<script type="typescript" lang="ts">
	import { Tooltip, Icon } from '@sveltestrap/sveltestrap';
	// nfc_status.svelte — indicator showing NFC tap system health
	// Tracks three independent failure modes:
	//   1. Client WebSocket to Flask server
	//   2. Server MQTT connection to broker
	//   3. NFC device heartbeat (30s threshold)

	export let client_ws_connected: boolean = false;
	export let server_mqtt_connected: boolean = false;
	export let nfc_heartbeat_age_sec: number | null = null;
	export let on_disable_nfc: (() => void) | null = null;

	const NFC_HEARTBEAT_TIMEOUT_SEC = 60;

	$: nfc_alive =
		nfc_heartbeat_age_sec !== null && nfc_heartbeat_age_sec <= NFC_HEARTBEAT_TIMEOUT_SEC;

	$: all_ok = client_ws_connected && server_mqtt_connected && nfc_alive;

	// Inlined tooltip derivation — avoid function call so Svelte 4
	// properly tracks all reactive dependencies in $$.update.
	$: heartbeat_age_sec = nfc_heartbeat_age_sec ?? 0;

	$: tooltip_lines = all_ok
		? [`NFC tap system online; last contact ${Math.round(heartbeat_age_sec)}s`]
		: [
				...(!client_ws_connected ? ['Browser WebSocket disconnected from server'] : []),
				...(!server_mqtt_connected ? ['Server cannot connect to MQTT broker'] : []),
				...(!nfc_alive
					? nfc_heartbeat_age_sec === null
						? ['NFC device heartbeat never received']
						: [
								`NFC device heartbeat stale (${Math.round(
									heartbeat_age_sec
								)}s ago, limit ${NFC_HEARTBEAT_TIMEOUT_SEC}s)`
							]
					: [])
			];
</script>

<Tooltip target="nfc-indicator">
	{#each tooltip_lines as tl}
		<p>{tl}</p>
	{/each}
</Tooltip>
<div class="nfc-indicator" id="nfc-indicator" class:online={all_ok} class:offline={!all_ok}>
	<Icon name="wifi" />Tap Sign In {all_ok ? 'Online' : 'Offline'}
</div>

{#if !all_ok && on_disable_nfc}
	<button class="nfc-disable" on:click={on_disable_nfc}>Use manual sign-in</button>
{/if}

<style>
	.nfc-indicator {
		position: fixed;
		bottom: 16px;
		right: 16px;
		display: flex;
		align-items: center;
		gap: 6px;
		padding: 6px 10px;
		border-radius: 8px;
		background: rgba(255, 255, 255, 0.92);
		box-shadow: 0 1px 6px rgba(0, 0, 0, 0.15);
		z-index: 9998;
		cursor: default;
		transition: background 0.3s;
	}

	.nfc-indicator.offline {
		background: rgba(255, 240, 240, 0.95);
	}

	.nfc-disable {
		position: fixed;
		bottom: 56px;
		right: 16px;
		z-index: 9998;
		padding: 4px 10px;
		border: 1px solid #ccc;
		border-radius: 8px;
		background: #fff;
		cursor: pointer;
		font-size: 0.9rem;
	}
</style>
