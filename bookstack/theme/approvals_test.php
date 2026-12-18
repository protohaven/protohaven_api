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

function testApprovalPageContent() {
  if (!class_exists("ProtohavenRequest")) {
    return; // Only available via run_tests.php
  }
  Role::$approver_ids = [1, 2];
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
    testApprovalPageContent();
    echo "ALL TESTS PASS";
  });
});
?>
