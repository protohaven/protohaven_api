<div class="ph-approval-comments-toggle flex-container-row items-center justify-flex-end pb-xs print-hidden">
    <label class="inline checkbox text-small text-muted my-none">
        <input type="checkbox" id="ph-hide-approval-comments" checked="checked">
        Hide approval comments
    </label>
</div>
<style>
    .ph-approval-comment-hidden {
        display: none !important;
    }
</style>
<script nonce="{{ $cspNonce }}">
    (function () {
        // Approval comments are plain comments that match the approval command
        // syntax ("Approve #3", "Reject #4", "Approve #forever"). They're hidden
        // from view by default, and can be shown again with the checkbox above.
        const STORAGE_KEY = 'ph-hide-approval-comments';
        const APPROVAL_RE = /^(approve|reject)\s*#(\d+|forever)$/i;
        const toggle = document.getElementById('ph-hide-approval-comments');
        if (!toggle) return;

        try {
            const saved = window.localStorage.getItem(STORAGE_KEY);
            if (saved !== null) toggle.checked = saved === '1';
        } catch (e) {
            // localStorage may be unavailable; fall back to the default (hidden)
        }

        function isApprovalComment(box) {
            const content = box.querySelector('[refs="page-comment@content-container"]') || box.querySelector('.content');
            if (!content) return false;
            const text = (content.textContent || '').replace(/\s+/g, ' ').trim();
            return APPROVAL_RE.test(text);
        }

        function apply() {
            document.querySelectorAll('.comments-list .comment-box').forEach((box) => {
                const isApproval = isApprovalComment(box);
                box.classList.toggle('ph-approval-comment', isApproval);
                box.classList.toggle('ph-approval-comment-hidden', isApproval && toggle.checked);
            });
        }

        toggle.addEventListener('change', () => {
            try {
                window.localStorage.setItem(STORAGE_KEY, toggle.checked ? '1' : '0');
            } catch (e) {
                // Ignore storage failures
            }
            apply();
        });

        function init() {
            apply();
            const list = document.querySelector('.comments-list');
            if (list && window.MutationObserver) {
                // Comments may be added, edited or archived without a page load.
                new MutationObserver(apply).observe(list, {childList: true, subtree: true});
            }
        }

        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', init);
        } else {
            init();
        }
    })();
</script>
