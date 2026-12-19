<?php

use BookStack\Facades\Theme;
use BookStack\Theming\ThemeEvents;
use BookStack\Theming\ThemeViews;

/**
 * True when the given path is BookStack's page revision "changes" view, e.g.
 *
 *   /books/policies/page/3d-printer-usage-policy/revision/2/changes
 *
 * Both the revision-number route (/revision/<num>/changes) and the legacy
 * revision-ID route (/revisions/<id>/changes) are matched, as are the same
 * routes with a trailing slash.
 */
function changeNavIsChangesView($path) {
  if (!is_string($path) || trim($path, '/') === '') {
    return false;
  }
  return (bool) preg_match('#^/?books/[^/]+/page/[^/]+/revisions?/[^/]+/changes/?$#', $path);
}

/**
 * Whether the request currently being served is the revision changes view.
 */
function changeNavIsChangesRequest() {
  $req = request();
  if (!$req || !$req->isMethod('GET')) {
    return false;
  }
  return changeNavIsChangesView($req->getPathInfo());
}

// Add the floating next/previous change navbar to BookStack's revision diff
// view. The view itself renders nothing when it isn't on that page (see
// changeNavIsChangesRequest), so it's safe to attach to every page display.
Theme::listen(ThemeEvents::THEME_REGISTER_VIEWS, function (ThemeViews $themeViews) {
  $themeViews->renderAfter('pages.parts.page-display', 'change_navbar');
});

?>
