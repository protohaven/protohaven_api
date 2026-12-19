<?php

/* Custom Protohaven theme for Bookstack.
 *
 * Authentication is handled by BookStack's built-in OIDC provider support.
 * The oidc_roles.php hook preserves the legacy Protohaven role behavior by
 * syncing BookStack roles from the Neon "API server role" values provided in
 * the OIDC ID token, plus active-membership and Wiki Approver special cases.
 *
 * Read more about logical themes at
 * https://github.com/BookStackApp/BookStack/blob/development/dev/docs/logical-theme-system.md
 */

function assert_equal($a, $b, $desc) {
  if ($a != $b) {
    throw new AssertionError("$desc: $a != $b");
  }
}

function assert_contains($haystack, $needle, $desc) {
  if (strpos($haystack, $needle) === false) {
    throw new AssertionError("$desc: '$needle' not found in '$haystack'");
  }
}

function assert_not_contains($haystack, $needle, $desc) {
  if (strpos($haystack, $needle) !== false) {
    throw new AssertionError("$desc: '$needle' unexpectedly found in '$haystack'");
  }
}

function isAPIKeyValid($request) {
  $env_key = getenv('PH_BOOKSTACK_API_KEY');
  $hdr_key = $request->header('Authorization');
  if (!$env_key || $hdr_key !== 'Token ' . $env_key) {
    return false;
  }
  return true;
}

require_once("oidc_roles.php");
require_once("oidc_roles_test.php");
require_once("api_auth_test.php");
require_once("approvals.php");
require_once("approvals_test.php");
require_once("backups.php");
require_once("backups_test.php");
require_once("change_navbar.php");
require_once("change_navbar_test.php");
require_once("tool_maintenance_data.php");
require_once("tool_tags.php");
require_once("tool_tags_test.php");
require_once("tool_links.php");
?>
