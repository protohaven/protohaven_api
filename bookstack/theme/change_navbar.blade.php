@if (changeNavIsChangesRequest())
    {{-- Floating navbar for walking through the changes in a revision diff. --}}
    <nav id="ph-change-nav" class="ph-change-nav print-hidden" aria-label="Change navigation" hidden>
        <button type="button" class="ph-change-nav-btn" data-ph-change-dir="-1" title="Previous change" aria-label="Previous change">
            @icon('chevron-left')
        </button>
        <div class="ph-change-nav-count" aria-live="polite" aria-atomic="true">
            <strong id="ph-change-nav-index">&ndash;</strong>
            <span class="ph-change-nav-sep">/</span>
            <span id="ph-change-nav-total">&ndash;</span>
            <span id="ph-change-nav-label">changes</span>
        </div>
        <button type="button" class="ph-change-nav-btn" data-ph-change-dir="1" title="Next change" aria-label="Next change">
            @icon('chevron-right')
        </button>
    </nav>

    <style>
        .ph-change-nav {
            position: fixed;
            /* Bottom centre: BookStack's "back to top" flyout appears in the
               bottom-right corner on hover and would cover the controls there. */
            left: 50%;
            transform: translateX(-50%);
            bottom: 16px;
            z-index: 90;
            display: flex;
            align-items: center;
            gap: 2px;
            padding: 4px;
            border-radius: 999px;
            border: 1px solid #ddd;
            background-color: #fff;
            color: #444;
            box-shadow: 0 2px 10px rgba(0, 0, 0, 0.2);
            font-size: 14px;
            line-height: 1.2;
        }

        html.dark-mode .ph-change-nav {
            border-color: #444;
            background-color: #2d2d2d;
            color: #ddd;
        }

        .ph-change-nav[hidden] {
            display: none;
        }

        .ph-change-nav-btn {
            display: flex;
            align-items: center;
            justify-content: center;
            width: 32px;
            height: 32px;
            padding: 0;
            border: 0;
            border-radius: 50%;
            background: transparent;
            color: inherit;
            cursor: pointer;
        }

        .ph-change-nav-btn:hover:not(:disabled) {
            background-color: var(--color-primary-light);
            color: var(--color-primary);
        }

        .ph-change-nav-btn:disabled {
            opacity: 0.3;
            cursor: default;
        }

        .ph-change-nav-btn svg {
            width: 20px;
            height: 20px;
            fill: currentColor;
        }

        .ph-change-nav-count {
            padding: 0 6px;
            white-space: nowrap;
        }

        .ph-change-nav-sep {
            opacity: 0.5;
            padding: 0 1px;
        }

        /* The flashed change: BookStack already tints ins/del green/red, so the
           pulse uses an outline-style shadow to stand out against both. */
        .ph-change-nav-flash {
            border-radius: 2px;
            animation: ph-change-nav-flash 900ms ease-in-out 2;
        }

        @keyframes ph-change-nav-flash {
            0%, 100% {
                box-shadow: 0 0 0 0 rgba(32, 110, 167, 0);
            }
            35% {
                box-shadow: 0 0 0 5px rgba(32, 110, 167, 0.55);
            }
        }
    </style>

    <script nonce="{{ $cspNonce }}">
        (function () {
            const nav = document.getElementById('ph-change-nav');
            if (!nav) return;

            const root = document.querySelector('.page-content.page-revision') ||
                document.querySelector('.page-content');
            if (!root) return;

            // BookStack renders a revision diff with the html-diff library, which
            // wraps added text in <ins> and removed text in <del>. A "change" is a
            // run of those elements that sit together in the diff without any
            // unchanged content in between.
            const DIFF_SELECTOR = 'ins.diffins, ins.diffmod, ins.mod, del.diffdel, del.diffmod, del.mod';
            const BREAK_TAGS = new Set([
                'P', 'DIV', 'LI', 'UL', 'OL', 'DL', 'DT', 'DD', 'TD', 'TH', 'TR', 'TABLE',
                'THEAD', 'TBODY', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'BLOCKQUOTE', 'PRE',
                'FIGURE', 'FIGCAPTION', 'SECTION', 'ARTICLE', 'DETAILS', 'SUMMARY', 'BR',
                'HR', 'IMG', 'IFRAME', 'VIDEO', 'AUDIO', 'CANVAS', 'FORM',
            ]);

            const groups = [];
            let group = null;
            // Whether unchanged content has been seen since the last change.
            let broken = true;

            (function walk(node) {
                for (let child = node.firstChild; child; child = child.nextSibling) {
                    if (child.nodeType === Node.TEXT_NODE) {
                        if (child.nodeValue.trim() !== '') broken = true;
                        continue;
                    }
                    if (child.nodeType !== Node.ELEMENT_NODE || child === nav) continue;
                    if (child.matches(DIFF_SELECTOR)) {
                        if (broken || !group) {
                            group = [child];
                            groups.push(group);
                        } else {
                            group.push(child);
                        }
                        broken = false;
                        // The diff only wraps changed text, so there's nothing
                        // within these elements that starts or ends a change.
                        continue;
                    }
                    if (BREAK_TAGS.has(child.tagName)) broken = true;
                    walk(child);
                }
            })(root);

            if (groups.length === 0) return;

            groups.forEach((els, i) => els.forEach((el) => {
                el.dataset.phChangeIndex = String(i);
            }));

            const indexEl = document.getElementById('ph-change-nav-index');
            const totalEl = document.getElementById('ph-change-nav-total');
            const labelEl = document.getElementById('ph-change-nav-label');
            const prevBtn = nav.querySelector('[data-ph-change-dir="-1"]');
            const nextBtn = nav.querySelector('[data-ph-change-dir="1"]');
            const reducedMotion = !!(window.matchMedia &&
                window.matchMedia('(prefers-reduced-motion: reduce)').matches);

            let current = 0;
            let scrollLock = 0;
            let flashTimer = null;

            // Vertical position (relative to the viewport) that a change is
            // aligned to when navigating, and that the current change is
            // measured against while scrolling. Kept below the fixed header.
            function referenceLine() {
                const viewport = window.innerHeight || document.documentElement.clientHeight;
                return Math.max(110, viewport * 0.35);
            }

            function render() {
                indexEl.textContent = String(current + 1);
                totalEl.textContent = String(groups.length);
                labelEl.textContent = groups.length === 1 ? 'change' : 'changes';
                prevBtn.disabled = current <= 0;
                nextBtn.disabled = current >= groups.length - 1;
            }

            function flash(els) {
                // Clear any flash still running from a previous navigation.
                window.clearTimeout(flashTimer);
                groups.forEach((group) => group.forEach((el) => {
                    el.classList.remove('ph-change-nav-flash');
                }));
                els.forEach((el) => {
                    // Force a reflow so repeated navigations restart the pulse.
                    void el.offsetWidth;
                    el.classList.add('ph-change-nav-flash');
                });
                // The animation runs twice for 900ms each.
                flashTimer = window.setTimeout(() => {
                    groups.forEach((group) => group.forEach((el) => {
                        el.classList.remove('ph-change-nav-flash');
                    }));
                }, 1900);
            }

            function goTo(index, flashChange) {
                current = Math.max(0, Math.min(groups.length - 1, index));
                const els = groups[current];
                const top = Math.min(...els.map((el) => el.getBoundingClientRect().top));
                const target = window.scrollY + top - referenceLine();
                window.scrollTo({
                    top: Math.max(0, target),
                    behavior: reducedMotion ? 'auto' : 'smooth',
                });
                // Ignore the scroll events generated by our own scrolling.
                scrollLock = Date.now() + (reducedMotion ? 100 : 700);
                if (flashChange) flash(els);
                render();
            }

            function currentFromScroll() {
                const line = referenceLine();
                let best = current;
                let bestDistance = Infinity;
                groups.forEach((els, i) => {
                    const distance = Math.abs(els[0].getBoundingClientRect().top - line);
                    if (distance < bestDistance) {
                        bestDistance = distance;
                        best = i;
                    }
                });
                return best;
            }

            let frame = null;
            function onScroll() {
                if (frame || Date.now() < scrollLock) return;
                frame = window.requestAnimationFrame(() => {
                    frame = null;
                    if (Date.now() < scrollLock) return;
                    const index = currentFromScroll();
                    if (index !== current) {
                        current = index;
                        render();
                    }
                });
            }

            prevBtn.addEventListener('click', () => goTo(current - 1, true));
            nextBtn.addEventListener('click', () => goTo(current + 1, true));
            window.addEventListener('scroll', onScroll, { passive: true });
            window.addEventListener('resize', onScroll, { passive: true });

            nav.hidden = false;
            // Start on whichever change the browser restored the scroll position to.
            current = currentFromScroll();
            render();
        })();
    </script>
@endif
