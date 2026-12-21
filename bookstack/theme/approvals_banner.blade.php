@php
    $ph_approver_stats = approverStats(currentUserId());
@endphp
@if ($ph_approver_stats)
    {!! approverStatusBanner($ph_approver_stats['pending'], $ph_approver_stats['helped']) !!}
    <style>
        .ph-approver-banner[hidden] {
            display: none !important;
        }

        .ph-approver-banner-dismiss {
            display: flex;
            align-items: center;
            justify-content: center;
            width: 28px;
            height: 28px;
            padding: 0;
            border: 0;
            border-radius: 50%;
            background: transparent;
            color: inherit;
            cursor: pointer;
        }

        .ph-approver-banner-dismiss:hover {
            background-color: rgba(0, 0, 0, 0.1);
        }

        .ph-approver-banner-dismiss svg {
            width: 16px;
            height: 16px;
            fill: currentColor;
        }

        .ph-approver-toast {
            position: fixed;
            left: 50%;
            bottom: 16px;
            transform: translateX(-50%);
            z-index: 1000;
            display: flex;
            align-items: center;
            gap: 12px;
            max-width: min(92vw, 560px);
            padding: 10px 16px;
            border: 1px solid var(--color-primary);
            border-radius: 4px;
            background-color: var(--color-primary-light);
            color: var(--color-text-dark);
            box-shadow: 0 2px 12px rgba(0, 0, 0, 0.25);
            font-size: 0.9em;
        }

        .ph-approver-toast[hidden] {
            display: none;
        }

        .ph-approver-toast-action {
            flex: 0 0 auto;
            font-weight: bold;
            text-decoration: underline;
            white-space: nowrap;
        }
    </style>
    <div class="ph-approver-toast print-hidden" role="status" aria-live="polite" hidden>
        <span class="ph-approver-toast-message"></span>
        <a class="ph-approver-toast-action" href="#" hidden></a>
    </div>
    <script nonce="{{ $cspNonce }}">
        (function () {
            // The "X" on the approver banner hides it for 14 days; a toast says
            // so and offers to hide it forever on this device (with an undo).
            const HIDE_UNTIL_KEY = 'ph-approver-banner-hidden-until';
            const HIDE_FOREVER_KEY = 'ph-approver-banner-hidden-forever';
            const HIDE_MS = 14 * 24 * 60 * 60 * 1000;
            const TOAST_MS = 10000;
            const banner = document.querySelector('.ph-approver-banner');
            const toast = document.querySelector('.ph-approver-toast');
            if (!banner) return;

            // localStorage can be unavailable (private browsing, blocked storage).
            const store = {
                get(key) {
                    try {
                        return window.localStorage.getItem(key);
                    } catch (e) {
                        return null;
                    }
                },
                set(key, value) {
                    try {
                        window.localStorage.setItem(key, value);
                    } catch (e) {
                        // Ignore; the change still applies to this page view
                    }
                },
                remove(key) {
                    try {
                        window.localStorage.removeItem(key);
                    } catch (e) {
                        // Ignore
                    }
                },
            };

            function isHidden() {
                if (store.get(HIDE_FOREVER_KEY) === '1') return true;
                return Number(store.get(HIDE_UNTIL_KEY) || 0) > Date.now();
            }

            if (isHidden()) {
                banner.hidden = true;
                return;
            }

            let toastTimer = null;
            function showToast(message, actionLabel, action) {
                if (!toast) return;
                const messageEl = toast.querySelector('.ph-approver-toast-message');
                const actionEl = toast.querySelector('.ph-approver-toast-action');
                if (!messageEl || !actionEl) return;
                messageEl.textContent = message;
                actionEl.hidden = !actionLabel;
                actionEl.textContent = actionLabel || '';
                actionEl.onclick = action
                    ? (e) => {
                          e.preventDefault();
                          action();
                      }
                    : null;
                toast.hidden = false;
                if (toastTimer) window.clearTimeout(toastTimer);
                toastTimer = window.setTimeout(() => {
                    toast.hidden = true;
                }, TOAST_MS);
            }

            function hideForever() {
                store.set(HIDE_FOREVER_KEY, '1');
                store.remove(HIDE_UNTIL_KEY);
                banner.hidden = true;
                showToast('Approver banner hidden forever on this device.', 'Undo', undoHideForever);
            }

            function undoHideForever() {
                store.remove(HIDE_FOREVER_KEY);
                store.remove(HIDE_UNTIL_KEY);
                banner.hidden = false;
                showToast('Approver banner restored.', '', null);
            }

            const dismiss = banner.querySelector('.ph-approver-banner-dismiss');
            if (!dismiss) return;
            dismiss.addEventListener('click', () => {
                store.set(HIDE_UNTIL_KEY, String(Date.now() + HIDE_MS));
                banner.hidden = true;
                showToast('Approver banner hidden for 14 days.', 'Hide forever on this device', hideForever);
            });
        })();
    </script>
@endif
