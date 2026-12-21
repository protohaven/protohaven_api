<?php

function testChangeNavIsChangesView() {
  // The revision-number route, as linked from the wiki.
  assert_equal(changeNavIsChangesView("/books/policies/page/3d-printer-usage-policy/revision/2/changes"), true, "revision number changes view");
  // The legacy revision-ID route, and a trailing slash.
  assert_equal(changeNavIsChangesView("/books/policies/page/3d-printer-usage-policy/revisions/42/changes"), true, "revision id changes view");
  assert_equal(changeNavIsChangesView("/books/policies/page/3d-printer-usage-policy/revision/2/changes/"), true, "trailing slash");
  assert_equal(changeNavIsChangesView("/books/policies/page/3d-printer-usage-policy/revision/2/changes"), true, "leading slash optional");
  assert_equal(changeNavIsChangesView("books/policies/page/3d-printer-usage-policy/revision/2/changes"), true, "no leading slash");

  // Everything else is left alone.
  assert_equal(changeNavIsChangesView("/books/policies/page/3d-printer-usage-policy"), false, "regular page view");
  assert_equal(changeNavIsChangesView("/books/policies/page/3d-printer-usage-policy/revision/2"), false, "single revision view");
  assert_equal(changeNavIsChangesView("/books/policies/page/3d-printer-usage-policy/revisions"), false, "revision list view");
  assert_equal(changeNavIsChangesView("/books/policies/page/3d-printer-usage-policy/edit"), false, "edit view");
  assert_equal(changeNavIsChangesView("/books/policies/page/3d-printer-usage-policy/revision/changes"), false, "missing revision number");
  assert_equal(changeNavIsChangesView("/page/3d-printer-usage-policy/revision/2/changes"), false, "missing book");
  assert_equal(changeNavIsChangesView("/books/policies/chapter/ch/revision/2/changes"), false, "chapter revision view");
  assert_equal(changeNavIsChangesView("/approvals"), false, "custom route");
  assert_equal(changeNavIsChangesView(""), false, "empty path");
  assert_equal(changeNavIsChangesView(null), false, "no path");
}

function testChangeNavIsChangesRequest() {
  if (!class_exists("ProtohavenRequest")) {
    return; // Only available via run_tests.php
  }

  $GLOBALS["protohaven_request"] = new ProtohavenRequest("/books/policies/page/3d-printer-usage-policy/revision/2/changes");
  assert_equal(changeNavIsChangesRequest(), true, "GET on the changes view");

  $GLOBALS["protohaven_request"] = new ProtohavenRequest("/books/policies/page/3d-printer-usage-policy/revisions/42/changes");
  assert_equal(changeNavIsChangesRequest(), true, "GET on the legacy changes view");

  $GLOBALS["protohaven_request"] = new ProtohavenRequest("/books/policies/page/3d-printer-usage-policy");
  assert_equal(changeNavIsChangesRequest(), false, "GET on a normal page view");

  // Non-GET requests never render the navbar.
  $GLOBALS["protohaven_request"] = new ProtohavenRequest("/books/policies/page/3d-printer-usage-policy/revision/2/changes", [], "POST");
  assert_equal(changeNavIsChangesRequest(), false, "POST ignored");

  $GLOBALS["protohaven_request"] = null;
  assert_equal(changeNavIsChangesRequest(), false, "No request");
}

function testChangeNavbarViewRegistered() {
  // The navbar is attached to the page display partial, where the revision
  // diff is rendered (see change_navbar.blade.php).
  $source = file_get_contents(__DIR__ . "/change_navbar.php");
  assert_contains($source, "renderAfter('pages.parts.page-display', 'change_navbar')", "navbar renders after the page display partial");
  assert_equal(file_exists(__DIR__ . "/change_navbar.blade.php"), true, "navbar view exists");

  // It floats bottom centre, where BookStack's "back to top" flyout (bottom
  // right, shown on corner hover) can't cover it.
  $blade = file_get_contents(__DIR__ . "/change_navbar.blade.php");
  assert_contains($blade, "left: 50%;", "navbar is horizontally centred");
  assert_contains($blade, "transform: translateX(-50%);", "centred via translate");
  assert_contains($blade, "bottom: 16px;", "navbar sits near the bottom");
  assert_not_contains($blade, "inset-inline-end: 16px;", "navbar isn't pinned to the bottom right");
}

?>
