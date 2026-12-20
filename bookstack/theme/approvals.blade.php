@extends('layouts.simple')

@section('body')
    {{-- py-l keeps the card clear of the header bar and approver banner --}}
    <div class="container small ph-approvals-page py-l">
        <main class="card content-wrap">
            <div class="flex-container-row wrap justify-space-between items-center gap-m">
                <h1 class="list-heading">Page Approvals</h1>
                <div class="text-muted text-small">
                    {{ $pending_count }} {{ $pending_count == 1 ? 'page needs' : 'pages need' }} approval
                </div>
            </div>

            <p class="text-muted">
                Until a page is approved, visitors are shown its most recent approved revision with a link to the
                newest one. Approvers can use the <strong>Approval Actions</strong> menu on any enrolled page to
                approve its latest revision, approve all revisions forever, or remove their own approvals.
                Approval comments can be hidden from the comments section of any page.
            </p>

            @if ($pending_count === 0)
                <p class="text-muted italic">Nothing needs approval right now &mdash; thanks for keeping the wiki up to date!</p>
            @endif

            @if (count($filter_tags) > 0)
                <div class="flex-container-row items-center gap-m wrap mb-m">
                    <label class="inline my-none" for="approval_tags">Filter by tag</label>
                    <select id="approval_tags" class="my-none">
                        <option value="">All pages</option>
                        @foreach ($filter_tags as $tagPair)
                            <option value="{{ strtolower($tagPair) }}">{{ $tagPair }}</option>
                        @endforeach
                    </select>
                </div>
            @endif

            @foreach (['mine' => 'Pages you created, edited, or approved', 'others' => 'Other pages needing approval'] as $groupKey => $heading)
                <h2 class="list-heading mt-l">{{ $heading }}</h2>
                @if (count($groups[$groupKey]) === 0)
                    <p class="text-muted italic ph-approval-empty">No documents.</p>
                @else
                    <div class="item-list">
                        @foreach ($groups[$groupKey] as $row)
                            {{-- The page title spans the whole row; its book, revision state,
                                 tags and approval counts sit underneath it. --}}
                            <div class="item-list-row ph-approval-item px-m py-s"
                                 data-tags="{{ strtolower(implode('|', array_map(function ($tag) { return $tag['name'] . '=' . $tag['value']; }, $row['tags']))) }}">
                                <a href="{{ $row['url'] }}?latest=1" target="_blank"
                                   class="entity-list-item-name ph-approval-item-title"
                                   style="display:block; width:100%;">
                                    {{ $row['name'] }}
                                </a>
                                <div class="flex-container-row wrap items-center justify-space-between gap-m mt-xs">
                                    <div class="text-muted text-small">
                                        {{ $row['book'] }}@if ($row['chapter']) / {{ $row['chapter'] }}@endif
                                        &middot; revision #{{ $row['latest_rev'] }}
                                        @if ($row['approved_rev'])
                                            &middot; last approved <a href="{{ $row['url'] }}/revisions/{{ $row['approved_id'] }}" target="_blank">revision #{{ $row['approved_rev'] }}</a>
                                        @else
                                            &middot; <em>never approved</em>
                                        @endif
                                    </div>
                                    <div class="text-small">
                                        <strong>{{ $row['needed'] }}</strong> {{ $row['needed'] == 1 ? 'approval' : 'approvals' }} needed
                                        <span class="text-muted">&middot; {{ $row['given'] }} of {{ $row['thresh'] }} given</span>
                                    </div>
                                </div>
                                @if (count($row['tags']) > 0)
                                    <div class="entity-item-tags mt-xs flex-container-row wrap gap-xs">
                                        @foreach ($row['tags'] as $tag)
                                            <div class="tag-item primary-background-light">
                                                <div class="tag-name"><span>@icon('tag'){{ $tag['name'] }}</span></div>
                                                @if ($tag['value'] !== '')
                                                    <div class="tag-value"><span>{{ $tag['value'] }}</span></div>
                                                @endif
                                            </div>
                                        @endforeach
                                    </div>
                                @endif
                            </div>
                        @endforeach
                    </div>
                @endif
            @endforeach

            <h2 class="list-heading mt-l">Past Approvals</h2>
            @if (count($past) === 0)
                <p class="text-muted italic ph-approval-empty">
                    @if ($signed_in)
                        No documents yet &mdash; pages you approve show up here.
                    @else
                        Sign in to see the pages you've approved.
                    @endif
                </p>
            @else
                <p class="text-muted">Documents you've approved, whether or not they still need approval.</p>
                <div class="item-list">
                    @foreach ($past as $row)
                        <div class="item-list-row ph-approval-item px-m py-s"
                             data-tags="{{ strtolower(implode('|', array_map(function ($tag) { return $tag['name'] . '=' . $tag['value']; }, $row['tags']))) }}">
                            <a href="{{ $row['url'] }}?latest=1" target="_blank"
                               class="entity-list-item-name ph-approval-item-title"
                               style="display:block; width:100%;">
                                {{ $row['name'] }}
                            </a>
                            <div class="flex-container-row wrap items-center justify-space-between gap-m mt-xs">
                                <div class="text-muted text-small">
                                    {{ $row['book'] }}@if ($row['chapter']) / {{ $row['chapter'] }}@endif
                                    &middot; you approved
                                    @if ($row['my_rev'] === 'all')
                                        all revisions
                                    @else
                                        revision #{{ $row['my_rev'] }}
                                    @endif
                                    @if ($row['my_timestamp'])
                                        on {{ date('M j, Y', (int) $row['my_timestamp']) }}
                                    @endif
                                    &middot; latest revision #{{ $row['latest_rev'] }}
                                </div>
                                <div class="text-small text-muted">
                                    {{ $row['needs_approval'] ? 'still pending approval' : 'fully approved' }}
                                </div>
                            </div>
                            @if (count($row['tags']) > 0)
                                <div class="entity-item-tags mt-xs flex-container-row wrap gap-xs">
                                    @foreach ($row['tags'] as $tag)
                                        <div class="tag-item primary-background-light">
                                            <div class="tag-name"><span>@icon('tag'){{ $tag['name'] }}</span></div>
                                            @if ($tag['value'] !== '')
                                                <div class="tag-value"><span>{{ $tag['value'] }}</span></div>
                                            @endif
                                        </div>
                                    @endforeach
                                </div>
                            @endif
                        </div>
                    @endforeach
                </div>
            @endif
        </main>
    </div>

    <script nonce="{{ $cspNonce }}">
        (function () {
            const select = document.getElementById('approval_tags');
            if (!select) return;
            select.addEventListener('change', () => {
                const wanted = select.value;
                document.querySelectorAll('.ph-approval-item').forEach((el) => {
                    const tags = (el.dataset.tags || '').split('|').filter(Boolean);
                    el.style.display = (!wanted || tags.includes(wanted)) ? '' : 'none';
                });
            });
        })();
    </script>
@stop
