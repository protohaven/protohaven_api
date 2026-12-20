@php
    $ph_approver_stats = approverStats(currentUserId());
@endphp
@if ($ph_approver_stats)
    {!! approverStatusBanner($ph_approver_stats['pending'], $ph_approver_stats['helped']) !!}
    <style>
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
    </style>
    <script nonce="{{ $cspNonce }}">
        (function () {
            // The "X" on the approver banner hides it until the stored expiry
            // passes (14 days), then it shows up again with fresh counts.
            const STORAGE_KEY = 'ph-approver-banner-hidden-until';
            const HIDE_MS = 14 * 24 * 60 * 60 * 1000;
            const banner = document.querySelector('.ph-approver-banner');
            if (!banner) return;

            try {
                const until = Number(window.localStorage.getItem(STORAGE_KEY) || 0);
                if (until > Date.now()) {
                    banner.remove();
                    return;
                }
            } catch (e) {
                // localStorage may be unavailable; just show the banner
            }

            const dismiss = banner.querySelector('.ph-approver-banner-dismiss');
            if (!dismiss) return;
            dismiss.addEventListener('click', () => {
                try {
                    window.localStorage.setItem(STORAGE_KEY, String(Date.now() + HIDE_MS));
                } catch (e) {
                    // Ignore storage failures; the banner hides for this page anyway
                }
                banner.remove();
            });
        })();
    </script>
@endif
