@php
    $ph_approver_stats = approverStats(currentUserId());
@endphp
@if ($ph_approver_stats)
    {!! approverStatusBanner($ph_approver_stats['pending'], $ph_approver_stats['helped']) !!}
@endif
