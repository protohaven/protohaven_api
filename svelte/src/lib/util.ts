/**
 * Runs `fn` once `wait` milliseconds have passed since the last call, so that
 * typing doesn't fire a request per keystroke. `cancel()` drops a pending run,
 * for when the caller reacts to the input some other way (blur, submit, reset).
 */
export function debounce<A extends unknown[]>(fn: (...args: A) => void, wait: number) {
	let timeout: ReturnType<typeof setTimeout> | null = null;

	const run = (...args: A) => {
		if (timeout) {
			clearTimeout(timeout);
		}
		timeout = setTimeout(() => {
			timeout = null;
			fn(...args);
		}, wait);
	};
	run.cancel = () => {
		if (timeout) {
			clearTimeout(timeout);
			timeout = null;
		}
	};
	return run;
}
