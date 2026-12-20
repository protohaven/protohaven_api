<?php
use BookStack\Activity\CommentRepo;
use BookStack\Activity\Models\Comment;
use BookStack\Entities\Models\PageRevision;
use BookStack\Entities\Queries\PageQueries;
use BookStack\Entities\Models\Page;
use BookStack\Entities\Tools\PageContent;
use BookStack\Theming\ThemeEvents;
use BookStack\Theming\ThemeViews;
use BookStack\Facades\Theme;
use Illuminate\Http\Request;
use Illuminate\Routing\Router;
use BookStack\Users\Models\Role;
use BookStack\Users\Models\User;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Log;
use BookStack\Util\CspService;

const APPROVAL_OVERVIEW_CACHE_KEY = "ph_approval_overview";
const APPROVAL_OVERVIEW_CACHE_TTL = 60;

$approvers = null;
function getApproverIDs($reset = false) {
  global $approvers;
  if ($reset) {
    $approvers = null;
  }
  if (is_array($approvers)) {
    return $approvers;
  }
  $approvers = array();
  // This could be cached in the future
  $roles = Role::whereIn('display_name', array("Wiki Approver"))->get()->all();
  foreach ($roles as $r) {
    foreach ($r->users()->get()->all() as $u) {
      $approvers[$u->id] = true;
    }
  }
  return $approvers;
}

function userIsApprover($user_id) {
  $user_id = (int) $user_id;
  if ($user_id <= 0) {
    return false;
  }
  return array_key_exists($user_id, getApproverIDs());
}

function currentUserId() {
  if (!function_exists('user')) {
    return 0;
  }
  $u = user();
  if (!$u) {
    return 0;
  }
  // BookStack's guest account is a real `users` row (the "Public" user), so
  // guests have a non-zero id. Treat them as having no user id at all.
  if (method_exists($u, "isGuest") && $u->isGuest()) {
    return 0;
  }
  return (int) $u->id;
}

/**
 * Map BookStack user IDs to their Neon account IDs (the OIDC external auth
 * ID). Approvals are stored against BookStack's internal user IDs; reports
 * consumed by the API use Neon IDs so callers can match instructors without
 * making a separate BookStack users API request.
 */
function bookstackUserInfoMap() {
  $result = array();
  foreach (User::query()->get() as $u) {
    $result[(int) $u->id] = array(
      "name" => (string) ($u->name ?? $u->email ?? ""),
      "neon_id" => !empty($u->external_auth_id) ? (string) $u->external_auth_id : null,
    );
  }
  return $result;
}

function approvalNeonIDMap() {
  $result = array();
  foreach (bookstackUserInfoMap() as $id => $user) {
    if (!empty($user["neon_id"])) {
      $result[$id] = $user["neon_id"];
    }
  }
  return $result;
}

/** Return an epoch timestamp from a BookStack model's date fields. */
function bookstackModelTimestamp($model) {
  $t = $model->updated_at ?? $model->created_at ?? null;
  if (is_null($t)) {
    return null;
  }
  if (is_object($t) && isset($t->timestamp)) {
    return (int) $t->timestamp;
  }
  $ts = strtotime((string) $t);
  return $ts === false ? null : $ts;
}

/**
 * Replace BookStack system user IDs in approval lists with Neon IDs where
 * known, leaving unmapped IDs intact so approval counts are unchanged.
 */
function approvalStateWithNeonApprovers($state, $neon_ids) {
  if (!isset($state["approvals"]) || !is_array($state["approvals"])) {
    return $state;
  }
  $approvals = array();
  foreach ($state["approvals"] as $rev => $ids) {
    $approvals[$rev] = array_map(function ($id) use ($neon_ids) {
      return $neon_ids[(int) $id] ?? (string) $id;
    }, $ids);
  }
  $state["approvals"] = $approvals;
  return $state;
}

class Approval {
  const DEFAULT_APPROVAL_THRESH = 2;

  public static function getPageState(Page $page, int $rev_id, int $thresh) {
    $cc = $page->comments()->with('createdBy')->get()->all();
    $approvers = getApproverIDs();
    $cc = array_map(function($c) { return ["html" => $c->html, "author" => $c['updated_by'], "timestamp" => $c->updated_at->timestamp]; }, $cc);

    $result = Approval::resolveState($cc, $approvers, $thresh);
    if (!$rev_id) {
      $cur_rev = $page->currentRevision()->get()->first();
    } else {
      $cur_rev = $page->revisions()->where('id', $rev_id)->get()->first();
    }
    if (!is_null($cur_rev)) {
      $result["current_revision"] = $cur_rev->revision_number;
      $result['current_id'] = $cur_rev->id;
    }

    # The most recent revision of the page, regardless of which revision was
    # requested; used to tell whether the viewed content is out of date.
    $latest_rev = $page->currentRevision()->get()->first();
    if (!is_null($latest_rev)) {
      $result["latest_revision"] = $latest_rev->revision_number;
      $result["latest_id"] = $latest_rev->id;
    }
    $result["thresh"] = $thresh;

    # A page "#1" revision could actually be .../revisions/4 in the URL, as it's by ID
    # and not rev number. We must resolve the revision ID here so that we can provide
    # a link to the user.
    $approved = $page->revisions()->where('revision_number', $result['approved_revision'])->get()->first();
    if ($approved) {
        $result['approved_id'] = $approved->id;
    }
    $result['url'] = $page->getUrl();
    return $result;
  }

  public static function extractCommand($comment) {
    if (preg_match('/(approve|reject)\s*#forever/i', $comment, $matches)) {
      return ["action" => strtolower($matches[1]), "rev" => "all"];
    }

    if (!preg_match('/(approve|reject)\s*#(\d+)/i', $comment, $matches)) {
      return null;
    }
    $a = strtolower($matches[1]);
    $r = (int)$matches[2];
    return ["action" => $a, "rev" => $r];
  }

  /**
   * Decide which revision's content should be shown to someone viewing a page.
   *
   * Returns "approved" when the most recent approved revision is older than the
   * page's latest revision (and the viewer hasn't asked for the latest
   * revision), otherwise "latest".
   */
  public static function displayMode($state, $requested_latest) {
    if ($requested_latest) {
      return "latest";
    }
    $approved = $state["approved_revision"] ?? null;
    if (is_null($approved) || $approved === "all") {
      return "latest";
    }
    if (!isset($state["approved_id"], $state["latest_revision"])) {
      return "latest";
    }
    if ($approved == $state["latest_revision"]) {
      return "latest";
    }
    return "approved";
  }

  public static function resolveState($cc, $approvers, $thresh) {
    $latest_approved = null;
    $approval_timestamp = null;
    $revs_approval = array();
    foreach ($cc as $c) {
      if (!array_key_exists($c['author'], $approvers)) {
        continue;
      }
      $m = Approval::extractCommand($c['html'], $approvers);
      if (!$m) {
        continue;
      }
      if ($m['action'] == "approve" && $m['rev'] == "all") {
        $latest_approved = "all";
        break;
      } else if ($m['action'] == "reject") {
        $revs_approval[$m['rev']] = [];
      } else { // action == approve
        if (!array_key_exists($m['rev'], $revs_approval)) {
          $revs_approval[$m['rev']] = array();
        }
        if (!in_array($c['author'], $revs_approval[$m['rev']])) {
          array_push($revs_approval[$m['rev']], $c['author']);
        }
        if (count($revs_approval[$m['rev']]) >= $thresh && (is_null($latest_approved) || $m['rev'] > $latest_approved)) {
          $latest_approved = $m['rev'];
          $approval_timestamp = $c["timestamp"] ?? null;
        }
      }
    }
    return array(
      "approved_revision" => $latest_approved,
      "approval_timestamp" => $approval_timestamp,
      "approvals" => $revs_approval,
    );
  }
}


function approvalThresh($page) {
  // Return the number of approvals needed for the given page, or 0 if none are needed.
  foreach ($page->tags as $tag) {
    if (strpos($tag->name, 'maint_') === 0) {
      return 1; // Just one approval needed
    }
  }
  // Note: getenv()'s second argument is $local_only, not a default value.
  $APPROVAL_RE = getenv("PAGE_APPROVAL_REGEXP") ?: "/tools\\/*/";
  if (preg_match($APPROVAL_RE, $page->getUrl(), $matches)) {
    return Approval::DEFAULT_APPROVAL_THRESH;
  }
  return 0;
}

function approvalIcon($name) {
  // Render one of BookStack's SVG icons when available. Unit tests run without
  // BookStack loaded, so icons are simply omitted there.
  if (!class_exists('\\BookStack\\Util\\SvgIcon')) {
    return "";
  }
  try {
    return (new \BookStack\Util\SvgIcon($name))->toHtml();
  } catch (Throwable $e) {
    return "";
  }
}

function bannerHTML($inner, $style) {
  return "<div style=\"{$style}\">{$inner}</div>";
}

/**
 * Work out the banner shown above a page's content: its inner HTML, its inline
 * style, and whether it's a "pending approval" notice (the red warning or the
 * blue "showing the approved revision" notice) rather than the small
 * "Approved" note. Returns null when there's nothing to say.
 */
function approvalBannerParts($state, $page_url, $displayed) {
  $approved = $state["approved_revision"] ?? null;
  $latest = $state["latest_revision"] ?? null;
  if ($approved === "all" || is_null($latest)) {
    return null;
  }
  $url = htmlspecialchars($page_url, ENT_QUOTES);
  $latest_url = htmlspecialchars("{$page_url}?latest=1", ENT_QUOTES);
  $num_approvals = count($state["approvals"][$latest] ?? []);
  $thresh = $state["thresh"] ?? 0;
  $count = "<a href=\"/approvals\">{$num_approvals} of {$thresh} approvals given</a>";
  $warning_style = "color:white; background-color:#D9381E; border-radius:3px; padding:10px 14px; margin-bottom:18px; font-weight:bold;";

  if ($displayed === "approved") {
    return [
      "inner" => "Showing <strong>revision #{$approved}</strong>, the most recent approved version of this page." .
        "<br>Revision #{$latest} is pending approval ({$count}). " .
        "<a href=\"{$latest_url}\">See the latest revision</a>.",
      "style" => "background-color:#EEF4FA; border:1px solid #C4D4E4; border-radius:3px; padding:10px 14px; margin-bottom:18px; font-size:0.9em;",
      "pending" => true,
    ];
  }

  if (is_null($approved)) {
    return [
      "inner" => "This revision (#{$latest}) is pending approval ({$count}).",
      "style" => $warning_style,
      "pending" => true,
    ];
  }

  if ($approved != $latest) {
    // The latest revision is being viewed, but an older one is approved.
    return [
      "inner" => "This revision (#{$latest}) is pending approval ({$count})." .
        "<br><a href=\"{$url}\">See revision #{$approved}</a> for the most recent approved content.",
      "style" => $warning_style,
      "pending" => true,
    ];
  }

  $when = $state["approval_timestamp"] ?? null;
  $label = $when ? "Approved " . date("M j, Y", (int) $when) : "Approved";
  return [
    "inner" => "<em><a href=\"/approvals\">{$label}</a></em>",
    "style" => "float:right; font-size:0.85em;",
    "pending" => false,
  ];
}

/** Styles letting the approval action menu sit legibly inside a banner. */
function approvalBannerStyles() {
  return "<style>"
    . ".ph-approval-pending-banner .ph-approval-actions { font-weight: normal; }"
    . ".ph-approval-pending-banner .ph-approval-actions .button {"
    . " color:inherit; border-color:currentColor; background-color:transparent; }"
    . ".ph-approval-pending-banner .ph-approval-actions .button:hover {"
    . " background-color:rgba(255,255,255,0.25); }"
    . "</style>";
}

/**
 * Build the notice shown above a page's content, describing the page's
 * approval state and linking to any other revision worth looking at.
 *
 * $displayed is the content actually being rendered: "approved" if the most
 * recent approved revision is shown, "latest" if the latest revision is shown.
 * When given, $actions (the approvers' action menu) is placed inside the
 * pending-approval banner rather than beside it. Returns an empty string when
 * there's nothing to say.
 */
function approvalBanner($state, $page_url, $displayed, $actions = "") {
  $parts = approvalBannerParts($state, $page_url, $displayed);
  if (is_null($parts)) {
    return "";
  }
  if ($parts["pending"] && $actions !== "") {
    return approvalBannerStyles()
      . "<div class=\"ph-approval-pending-banner\" style=\"{$parts["style"]}"
      . " display:flex; flex-wrap:wrap; gap:10px; align-items:center;"
      . " justify-content:space-between;\">"
      . "<div style=\"flex:1 1 260px; min-width:0;\">{$parts["inner"]}</div>"
      . "<div style=\"flex:none;\">{$actions}</div>"
      . "</div>";
  }
  return bannerHTML($parts["inner"], $parts["style"]);
}

/* ------------------------------------------------------------------
 * Approval actions (Approve / Approve All / Unapprove)
 * ------------------------------------------------------------------ */

function approvalActionUrl($page) {
  // book_slug isn't always stored on the page, so fall back to its book.
  $book_slug = $page->book_slug ?? ($page->book->slug ?? "");
  return "/approvals/" . rawurlencode($book_slug) . "/" . rawurlencode($page->slug);
}

/**
 * The comment text used to record an approval action. This matches the
 * existing comment-based approval format so that no data schema changes.
 */
function approvalActionComment($action, $rev) {
  if ($action === "approve") {
    return "Approve #" . (int) $rev;
  }
  if ($action === "approve_all") {
    return "Approve #forever";
  }
  return null;
}

function approvalCommentHtml($comment) {
  if (is_array($comment)) {
    return (string) ($comment["html"] ?? "");
  }
  return (string) ($comment->html ?? "");
}

function approvalCommentAuthor($comment) {
  if (is_array($comment)) {
    return (int) ($comment["author"] ?? ($comment["updated_by"] ?? 0));
  }
  return (int) ($comment->updated_by ?? 0);
}

/**
 * The approval comments by $user_id that apply to revision $rev, i.e. that
 * user's "Approve #<rev>" / "Reject #<rev>" comments plus any "forever"
 * comment, since a forever comment is what's approving every revision.
 *
 * Approval comments for other revisions and ordinary discussion comments are
 * never included.
 */
function approvalActionCommentsToDelete($comments, $user_id, $rev) {
  $user_id = (int) $user_id;
  $rev = (int) $rev;
  $out = [];
  foreach ($comments as $c) {
    $cmd = Approval::extractCommand(approvalCommentHtml($c));
    if (!$cmd || approvalCommentAuthor($c) !== $user_id) {
      continue;
    }
    if ($cmd["rev"] === "all" || (int) $cmd["rev"] === $rev) {
      $out[] = $c;
    }
  }
  return $out;
}

/**
 * Decide what to create and/or delete for a requested approval action.
 *
 * Approvals are stored as comments ("Approve #<rev>", "Approve #forever" or
 * "Reject #<rev>") authored by the approver; those are created by the action
 * menu on behalf of the approver. "Unapprove" only removes the approver's own
 * approval comments for the requested revision (plus an "Approve #forever"
 * comment, when that is what's approving it).
 */
function planApprovalAction($comments, $user_id, $action, $rev) {
  $user_id = (int) $user_id;
  if ($action === "unapprove") {
    return ["create" => null, "delete" => approvalActionCommentsToDelete($comments, $user_id, $rev)];
  }

  $mine = [];
  foreach ($comments as $c) {
    $cmd = Approval::extractCommand(approvalCommentHtml($c));
    if ($cmd && approvalCommentAuthor($c) === $user_id) {
      $mine[] = $c;
    }
  }

  $text = approvalActionComment($action, $rev);
  if (is_null($text)) {
    return ["create" => null, "delete" => []];
  }

  $wanted = Approval::extractCommand($text);
  foreach ($mine as $c) {
    $existing = Approval::extractCommand(approvalCommentHtml($c));
    if (is_null($existing) || $existing["action"] !== "approve") {
      continue;
    }
    if ($existing["rev"] === "all") {
      return ["create" => null, "delete" => []]; // Already approved forever
    }
    if ($existing["rev"] == $wanted["rev"]) {
      return ["create" => null, "delete" => []]; // Already approved this revision
    }
  }

  return ["create" => $text, "delete" => []];
}

/**
 * The revision of the page that the viewer is currently looking at: the most
 * recent approved revision when that's what's being displayed, otherwise the
 * page's latest revision.
 */
function approvalDisplayedRevision($state, $mode) {
  $approved = $state["approved_revision"] ?? null;
  if ($mode === "approved" && !is_null($approved) && $approved !== "all") {
    return (int) $approved;
  }
  return (int) ($state["latest_revision"] ?? 0);
}

/**
 * Build the drop-down action menu letting approvers approve, approve forever,
 * or remove their approvals for the given page.
 *
 * Approve/Approve All act on the page's latest revision (the one needing
 * approval); Unapprove acts on the revision being viewed ($unapprove_rev, which
 * defaults to the latest revision).
 */
function approvalActionsMenu($page, $state, $is_approver = null, $unapprove_rev = null) {
  if (is_null($is_approver)) {
    $is_approver = userIsApprover(currentUserId());
  }
  if (!$is_approver) {
    return "";
  }
  $rev = (int) ($state["latest_revision"] ?? 0);
  if ($rev <= 0) {
    return "";
  }
  $unapprove_rev = is_null($unapprove_rev) ? $rev : (int) $unapprove_rev;
  $url = htmlspecialchars(approvalActionUrl($page), ENT_QUOTES);
  $csrf = csrf_field();
  $items = [
    ["approve", "Approve", "Approve revision #{$rev} of this page", $rev],
    ["approve_all", "Approve All", "Approve all current and future revisions of this page", $rev],
    ["unapprove", "Unapprove", "Remove your approval of revision #{$unapprove_rev} (and any 'Approve #forever' comment)", $unapprove_rev],
  ];
  $menu = "";
  foreach ($items as [$action, $label, $title, $item_rev]) {
    $menu .= "<li><form method=\"POST\" action=\"{$url}\" style=\"margin:0;\">{$csrf}"
      . "<input type=\"hidden\" name=\"action\" value=\"{$action}\">"
      . "<input type=\"hidden\" name=\"rev\" value=\"{$item_rev}\">"
      . "<button type=\"submit\" role=\"menuitem\" class=\"text-item\" title=\"{$title}\">{$label}</button>"
      . "</form></li>";
  }
  return "<div component=\"dropdown\" class=\"dropdown-container ph-approval-actions\">"
    . "<button refs=\"dropdown@toggle\" type=\"button\" class=\"button outline\" aria-haspopup=\"true\" aria-expanded=\"false\">"
    . "Approval Actions " . approvalIcon("caret-down") . "</button>"
    . "<ul refs=\"dropdown@menu\" class=\"dropdown-menu\" role=\"menu\" aria-label=\"Approval actions\">"
    . $menu
    . "</ul></div>";
}

/* ------------------------------------------------------------------
 * Approver status banner and approvals overview
 * ------------------------------------------------------------------ */

function approverStatusBanner($pending, $helped) {
  $pending = (int) $pending;
  $helped = (int) $helped;
  $pending_text = $pending === 1 ? "1 page needs approval" : "{$pending} pages need approval";
  $helped_text = $helped === 1 ? "you've helped approve 1 page" : "you've helped approve {$helped} pages";
  return "<div class=\"ph-approver-banner print-hidden flex-container-row wrap items-center justify-space-between gap-m px-l py-s\""
    . " style=\"background-color:var(--color-primary-light); border-bottom:1px solid var(--color-primary); font-size:0.9em;\">"
    . "<span>" . approvalIcon("check-circle") . " You are a <strong>Wiki Approver</strong> &mdash; {$pending_text}, and {$helped_text}.</span>"
    . "<div class=\"flex-container-row items-center gap-m\">"
    . "<a href=\"/approvals\" class=\"button outline small my-none\">Review approvals &raquo;</a>"
    // Dismissal is remembered in localStorage by approvals_banner.blade.php.
    . "<button type=\"button\" class=\"ph-approver-banner-dismiss\" title=\"Hide this banner for 14 days\""
    . " aria-label=\"Hide approver banner for 14 days\">" . approvalIcon("close") . "</button>"
    . "</div>"
    . "</div>";
}

/**
 * Summarize the approval state of every enrolled page from preloaded data.
 *
 * $pages: list of pages, each [id, name, url, book, chapter, thresh, created_by,
 *         updated_by, tags]. Only enrolled pages (thresh > 0) should be passed.
 * $revisions: page id => list of [id, revision_number, created_by] ordered by id.
 * $comments: page id => list of [html, author, timestamp] from approvers.
 * $approvers: user id => true for everyone with the Wiki Approver role.
 *
 * Returns [pending_count, helped (user id => # pages they approved), rows]. Rows
 * describe each page needing approval; they're used to render the /approvals page.
 */
function approvalOverviewFromData($pages, $revisions, $comments, $approvers) {
  $rows = [];
  $helped = [];
  $approved = [];
  $pending_count = 0;

  foreach ($pages as $p) {
    $pid = (int) $p["id"];
    $thresh = (int) ($p["thresh"] ?? 0);
    if ($thresh <= 0) {
      continue;
    }

    $latest = null;
    $rev_id_by_num = [];
    $creators = [];
    foreach ($revisions[$pid] ?? [] as $rev) {
      if (is_null($latest) || $rev["id"] >= $latest["id"]) {
        $latest = $rev;
      }
      $rev_id_by_num[(int) $rev["revision_number"]] = $rev["id"];
      if (!empty($rev["created_by"])) {
        $creators[(int) $rev["created_by"]] = true;
      }
    }
    if (is_null($latest)) {
      continue; // A page with no revisions has nothing to approve
    }
    if (!empty($p["created_by"])) {
      $creators[(int) $p["created_by"]] = true;
    }
    if (!empty($p["updated_by"])) {
      $creators[(int) $p["updated_by"]] = true;
    }

    $page_comments = $comments[$pid] ?? [];
    $state = Approval::resolveState($page_comments, $approvers, $thresh);

    // Approvers who have given an approval on this page (any revision), used to
    // group pages they've previously approved, to count their help and to build
    // each approver's "Past Approvals" list. Each entry records the highest
    // revision that approver approved ("all" for `Approve #forever`) and when.
    $page_approvers = [];
    foreach ($page_comments as $c) {
      $cmd = Approval::extractCommand($c["html"] ?? "");
      if (is_null($cmd) || $cmd["action"] !== "approve") {
        continue;
      }
      $author = (int) ($c["author"] ?? 0);
      if (!array_key_exists($author, $approvers)) {
        continue;
      }
      $entry = $page_approvers[$author] ?? ["rev" => null, "timestamp" => null];
      if ($cmd["rev"] === "all") {
        $entry["rev"] = "all";
      } elseif ($entry["rev"] !== "all") {
        $rev_num = (int) $cmd["rev"];
        if (is_null($entry["rev"]) || $rev_num > $entry["rev"]) {
          $entry["rev"] = $rev_num;
        }
      }
      $timestamp = $c["timestamp"] ?? null;
      if (!is_null($timestamp) && (is_null($entry["timestamp"]) || $timestamp > $entry["timestamp"])) {
        $entry["timestamp"] = $timestamp;
      }
      $page_approvers[$author] = $entry;
    }

    $approved_rev = $state["approved_revision"];
    $latest_num = (int) $latest["revision_number"];
    $needs_approval = !($approved_rev === "all" || (is_null($approved_rev) === false && (int) $approved_rev === $latest_num));

    foreach ($page_approvers as $author => $entry) {
      $helped[$author] = ($helped[$author] ?? 0) + 1;
      $approved[$author][] = [
        "page_id" => $pid,
        "name" => $p["name"] ?? "",
        "url" => $p["url"] ?? "",
        "book" => $p["book"] ?? "",
        "chapter" => $p["chapter"] ?? "",
        "tags" => $p["tags"] ?? [],
        "thresh" => $thresh,
        "latest_rev" => $latest_num,
        "my_rev" => $entry["rev"],
        "my_timestamp" => $entry["timestamp"],
        "needs_approval" => $needs_approval,
      ];
    }

    if (!$needs_approval) {
      continue; // Nothing needs approval on this page
    }

    $pending_count++;
    $given = count($state["approvals"][$latest_num] ?? []);
    $rows[] = [
      "page_id" => $pid,
      "name" => $p["name"] ?? "",
      "url" => $p["url"] ?? "",
      "book" => $p["book"] ?? "",
      "chapter" => $p["chapter"] ?? "",
      "tags" => $p["tags"] ?? [],
      "thresh" => $thresh,
      "latest_rev" => $latest_num,
      "approved_rev" => is_null($approved_rev) ? null : (int) $approved_rev,
      "approved_id" => is_null($approved_rev) ? null : ($rev_id_by_num[(int) $approved_rev] ?? null),
      "given" => $given,
      "needed" => max(0, $thresh - $given),
      "creator_ids" => array_keys($creators),
      "approver_ids" => array_keys($page_approvers),
    ];
  }

  return [
    "pending_count" => $pending_count,
    "helped" => $helped,
    "rows" => $rows,
    // user id => pages that approver has approved (any revision), including
    // pages that are now fully approved and so aren't in `rows`.
    "approved" => $approved,
  ];
}

/**
 * Split rows needing approval into pages the given user has helped create,
 * edit, or approve ("mine") and everything else, each group sorted by
 * book, chapter and page name.
 */
function arrangeApprovalRows($rows, $user_id) {
  $user_id = (int) $user_id;
  $mine = [];
  $others = [];
  foreach ($rows as $row) {
    $involved = array_merge($row["creator_ids"] ?? [], $row["approver_ids"] ?? []);
    if ($user_id > 0 && in_array($user_id, array_map('intval', $involved), true)) {
      $mine[] = $row;
    } else {
      $others[] = $row;
    }
  }
  return ["mine" => sortApprovalRows($mine), "others" => sortApprovalRows($others)];
}

/** Sort approval rows by book, chapter and page name. */
function sortApprovalRows($rows) {
  usort($rows, function ($a, $b) {
    return strcasecmp($a["book"] ?? "", $b["book"] ?? "")
      ?: strcasecmp($a["chapter"] ?? "", $b["chapter"] ?? "")
      ?: strcasecmp($a["name"] ?? "", $b["name"] ?? "")
      ?: ($a["page_id"] ?? 0) <=> ($b["page_id"] ?? 0);
  });
  return $rows;
}

function computeApprovalOverview() {
  $approvers = getApproverIDs();
  $pages = [];
  foreach (Page::query()->with(['tags', 'book', 'chapter'])->get()->all() as $page) {
    if (!$page->slug) {
      continue; // Skip book headers
    }
    $thresh = approvalThresh($page);
    if ($thresh <= 0) {
      continue;
    }
    $tags = [];
    foreach ($page->tags as $tag) {
      $tags[] = ["name" => $tag->name, "value" => $tag->value];
    }
    $pages[(int) $page->id] = [
      "id" => (int) $page->id,
      "name" => $page->name,
      "url" => $page->getUrl(),
      "book" => $page->book->name ?? "",
      "chapter" => $page->chapter->name ?? "",
      "thresh" => $thresh,
      "created_by" => (int) ($page->created_by ?? 0),
      "updated_by" => (int) ($page->updated_by ?? 0),
      "tags" => $tags,
    ];
  }
  if (empty($pages)) {
    return ["pending_count" => 0, "helped" => [], "rows" => []];
  }

  $page_ids = array_keys($pages);
  $revisions = [];
  foreach (PageRevision::query()
    ->select(['id', 'page_id', 'revision_number', 'created_by'])
    ->whereIn('page_id', $page_ids)
    ->orderBy('id')
    ->get()
    ->all() as $rev) {
    $revisions[(int) $rev->page_id][] = [
      "id" => (int) $rev->id,
      "revision_number" => (int) $rev->revision_number,
      "created_by" => $rev->created_by,
    ];
  }

  $comments = [];
  $approver_ids = array_keys($approvers);
  if (!empty($approver_ids)) {
    foreach (Comment::query()
      ->where('commentable_type', 'page')
      ->whereIn('commentable_id', $page_ids)
      ->whereIn('updated_by', $approver_ids)
      ->orderBy('created_at')
      ->get()
      ->all() as $c) {
      $comments[(int) $c->commentable_id][] = [
        "html" => $c->html,
        "author" => (int) $c->updated_by,
        "timestamp" => $c->updated_at ? $c->updated_at->timestamp : null,
      ];
    }
  }

  return approvalOverviewFromData(array_values($pages), $revisions, $comments, $approvers);
}

function loadApprovalOverview($refresh = false) {
  if ($refresh) {
    Cache::forget(APPROVAL_OVERVIEW_CACHE_KEY);
  }
  try {
    return Cache::remember(APPROVAL_OVERVIEW_CACHE_KEY, APPROVAL_OVERVIEW_CACHE_TTL, function () {
      return computeApprovalOverview();
    });
  } catch (Throwable $e) {
    Log::info("loadApprovalOverview failed: " . $e->getMessage());
    return computeApprovalOverview();
  }
}

/**
 * Counts shown in the persistent approver banner. Returns null for people who
 * are not wiki approvers.
 */
function approverStats($user_id) {
  $user_id = (int) $user_id;
  if (!userIsApprover($user_id)) {
    return null;
  }
  $overview = loadApprovalOverview();
  return [
    "pending" => (int) ($overview["pending_count"] ?? 0),
    "helped" => (int) ($overview["helped"][$user_id] ?? 0),
  ];
}

/**
 * Navbar link to the approvals overview, next to Shelves/Books/Settings.
 * Returns an empty string for anyone who isn't a wiki approver, and for
 * guests (who have no user id).
 */
function approvalsNavLink($is_approver = null) {
  if (is_null($is_approver)) {
    $is_approver = userIsApprover(currentUserId());
  }
  if (!$is_approver) {
    return "";
  }
  return "<a href=\"/approvals\" class=\"ph-approvals-nav-link\">"
    . approvalIcon("check-circle")
    . "Approvals</a>";
}

function approvalPageHeader($page, $state, $mode) {
  $menu = approvalActionsMenu($page, $state, null, approvalDisplayedRevision($state, $mode));
  // The menu is passed to the banner so it can be rendered inside a
  // pending-approval notice; it's only placed beside the small "Approved" note.
  $banner = approvalBanner($state, $page->getUrl(), $mode, $menu);
  if ($menu === "") {
    return $banner;
  }
  $parts = approvalBannerParts($state, $page->getUrl(), $mode);
  if ($parts && $parts["pending"]) {
    return $banner;
  }
  $left = $banner === "" ? "" : "<div style=\"flex:1 1 360px; min-width:0;\">{$banner}</div>";
  return "<div style=\"display:flex; flex-wrap:wrap; gap:12px; align-items:flex-start; justify-content:space-between;\">"
    . $left
    . "<div style=\"flex:none; margin-inline-start:auto;\">{$menu}</div>"
    . "</div>";
}

/**
 * Swap in the most recent approved revision's content (if there is one) for the
 * standard page view, alongside a banner pointing at the latest revision.
 */
function approvalPageContent($html, $page) {
  static $rendering = false;
  if ($rendering) {
    return null;
  }
  $req = request();
  if (!$req || !$req->isMethod('GET')) {
    return null;
  }
  // Only the standard page view is affected; revision, edit, draft and export
  // views are left to BookStack.
  if (!preg_match('#^books/[^/]+/page/[^/]+$#', trim($req->getPathInfo(), '/'))) {
    return null;
  }
  $thresh = approvalThresh($page);
  if ($thresh <= 0) {
    return null;
  }

  $state = Approval::getPageState($page, 0, $thresh);
  $mode = Approval::displayMode($state, $req->has('latest'));
  $content = null;
  if ($mode === "approved") {
    $revision = $page->revisions()->where('id', $state['approved_id'])->get()->first();
    if ($revision) {
      $rendering = true;
      try {
        $approved_page = clone $page;
        $approved_page->html = $revision->html;
        $content = (new PageContent($approved_page))->render();
      } finally {
        $rendering = false;
      }
    }
  }
  if (is_null($content)) {
    $content = $html;
    $mode = "latest";
  }
  return approvalPageHeader($page, $state, $mode) . $content;
}

// Show the most recent approved revision of a page by default, with a banner
// linking to the latest revision when unapproved changes are pending.
Theme::listen(ThemeEvents::PAGE_CONTENT_POST_RENDER, function ($html, $page) {
  try {
    return approvalPageContent($html, $page);
  } catch (Throwable $e) {
    Log::info("approvalPageContent failed: " . $e->getMessage());
    return null;
  }
});

// Keep approver counts and the /approvals listing fresh when pages or comments
// change outside of the approval action menu (hand-written approval comments,
// page edits, revisions restored, pages deleted, ...).
Theme::listen(ThemeEvents::ACTIVITY_LOGGED, function ($type, $detail) {
  $refresh_types = [
    \BookStack\Activity\ActivityType::PAGE_CREATE,
    \BookStack\Activity\ActivityType::PAGE_UPDATE,
    \BookStack\Activity\ActivityType::PAGE_DELETE,
    \BookStack\Activity\ActivityType::PAGE_RESTORE,
    \BookStack\Activity\ActivityType::REVISION_RESTORE,
    \BookStack\Activity\ActivityType::REVISION_DELETE,
    \BookStack\Activity\ActivityType::COMMENT_CREATE,
    \BookStack\Activity\ActivityType::COMMENT_UPDATE,
    \BookStack\Activity\ActivityType::COMMENT_DELETE,
    \BookStack\Activity\ActivityType::COMMENTED_ON,
    \BookStack\Activity\ActivityType::CHAPTER_DELETE,
    \BookStack\Activity\ActivityType::BOOK_DELETE,
  ];
  if (in_array($type, $refresh_types, true)) {
    Cache::forget(APPROVAL_OVERVIEW_CACHE_KEY);
  }
});

// Add the approver status banner to the top of every page, and a "Hide approval
// comments" toggle to the comments section of pages.
Theme::listen(ThemeEvents::THEME_REGISTER_VIEWS, function (ThemeViews $themeViews) {
  $themeViews->renderAfter('layouts.parts.header', 'approvals_banner');
  // Approvals link in the "Shelves / Books / Settings" row of the navbar
  $themeViews->renderAfter('layouts.parts.header-links', 'approvals_nav_link');
  $themeViews->renderBefore('comments.comments', 'approvals_comments_toggle');
});

Theme::listen(ThemeEvents::ROUTES_REGISTER_WEB, function (Router $router) {
  Log::info("Prefetching approver IDs");
  getApproverIDs();
  Log::info("Registering Protohaven custom routes");

  $router->get('/approvals/{book_slug}/{page_slug}/{rev_id}', function ($book_slug, $page_slug, $rev_id) {
    $pq = new PageQueries();
    $page = $pq->findVisibleBySlugsOrFail($book_slug, $page_slug);
    $thresh = approvalThresh($page);
    if ($thresh > 0) {
      Log::info($page->id);
      echo json_encode(Approval::getPageState($page, (int)$rev_id, $thresh));
    } else {
      echo json_encode(["ignore" => true]);
    }
  });

  $router->get('/approvals', function () {
    $user_id = currentUserId();
    $overview = loadApprovalOverview();
    $groups = arrangeApprovalRows($overview["rows"], $user_id);
    $past = sortApprovalRows($overview["approved"][$user_id] ?? []);
    $filter_tags = [];
    foreach (array_merge($overview["rows"], $past) as $row) {
      foreach ($row["tags"] as $tag) {
        $filter_tags["{$tag['name']}={$tag['value']}"] = true;
      }
    }
    ksort($filter_tags);
    return view('approvals', [
      "groups" => $groups,
      "past" => $past,
      "signed_in" => $user_id > 0,
      "pending_count" => $overview["pending_count"],
      "filter_tags" => array_keys($filter_tags),
    ]);
  });
});

// Handle the Approve / Approve All / Unapprove buttons, creating or deleting
// approval comments on behalf of the logged-in approver.
Theme::listen(ThemeEvents::ROUTES_REGISTER_WEB_AUTH, function (Router $router) {
  $router->post('/approvals/{book_slug}/{page_slug}', function ($book_slug, $page_slug, Request $request) {
    $pq = new PageQueries();
    $page = $pq->findVisibleBySlugsOrFail($book_slug, $page_slug);
    if ($page->draft) {
      return response("Draft pages cannot be approved", 404);
    }
    if (approvalThresh($page) <= 0) {
      return response("This page is not enrolled in the approval process", 404);
    }
    $user = user();
    if (!userIsApprover($user->id)) {
      return response("Only wiki approvers may change approvals", 403);
    }

    $rev = (int) $request->input('rev', 0);
    if ($rev > 0) {
      $known = $page->revisions()->where('revision_number', $rev)->get()->first();
      if (!$known) {
        $rev = 0;
      }
    }
    if ($rev <= 0) {
      $latest = $page->currentRevision()->get()->first();
      $rev = $latest ? (int) $latest->revision_number : 0;
    }

    $action = (string) $request->input('action', '');
    $comments = $page->comments()->get()->all();
    $plan = planApprovalAction($comments, $user->id, $action, $rev);

    $created = is_null($plan["create"]) ? null : $plan["create"];
    $deleted = 0;
    $repo = app()->make(CommentRepo::class);
    if ($created !== null) {
      $repo->create($page, "<p>" . htmlspecialchars($created, ENT_QUOTES) . "</p>", null, '');
    }
    foreach ($plan["delete"] as $comment) {
      $repo->delete($comment);
      $deleted++;
    }

    Cache::forget(APPROVAL_OVERVIEW_CACHE_KEY);

    if ($created !== null) {
      session()->flash('success', "Recorded approval comment \"{$created}\"");
    } else if ($deleted > 0) {
      session()->flash('success', "Removed {$deleted} approval comment" . ($deleted === 1 ? "" : "s"));
    } else if ($action === "unapprove") {
      session()->flash('warning', "You have no approval comments for revision #{$rev} to remove");
    } else {
      session()->flash('warning', "No approval changes were needed");
    }

    $redirect = $page->getUrl();
    if (in_array($action, ["approve", "approve_all"], true)) {
      $redirect .= '?latest=1';
    }
    return redirect($redirect);
  });
});

?>
