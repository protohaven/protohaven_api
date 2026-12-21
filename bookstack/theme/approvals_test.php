<?php
use BookStack\Entities\Models\Page;
use BookStack\Users\Models\Role;
use BookStack\Theming\ThemeEvents;
use BookStack\Facades\Theme;
use Illuminate\Routing\Router;
use Illuminate\Support\Facades\Log;
use PHPUnit\Framework\TestCase;

require_once("approvals.php");


function testExtractCommand() {
  assert_equal(Approval::extractCommand("Random comment"), null, "Random comment ignored");
  assert_equal(Approval::extractCommand("Random comment with Approve in the text"), null, "Approve without rev ignored");
  assert_equal(Approval::extractCommand("foo Approve #123 bar"), ["action" => "approve", "rev" => 123], "inline approve");
  assert_equal(Approval::extractCommand("foo\n\nbar ApPrOve #123\n baz"), ["action" => "approve", "rev" => 123], "case insensitive approve");
  assert_equal(Approval::extractCommand("reject #456"), ["action" => "reject", "rev" => 456], "reject");
  assert_equal(Approval::extractCommand("approve #forever"), ["action" => "approve", "rev" => "all"], "approve forever");
}

function testResolveState() {
  $got = Approval::resolveState([["author" => 1, "html" => "approve #1"]], [1 => true], 2);
  assert_equal($got, ["approved_revision" => null, "approval_timestamp" => null, "approvals" => [1 => [1]]], "Single approval (insufficient)");

  $got = Approval::resolveState([["author" => 1, "html" => "approve #1"]], [1 => true], 1);
  assert_equal($got, ["approved_revision" => 1, "approval_timestamp" => null, "approvals" => [1 => [1]]], "Single approval (sufficient)");

  $got = Approval::resolveState([
    ["author" => 1, "html" => "approve #1"],
    ["author" => 2, "html" => "approve #1"],
  ], [1 => true, 2 => true], 2);
  assert_equal($got, ["approved_revision" => 1, "approval_timestamp" => null, "approvals" => [1 => [1, 2]]], "Two separate approvers");

  $got = Approval::resolveState([
    ["author" => 1, "html" => "approve #1"],
  ], [], 2);
  assert_equal($got, ["approved_revision" => null, "approval_timestamp" => null, "approvals" => []], "Non-approver not counted");

  $got = Approval::resolveState([
    ["author" => 1, "html" => "approve #1"],
    ["author" => 2, "html" => "approve #2"],
  ], [1 => true, 2 => true], 2);
  assert_equal($got, ["approved_revision" => null, "approval_timestamp" => null, "approvals" => [1 => [1], 2 => [2]]], "Different revs don't accumulate approvals");

  $got = Approval::resolveState([
    ["author" => 1, "html" => "approve #1"],
    ["author" => 2, "html" => "reject #1"],
    ["author" => 2, "html" => "approve #1"],
  ], [1 => true, 2 => true], 2);
  assert_equal($got, ["approved_revision" => null, "approval_timestamp" => null, "approvals" => [1 => [2]]], "Rejection by different approver resets count");

  $got = Approval::resolveState([
    ["author" => 1, "html" => "approve #1"],
    ["author" => 2, "html" => "approve #1"],
    ["author" => 3, "html" => "reject #1"],
  ], [1 => true, 2 => true], 2);
  assert_equal($got, ["approved_revision" => 1, "approval_timestamp" => null, "approvals" => [1 => [1,2]]], "Rejection ignored if not an approver");

  $got = Approval::resolveState([
    ["author" => 1, "html" => "approve #1"],
    ["author" => 2, "html" => "approve #1"],
    ["author" => 1, "html" => "approve #2"],
    ["author" => 2, "html" => "approve #2"],
  ], [1 => true, 2 => true], 2);
  assert_equal($got, ["approved_revision" => 2, "approval_timestamp" => null, "approvals" => [1 => [1, 2], 2 => [1, 2]]], "Second rev approval overwrites first");

  $got = Approval::resolveState([
    ["author" => 1, "html" => "approve #forever"],
    ["author" => 2, "html" => "disapprove #1"],
  ], [1 => true, 2 => true], 2);
  assert_equal($got, ["approved_revision" => "all", "approval_timestamp" => null, "approvals" => []], "Permanent approval");
}

function testDisplayMode() {
  $unapproved_latest = [
    "approved_revision" => 2,
    "approved_id" => 12,
    "latest_revision" => 5,
    "latest_id" => 15,
  ];
  assert_equal(Approval::displayMode($unapproved_latest, false), "approved", "Approved revision shown by default");
  assert_equal(Approval::displayMode($unapproved_latest, true), "latest", "Latest shown when explicitly requested");

  $approved_latest = [
    "approved_revision" => 5,
    "approved_id" => 15,
    "latest_revision" => 5,
    "latest_id" => 15,
  ];
  assert_equal(Approval::displayMode($approved_latest, false), "latest", "Latest shown when it's the approved revision");

  $no_approvals = ["approved_revision" => null, "latest_revision" => 5, "latest_id" => 15];
  assert_equal(Approval::displayMode($no_approvals, false), "latest", "Latest shown when nothing is approved");

  $forever = ["approved_revision" => "all", "latest_revision" => 5, "latest_id" => 15];
  assert_equal(Approval::displayMode($forever, false), "latest", "Latest shown with permanent approval");

  $missing_id = ["approved_revision" => 2, "latest_revision" => 5, "latest_id" => 15];
  assert_equal(Approval::displayMode($missing_id, false), "latest", "Latest shown if approved revision can't be resolved");
}

function testApprovalBannerApprovedShown() {
  $state = [
    "approved_revision" => 2,
    "approved_id" => 12,
    "latest_revision" => 5,
    "latest_id" => 15,
    "approvals" => [5 => [1, 2]],
    "thresh" => 3,
    "approval_timestamp" => null,
  ];
  $url = "https://wiki.protohaven.org/books/tools/page/bandsaw";
  $got = approvalBanner($state, $url, "approved");
  assert_contains($got, "revision #2", "Banner names the approved revision being shown");
  assert_contains($got, "Revision #5 is pending approval", "Banner names the pending revision");
  assert_contains($got, "2 of 3 approvals given", "Banner shows approval count");
  assert_contains($got, "{$url}?latest=1", "Banner links to the latest revision");
  assert_not_contains($got, "#D9381E", "Banner is not the warning style");
  assert_contains(
    $got,
    "the most recent approved version of this page.<br>Revision #5 is pending approval",
    "Pending revision starts on its own line"
  );
}

function testApprovalBannerLatestPending() {
  $state = [
    "approved_revision" => 2,
    "approved_id" => 12,
    "latest_revision" => 5,
    "latest_id" => 15,
    "approvals" => [2 => [1, 2], 5 => [1]],
    "thresh" => 2,
    "approval_timestamp" => null,
  ];
  $url = "https://wiki.protohaven.org/books/tools/page/bandsaw";
  $got = approvalBanner($state, $url, "latest");
  assert_contains($got, "1 of 2 approvals given", "Banner shows approval count for latest revision");
  assert_contains($got, "href=\"{$url}\"", "Banner links back to the approved content");
  assert_contains($got, "revision #2", "Banner names the approved revision");
  assert_not_contains($got, "latest=1", "Banner doesn't link to itself");
  assert_contains(
    $got,
    "is pending approval (<a href=\"/approvals\">1 of 2 approvals given</a>).<br><a href=\"{$url}\">See revision #2</a>",
    "Link to the approved content starts on its own line"
  );
}

function testApprovalBannerNoApprovals() {
  $state = [
    "approved_revision" => null,
    "latest_revision" => 5,
    "latest_id" => 15,
    "approvals" => [5 => [1]],
    "thresh" => 2,
  ];
  $got = approvalBanner($state, "https://wiki.protohaven.org/books/tools/page/bandsaw", "latest");
  assert_contains($got, "This revision (#5) is pending approval", "Pending approval disclaimer shown");
  assert_contains($got, "1 of 2 approvals given", "Banner shows approval count");
}

function testApprovalBannerLatestApproved() {
  $state = [
    "approved_revision" => 5,
    "approved_id" => 15,
    "latest_revision" => 5,
    "latest_id" => 15,
    "approvals" => [5 => [1, 2]],
    "thresh" => 2,
    "approval_timestamp" => 1735689600,
  ];
  $got = approvalBanner($state, "https://wiki.protohaven.org/books/tools/page/bandsaw", "latest");
  assert_contains($got, "Approved", "Approval note shown");
  assert_contains($got, "href=\"/approvals\"", "Approval note links to approvals page");
}

function testApprovalBannerNotEnrolled() {
  $state = ["approved_revision" => "all", "latest_revision" => 5, "latest_id" => 15];
  assert_equal(approvalBanner($state, "https://wiki/books/tools/page/foo", "latest"), "", "No banner on permanent approval");
  $state = ["approved_revision" => null, "latest_revision" => null];
  assert_equal(approvalBanner($state, "https://wiki/books/tools/page/foo", "approved"), "", "No banner without revisions");
}

function testApprovalBannerWithActions() {
  $url = "https://wiki.protohaven.org/books/tools/page/bandsaw";
  $menu = "<div class=\"ph-approval-actions\">MENU</div>";
  $pending = [
    "approved_revision" => 2,
    "approved_id" => 12,
    "latest_revision" => 5,
    "latest_id" => 15,
    "approvals" => [5 => [1]],
    "thresh" => 2,
  ];

  // The red pending-approval banner holds the action menu.
  $got = approvalBanner($pending, $url, "latest", $menu);
  assert_contains($got, "ph-approval-pending-banner", "Pending banner gets the marker class");
  assert_contains($got, "This revision (#5) is pending approval", "Banner text still shown");
  assert_contains($got, "1 of 2 approvals given", "Banner still shows the approval count");
  assert_contains($got, $menu, "Action menu embedded in the banner");
  assert_contains($got, "<style>", "Styles for the embedded menu included");
  if (strpos($got, "pending approval") > strpos($got, $menu)) {
    throw new AssertionError("Menu should follow the banner message, not precede it");
  }
  // No menu, no extra wrappers.
  $alone = approvalBanner($pending, $url, "latest");
  assert_not_contains($alone, "ph-approval-pending-banner", "Marker class only added with the menu");

  // The blue "showing the approved revision" notice holds it too.
  $got = approvalBanner($pending, $url, "approved", $menu);
  assert_contains($got, "ph-approval-pending-banner", "Approved-revision notice is a pending banner");
  assert_contains($got, $menu, "Action menu embedded in the approved-revision notice");
  assert_contains($got, "See the latest revision", "Notice still links to the latest revision");

  // The small "Approved" note is not a banner: the menu stays beside it.
  $approved = [
    "approved_revision" => 5,
    "approved_id" => 15,
    "latest_revision" => 5,
    "latest_id" => 15,
    "approvals" => [5 => [1, 2]],
    "thresh" => 2,
    "approval_timestamp" => 1735689600,
  ];
  $got = approvalBanner($approved, $url, "latest", $menu);
  assert_contains($got, "Approved", "Approved note still shown");
  assert_not_contains($got, "ph-approval-pending-banner", "Approved note is not a pending banner");
  assert_not_contains($got, $menu, "Approved note doesn't swallow the action menu");
}

/**
 * Build a page with two revisions (rev #1 approved, rev #2 pending).
 * Only usable via run_tests.php, which stubs out BookStack's models.
 */
function mkApprovalTestPage($comments) {
  $page = new Page();
  $page->slug = "bandsaw";
  $page->book_slug = "tools";
  $page->html = "LATEST CONTENT";
  $page->revisions = [
    (object) ["id" => 4, "revision_number" => 1, "html" => "APPROVED CONTENT"],
    (object) ["id" => 9, "revision_number" => 2, "html" => "LATEST CONTENT"],
  ];
  $page->comments = $comments;
  return $page;
}

function testApprovalActionComment() {
  assert_equal(approvalActionComment("approve", 5), "Approve #5", "Approve comment for a revision");
  assert_equal(approvalActionComment("approve_all", 5), "Approve #forever", "Approve all comment");
  assert_equal(approvalActionComment("unapprove", 5), null, "Unapprove has no comment");
  assert_equal(approvalActionComment("bogus", 5), null, "Unknown action has no comment");
  assert_equal(Approval::extractCommand(approvalActionComment("approve", 5)), ["action" => "approve", "rev" => 5], "Approve comment round-trips through extractCommand");
}

function testPlanApprovalAction() {
  $comments = [
    ["author" => 1, "html" => "<p>Approve #2</p>"],
    ["author" => 1, "html" => "<p>Looks good to me!</p>"],
    ["author" => 2, "html" => "<p>Approve #5</p>"],
    ["author" => 2, "html" => "<p>Reject #4</p>"],
  ];

  $plan = planApprovalAction($comments, 1, "approve", 5);
  assert_equal($plan["create"], "Approve #5", "Approve creates a comment for the revision");
  assert_equal($plan["delete"], [], "Approve deletes nothing");

  $plan = planApprovalAction($comments, 1, "approve", 2);
  assert_equal($plan["create"], null, "Approving an already-approved revision is a no-op");

  $plan = planApprovalAction($comments, 1, "approve_all", 5);
  assert_equal($plan["create"], "Approve #forever", "Approve All creates a permanent approval");

  // Unapprove only removes the acting user's comments for the given revision.
  $plan = planApprovalAction($comments, 1, "unapprove", 2);
  assert_equal($plan["create"], null, "Unapprove creates nothing");
  assert_equal(count($plan["delete"]), 1, "Unapprove removes only the user's approval comments");
  assert_equal($plan["delete"][0]["html"], "<p>Approve #2</p>", "Unapprove keeps discussion comments");

  $plan = planApprovalAction($comments, 1, "unapprove", 5);
  assert_equal($plan["delete"], [], "Unapprove ignores approvals of other revisions");

  $plan = planApprovalAction($comments, 2, "unapprove", 5);
  assert_equal(count($plan["delete"]), 1, "Unapprove removes the user's approval of that revision");
  assert_equal($plan["delete"][0]["html"], "<p>Approve #5</p>", "Unapprove removes the approval comment");

  $plan = planApprovalAction($comments, 2, "unapprove", 4);
  assert_equal(count($plan["delete"]), 1, "Unapprove removes the user's rejection of that revision");
  assert_equal($plan["delete"][0]["html"], "<p>Reject #4</p>", "Unapprove removes the rejection comment");

  $plan = planApprovalAction($comments, 2, "unapprove", 9);
  assert_equal($plan["delete"], [], "Unapprove of an unattributed revision removes nothing");

  // A forever approval is what's approving the current revision, so it goes too.
  $forever = [
    ["author" => 1, "html" => "<p>Approve #forever</p>"],
    ["author" => 1, "html" => "<p>Approve #2</p>"],
    ["author" => 2, "html" => "<p>Approve #forever</p>"],
    ["author" => 2, "html" => "<p>Approve #7</p>"],
  ];
  $plan = planApprovalAction($forever, 1, "unapprove", 7);
  assert_equal(count($plan["delete"]), 1, "Unapprove removes a forever comment approving this revision");
  assert_equal($plan["delete"][0]["html"], "<p>Approve #forever</p>", "Unapprove removes the forever comment");
  assert_equal(approvalActionCommentsToDelete($forever, 1, 7)[0]["html"], "<p>Approve #forever</p>", "Only the acting user's forever comment is removed");
  assert_equal(count(approvalActionCommentsToDelete($forever, 1, 2)), 2, "Unapprove of rev 2 removes that revision and forever");

  $plan = planApprovalAction([["author" => 1, "html" => "<p>Approve #forever</p>"]], 1, "approve", 5);
  assert_equal($plan["create"], null, "No new approval when already approved forever");

  $plan = planApprovalAction([["author" => 1, "html" => "<p>Approve #forever</p>"]], 1, "approve_all", 5);
  assert_equal($plan["create"], null, "Approve All is idempotent");

  $plan = planApprovalAction($comments, 1, "bogus", 5);
  assert_equal($plan, ["create" => null, "delete" => []], "Unknown action does nothing");
}

function testApprovalDisplayedRevision() {
  $state = ["approved_revision" => 1, "latest_revision" => 2];
  assert_equal(approvalDisplayedRevision($state, "approved"), 1, "Approved display targets the approved revision");
  assert_equal(approvalDisplayedRevision($state, "latest"), 2, "Latest display targets the latest revision");

  assert_equal(approvalDisplayedRevision(["approved_revision" => null, "latest_revision" => 3], "latest"), 3, "Unapproved pages target the latest revision");
  assert_equal(approvalDisplayedRevision(["approved_revision" => "all", "latest_revision" => 3], "latest"), 3, "Approve-forever pages target the latest revision");
  assert_equal(approvalDisplayedRevision(["approved_revision" => 3, "latest_revision" => 3], "latest"), 3, "Fully approved pages target the latest revision");
}

function testApprovalActionsMenu() {
  $page = mkApprovalTestPage([]);
  $state = ["latest_revision" => 5];

  assert_equal(approvalActionsMenu($page, $state, false), "", "No menu for non-approvers");

  $menu = approvalActionsMenu($page, $state, true);
  assert_contains($menu, "Approve All", "Menu has Approve All button");
  assert_contains($menu, ">Approve<", "Menu has Approve button");
  assert_contains($menu, ">Unapprove<", "Menu has Unapprove button");
  assert_contains($menu, 'action="/approvals/tools/bandsaw"', "Menu posts to the page's approval route");
  assert_contains($menu, 'name="rev" value="5"', "Menu submits the latest revision");
  assert_contains($menu, 'name="_token"', "Menu includes a CSRF token");
  assert_contains($menu, 'component="dropdown"', "Menu uses BookStack's dropdown component");

  // Unapprove targets the revision being viewed, not the pending latest one.
  $menu = approvalActionsMenu($page, ["latest_revision" => 5], true, 3);
  assert_contains($menu, 'value="unapprove"><input type="hidden" name="rev" value="3"', "Unapprove submits the viewed revision");
  assert_contains($menu, 'value="approve"><input type="hidden" name="rev" value="5"', "Approve still submits the latest revision");
  assert_contains($menu, "Remove your approval of revision #3", "Unapprove tooltip names the revision");

  assert_equal(approvalActionsMenu($page, ["latest_revision" => 0], true), "", "No menu without a revision");
}

function testApproverStatusBanner() {
  $got = approverStatusBanner(1, 1);
  assert_contains($got, "1 page needs approval", "Singular pending count");
  assert_contains($got, "you've helped approve 1 page", "Singular helped count");
  assert_contains($got, "Wiki Approver", "Banner names the approver role");
  assert_contains($got, 'href="/approvals"', "Banner links to the approvals page");

  $got = approverStatusBanner(4, 12);
  assert_contains($got, "4 pages need approval", "Plural pending count");
  assert_contains($got, "you've helped approve 12 pages", "Plural helped count");

  // The banner can be dismissed; everything else sits left of the "X".
  assert_contains($got, "ph-approver-banner-dismiss", "Banner has a dismiss button");
  assert_contains($got, "Hide approver banner for 14 days", "Dismiss button is labelled");
  if (strpos($got, "Review approvals") > strpos($got, "ph-approver-banner-dismiss")) {
    throw new AssertionError("Dismiss button should be to the right of the approvals link");
  }

  $blade = file_get_contents(__DIR__ . "/approvals_banner.blade.php");
  assert_contains($blade, "ph-approver-banner-hidden-until", "Dismissal stored in localStorage");
  assert_contains($blade, "14 * 24 * 60 * 60 * 1000", "Dismissal lasts 14 days");
  assert_contains($blade, "banner.hidden = true", "Banner is hidden when dismissed");
  assert_contains($blade, "banner.hidden = false", "Banner can be restored by the toast's undo");

  // Dismissing pops a toast explaining the 14 day window, offering to hide the
  // banner forever on this device and letting that be undone.
  assert_contains($blade, "ph-approver-toast", "Toast element present");
  assert_contains($blade, 'role="status"', "Toast is announced to screen readers");
  assert_contains($blade, "Approver banner hidden for 14 days.", "Toast states the 14 day duration");
  assert_contains($blade, "Hide forever on this device", "Toast offers a permanent hide");
  assert_contains($blade, "ph-approver-banner-hidden-forever", "Permanent hide stored separately");
  assert_contains($blade, "Approver banner hidden forever on this device.", "Toast confirms the permanent hide");
  assert_contains($blade, "'Undo'", "Permanent hide can be undone");
  assert_contains($blade, "Approver banner restored.", "Undo confirms the banner is back");
  assert_contains($blade, "print-hidden", "Toast is not printed");
}

function testApprovalOverviewFromData() {
  $pages = [
    [
      "id" => 10, "name" => "Bandsaw", "url" => "https://wiki.test/books/tools/page/bandsaw",
      "book" => "Tools", "chapter" => "Shop", "thresh" => 2,
      "created_by" => 9, "updated_by" => 9, "tags" => [["name" => "maint_level", "value" => "2"]],
    ],
    [
      "id" => 11, "name" => "Air Compressor", "url" => "https://wiki.test/books/tools/page/air",
      "book" => "Tools", "chapter" => "", "thresh" => 1,
      "created_by" => 8, "updated_by" => 8, "tags" => [],
    ],
    [
      "id" => 12, "name" => "Planer", "url" => "https://wiki.test/books/tools/page/planer",
      "book" => "Tools", "chapter" => "", "thresh" => 2,
      "created_by" => 8, "updated_by" => 8, "tags" => [],
    ],
    [
      "id" => 13, "name" => "Ignored", "url" => "https://wiki.test/books/other/page/ignored",
      "book" => "Other", "chapter" => "", "thresh" => 0,
      "created_by" => 8, "updated_by" => 8, "tags" => [],
    ],
    [
      "id" => 14, "name" => "Never approved", "url" => "https://wiki.test/books/tools/page/never",
      "book" => "Tools", "chapter" => "", "thresh" => 1,
      "created_by" => 1, "updated_by" => 1, "tags" => [],
    ],
  ];
  $revisions = [
    10 => [["id" => 100, "revision_number" => 1, "created_by" => 9], ["id" => 101, "revision_number" => 2, "created_by" => 9]],
    11 => [["id" => 110, "revision_number" => 1, "created_by" => 8]],
    12 => [["id" => 120, "revision_number" => 1, "created_by" => 8]],
    14 => [["id" => 140, "revision_number" => 1, "created_by" => 1]],
  ];
  $comments = [
    10 => [
      ["html" => "<p>Approve #1</p>", "author" => 1],
      ["html" => "<p>Approve #1</p>", "author" => 2],
      ["html" => "<p>Nice saw</p>", "author" => 3],
    ],
    11 => [["html" => "<p>Approve #1</p>", "author" => 1]],
    12 => [["html" => "<p>Approve #forever</p>", "author" => 3]],
  ];
  $approvers = [1 => true, 2 => true, 3 => true];

  $got = approvalOverviewFromData($pages, $revisions, $comments, $approvers);
  assert_equal($got["pending_count"], 2, "Only pages needing approval are counted");
  assert_equal(count($got["rows"]), 2, "Only pages needing approval are listed");
  assert_equal($got["helped"], [1 => 2, 2 => 1, 3 => 1], "Pages helped approve counted per approver");

  $rows = [];
  foreach ($got["rows"] as $row) {
    $rows[$row["page_id"]] = $row;
  }

  $bandsaw = $rows[10];
  assert_equal($bandsaw["latest_rev"], 2, "Row uses the latest revision");
  assert_equal($bandsaw["approved_rev"], 1, "Row reports the last approved revision");
  assert_equal($bandsaw["approved_id"], 100, "Row resolves the approved revision id");
  assert_equal($bandsaw["given"], 0, "Approvals for the latest revision counted");
  assert_equal($bandsaw["needed"], 2, "Remaining approvals needed");
  assert_equal($bandsaw["creator_ids"], [9], "Row records the page's creator/editor");
  assert_equal($bandsaw["approver_ids"], [1, 2], "Row records prior approvers only");

  $never = $rows[14];
  assert_equal($never["approved_rev"], null, "Never-approved page has no approved revision");
  assert_equal($never["needed"], 1, "Never-approved page needs a full approval");
  assert_equal($never["creator_ids"], [1], "Never-approved page records its creator");

  // Per-approver history, including pages that are now fully approved.
  $past = [];
  foreach ($got["approved"][1] as $row) {
    $past[$row["page_id"]] = $row;
  }
  assert_equal(array_keys($past), [10, 11], "Approver 1's history holds every page they approved");
  assert_equal($past[10]["my_rev"], 1, "History records the approved revision");
  assert_equal($past[10]["needs_approval"], true, "Still-pending page is flagged as such");
  assert_equal($past[11]["needs_approval"], false, "Fully approved page is flagged as approved");
  assert_equal($past[11]["name"], "Air Compressor", "History rows carry page details");

  assert_equal(count($got["approved"][2]), 1, "Approver 2 only approved one page");
  $forever = $got["approved"][3][0];
  assert_equal($forever["page_id"], 12, "Forever approvals are recorded");
  assert_equal($forever["my_rev"], "all", "Approve #forever recorded as 'all'");
  assert_equal($forever["needs_approval"], false, "Forever-approved page needs no approval");

  // Approvers with no approvals have no history.
  $got = approvalOverviewFromData($pages, $revisions, $comments, $approvers + [4 => true]);
  assert_equal(isset($got["approved"][4]), false, "Approvers who haven't approved anything have no history");
}

function testApprovalPastList() {
  $pages = [
    [
      "id" => 20, "name" => "Bandsaw", "url" => "https://wiki.test/books/tools/page/bandsaw",
      "book" => "Tools", "chapter" => "", "thresh" => 2,
      "created_by" => 9, "updated_by" => 9, "tags" => [],
    ],
    [
      "id" => 21, "name" => "Air Compressor", "url" => "https://wiki.test/books/tools/page/air",
      "book" => "Tools", "chapter" => "", "thresh" => 2,
      "created_by" => 9, "updated_by" => 9, "tags" => [],
    ],
  ];
  $revisions = [
    20 => [["id" => 200, "revision_number" => 1, "created_by" => 9], ["id" => 201, "revision_number" => 2, "created_by" => 9]],
    21 => [["id" => 210, "revision_number" => 1, "created_by" => 9]],
  ];
  $comments = [
    20 => [
      ["html" => "<p>Approve #1</p>", "author" => 1, "timestamp" => 1000],
      ["html" => "<p>Approve #2</p>", "author" => 1, "timestamp" => 2000],
    ],
    21 => [["html" => "<p>Approve #1</p>", "author" => 2, "timestamp" => 500]],
  ];
  $approvers = [1 => true, 2 => true];

  $got = approvalOverviewFromData($pages, $revisions, $comments, $approvers);
  $mine = $got["approved"][1];
  assert_equal(count($mine), 1, "One history row per page, not per approval comment");
  assert_equal($mine[0]["my_rev"], 2, "Highest approved revision wins");
  assert_equal($mine[0]["my_timestamp"], 2000, "Most recent approval timestamp kept");
  assert_equal($got["helped"][1], 1, "Helped count matches the history");

  // Sorted like the pending lists.
  $sorted = sortApprovalRows(array_merge($mine, $got["approved"][2]));
  assert_equal(
    implode(",", array_column($sorted, "name")),
    "Air Compressor,Bandsaw",
    "History rows sort by book, chapter and page name"
  );

  $blade = file_get_contents(__DIR__ . "/approvals.blade.php");
  assert_contains($blade, "Past Approvals", "Past approvals section heading present");
  assert_contains($blade, "No documents.", "Empty sections show a placeholder");
  assert_contains($blade, "ph-approval-empty", "Placeholder is marked for styling");
  $source = file_get_contents(__DIR__ . "/approvals.php");
  assert_contains($source, "\"past\" => \$past", "Approvals route passes the viewer's past approvals");
}

function testArrangeApprovalRows() {
  $rows = [
    ["page_id" => 1, "name" => "Zebra", "book" => "Tools", "chapter" => "", "creator_ids" => [7], "approver_ids" => []],
    ["page_id" => 2, "name" => "Alpha", "book" => "Tools", "chapter" => "Shop", "creator_ids" => [8], "approver_ids" => [7]],
    ["page_id" => 3, "name" => "Beta", "book" => "Clearances", "chapter" => "", "creator_ids" => [8], "approver_ids" => []],
    ["page_id" => 4, "name" => "Alpha", "book" => "Tools", "chapter" => "", "creator_ids" => [8], "approver_ids" => []],
  ];

  $got = arrangeApprovalRows($rows, 7);
  assert_equal(implode(",", array_column($got["mine"], "page_id")), "1,2", "Created and approved pages grouped first");
  assert_equal(implode(",", array_column($got["others"], "page_id")), "3,4", "Other pages sorted after");

  $got = arrangeApprovalRows($rows, 0);
  assert_equal($got["mine"], [], "Guests have no grouped pages");
  assert_equal(count($got["others"]), 4, "Guests see all pages in the second group");
}

function testApprovalPageContent() {
  if (!class_exists("ProtohavenRequest")) {
    return; // Only available via run_tests.php
  }
  Role::$approver_ids = [1, 2];
  getApproverIDs(true);
  $approved = [
    new ProtohavenComment("Approve #1", 1, 1735689600),
    new ProtohavenComment("Approve #1", 2, 1735689700),
  ];

  // Default page view shows the most recent approved revision.
  $GLOBALS["protohaven_request"] = new ProtohavenRequest("/books/tools/page/bandsaw");
  $got = approvalPageContent("LATEST CONTENT", mkApprovalTestPage($approved));
  assert_contains($got, "APPROVED CONTENT", "Approved revision content shown by default");
  assert_not_contains($got, "LATEST CONTENT", "Latest revision content hidden by default");
  assert_contains($got, "/books/tools/page/bandsaw?latest=1", "Banner links to the latest revision");
  assert_not_contains($got, "ph-approval-pending-banner", "Non-approvers just get the plain notice");

  // ...unless the latest revision is explicitly requested.
  $GLOBALS["protohaven_request"] = new ProtohavenRequest("/books/tools/page/bandsaw", ["latest" => "1"]);
  $got = approvalPageContent("LATEST CONTENT", mkApprovalTestPage($approved));
  assert_contains($got, "LATEST CONTENT", "Latest revision content shown when requested");
  assert_not_contains($got, "APPROVED CONTENT", "Approved revision content not shown when latest requested");
  assert_contains($got, "This revision (#2) is pending approval", "Banner warns about pending approval");
  assert_contains($got, "href=\"https://wiki.test/books/tools/page/bandsaw\"", "Banner links to approved content");

  // Pages with no approved revisions just show the latest content.
  $GLOBALS["protohaven_request"] = new ProtohavenRequest("/books/tools/page/bandsaw");
  $got = approvalPageContent("LATEST CONTENT", mkApprovalTestPage([new ProtohavenComment("Approve #2", 1, 1735689600)]));
  assert_contains($got, "LATEST CONTENT", "Latest revision content shown without approvals");
  assert_contains($got, "This revision (#2) is pending approval", "Banner warns about pending approval");

  // Revision, export and other non-page views are left alone.
  $GLOBALS["protohaven_request"] = new ProtohavenRequest("/books/tools/page/bandsaw/revisions/4");
  assert_equal(approvalPageContent("LATEST CONTENT", mkApprovalTestPage($approved)), null, "Revision view untouched");
  $GLOBALS["protohaven_request"] = new ProtohavenRequest("/books/tools/page/bandsaw/export/pdf");
  assert_equal(approvalPageContent("LATEST CONTENT", mkApprovalTestPage($approved)), null, "Export view untouched");

  // Pages that aren't enrolled in the approval process are left alone.
  $page = mkApprovalTestPage($approved);
  $page->book_slug = "clearances";
  $GLOBALS["protohaven_request"] = new ProtohavenRequest("/books/clearances/page/bandsaw");
  assert_equal(approvalPageContent("LATEST CONTENT", $page), null, "Non-enrolled page untouched");

  // Approvers get a drop-down action menu alongside the banner.
  $GLOBALS["protohaven_user"] = (object) ["id" => 1, "name" => "Approver"];
  $GLOBALS["protohaven_request"] = new ProtohavenRequest("/books/tools/page/bandsaw");
  $got = approvalPageContent("LATEST CONTENT", mkApprovalTestPage($approved));
  assert_contains($got, "Approval Actions", "Approvers see the action menu");
  assert_contains($got, ">Approve All<", "Approvers can approve all revisions");
  assert_contains($got, ">Unapprove<", "Approvers can unapprove");
  assert_contains($got, "APPROVED CONTENT", "Banner and menu don't hide the approved content");
  assert_contains($got, "ph-approval-pending-banner", "Action menu rendered inside the pending-approval banner");
  // Viewing the approved revision (#1) while #2 is pending: Approve targets #2,
  // Unapprove targets the revision being viewed (#1).
  assert_contains($got, 'value="approve"><input type="hidden" name="rev" value="2"', "Approve targets the latest revision");
  assert_contains($got, 'value="unapprove"><input type="hidden" name="rev" value="1"', "Unapprove targets the viewed revision");

  // When the latest revision is being viewed, Unapprove targets it.
  $GLOBALS["protohaven_request"] = new ProtohavenRequest("/books/tools/page/bandsaw", ["latest" => "1"]);
  $got = approvalPageContent("LATEST CONTENT", mkApprovalTestPage($approved));
  assert_contains($got, 'value="unapprove"><input type="hidden" name="rev" value="2"', "Unapprove targets the latest revision when it's shown");
  $GLOBALS["protohaven_request"] = new ProtohavenRequest("/books/tools/page/bandsaw");

  $GLOBALS["protohaven_user"] = (object) ["id" => 42, "name" => "Member"];
  $got = approvalPageContent("LATEST CONTENT", mkApprovalTestPage($approved));
  assert_not_contains($got, "Approval Actions", "Non-approvers don't see the action menu");
  $GLOBALS["protohaven_user"] = null;
  $GLOBALS["protohaven_request"] = null;
}


Theme::listen(ThemeEvents::ROUTES_REGISTER_WEB, function (Router $router) {
  $router->get('/unittest/approvals', function () {
    testExtractCommand();
    testResolveState();
    testDisplayMode();
    testApprovalBannerApprovedShown();
    testApprovalBannerLatestPending();
    testApprovalBannerNoApprovals();
    testApprovalBannerLatestApproved();
    testApprovalBannerNotEnrolled();
    testApprovalBannerWithActions();
    testApprovalActionComment();
    testPlanApprovalAction();
    testApprovalDisplayedRevision();
    testApprovalActionsMenu();
    testApproverStatusBanner();
    testApprovalsNavLink();
    testCurrentUserId();
    testApprovalListRowLayout();
    testApprovalOverviewFromData();
    testApprovalPastList();
    testArrangeApprovalRows();
    testApprovalPageContent();
    echo "ALL TESTS PASS";
  });
});


function testApprovalStateWithNeonApprovers() {
  $state = [
    "approved_revision" => 1,
    "approvals" => [1 => [10, 20], 2 => [30]],
  ];
  $got = approvalStateWithNeonApprovers($state, [10 => "111", 20 => "222"]);
  assert_equal($got["approvals"], [1 => ["111", "222"], 2 => ["30"]], "Approver IDs mapped to Neon IDs with fallback");
  assert_equal($state["approvals"], [1 => [10, 20], 2 => [30]], "Original state is not modified");
}

function testApprovalListRowLayout() {
  $blade = file_get_contents(__DIR__ . "/approvals.blade.php");
  assert_contains($blade, "ph-approvals-page py-l", "Approvals card is padded away from the header");
  assert_contains($blade, "display:block; width:100%;", "Page title link spans the full row");
  $row = substr($blade, strpos($blade, "item-list-row ph-approval-item"));
  $title = strpos($row, "ph-approval-item-title");
  $meta = strpos($row, '<div class="text-muted text-small">');
  if ($title === false || $meta === false || $title > $meta) {
    throw new AssertionError("Title link should come before the metadata underneath it");
  }
  assert_not_contains(
    substr($row, 0, $meta),
    "flex-container-row ph-approval-item",
    "Row itself isn't a flex row"
  );
}

function testCurrentUserId() {
  $GLOBALS["protohaven_user"] = null;
  assert_equal(currentUserId(), 0, "No user means no id");
  $GLOBALS["protohaven_user"] = (object) ["id" => 5, "name" => "Someone"];
  assert_equal(currentUserId(), 5, "Logged-in user id returned");
  // BookStack's guest user is a real row with an id; it must not count as one.
  $GLOBALS["protohaven_user"] = new class {
    public $id = 2;
    public function isGuest() {
      return true;
    }
  };
  assert_equal(currentUserId(), 0, "BookStack's guest account has no user id");
  $GLOBALS["protohaven_user"] = null;
}

function testApprovalsNavLink() {
  assert_equal(approvalsNavLink(false), "", "Non-approvers don't get the navbar link");
  assert_equal(approvalsNavLink(0), "", "guests don't get the navbar link");
  $link = approvalsNavLink(true);
  assert_contains($link, 'href="/approvals"', "approvers get a link to /approvals");
  assert_contains($link, "Approvals", "link is labelled Approvals");
  assert_not_contains(approvalsNavLink(false), "/approvals", "no link for non-approvers");

  $source = file_get_contents(__DIR__ . "/approvals.php");
  assert_contains(
    $source,
    "renderAfter('layouts.parts.header-links', 'approvals_nav_link')",
    "Approvals link renders in the navbar links row"
  );
  $blade = file_get_contents(__DIR__ . "/approvals_nav_link.blade.php");
  assert_contains($blade, "approvalsNavLink()", "navbar blade view renders the approver-only link");
}

?>
