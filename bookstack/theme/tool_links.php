<?php
use BookStack\Entities\Queries\PageQueries;
use BookStack\Entities\Models\Book;
use BookStack\Entities\Models\Page;
use BookStack\Theming\ThemeEvents;
use BookStack\Facades\Theme;
use Illuminate\Routing\Router;
use BookStack\Users\Models\Role;
use BookStack\Activity\Models\Comment;
use BookStack\Activity\Models\Tag;
use BookStack\Entities\Models\PageRevision;
use Illuminate\Support\Facades\Log;
use Illuminate\Http\Request;

function getPageCategory($page) {
  $CLEARANCE_BOOKS = explode(',', getenv('PH_TOOL_LINK_CLEARANCE_BOOKS') ?: "clearances");
  $TOOL_TUTORIAL_BOOKS = explode(',', getenv('PH_TOOL_LINK_TUTORIAL_BOOKS') ?: "tool-guides");
  $book_slug = $page['book']['slug'];
  if (in_array($book_slug, $CLEARANCE_BOOKS)) {
    return "clearance";
  } elseif (in_array($book_slug, $TOOL_TUTORIAL_BOOKS)) {
    return "tool_tutorial";
  } else {
    return "other";
  }
}

function getPageURLsWithToolCode($tool_code) {
  $tags = Tag::where('name', 'tool_code')
    # Note that this variable binding use of whereRaw prevents
    # sql injection - see https://stackoverflow.com/a/78014344
    ->whereRaw('LOWER(value) = ?', [trim(strtolower($tool_code))])
    ->with('entity')
    ->with('entity.book')
    ->get();
  $result = array();
  foreach ($tags as $tag) {
    // Log::info($tag);
    $page = $tag->entity ?? null;
    if ($page instanceof \BookStack\Entities\Models\Page) {
      $result[getPageCategory($page)] = $page->getUrl();
    }
  }
  return $result;
}

function clearance_not_found_url() {
    return getenv("PH_TOOL_LINK_CLEARANCE_NOT_FOUND_URL") ?: "/books/clearances/page/missing-clearance-page";
}

function tutorial_not_found_url() {
    return getenv("PH_TOOL_LINK_TUTORIAL_NOT_FOUND_URL") ?: "/books/tool-guides/page/tool-guide-missing";
}

/**
 * Collect recent revisions and approvals for pages tagged with a tool_code in
 * the clearance/tool tutorial books, for use in instructor digests.
 */
function getToolDocChanges($back_days) {
  $back_days = max(1, intval($back_days));
  $since = date('Y-m-d H:i:s', time() - $back_days * 86400);
  $user_info = bookstackUserInfoMap();

  $tags = Tag::where('name', 'tool_code')
    ->whereNotNull('value')
    ->with('entity')
    ->with('entity.book')
    ->get();
  $pages = array();
  foreach ($tags as $tag) {
    $page = $tag->entity ?? null;
    if (!($page instanceof \BookStack\Entities\Models\Page)) {
      continue;
    }
    $kind = getPageCategory($page);
    if ($kind === "other") {
      continue;
    }
    $pid = (int) $page->id;
    if (!isset($pages[$pid])) {
      $pages[$pid] = array(
        "page_id" => $pid,
        "name" => $page->name,
        "url" => $page->getUrl(),
        "kind" => $kind,
        "tool_codes" => array(),
        "revisions" => array(),
        "approvals" => array(),
      );
    }
    $code = strtoupper(trim($tag["value"]));
    if ($code !== "" && !in_array($code, $pages[$pid]["tool_codes"], true)) {
      $pages[$pid]["tool_codes"][] = $code;
    }
  }
  if (empty($pages)) {
    return array("changes" => array());
  }
  $page_ids = array_keys($pages);

  foreach (PageRevision::query()
    ->whereIn('page_id', $page_ids)
    ->where('created_at', '>=', $since)
    ->orderBy('created_at')
    ->get()->all() as $rev) {
    $pid = (int) $rev->page_id;
    if (!isset($pages[$pid])) {
      continue;
    }
    $author_id = (int) ($rev->created_by ?? 0);
    $author = $user_info[$author_id] ?? array("name" => "", "neon_id" => null);
    $pages[$pid]["revisions"][] = array(
      "revision" => (int) $rev->revision_number,
      "author" => $author["name"],
      "author_neon_id" => $author["neon_id"],
      "timestamp" => bookstackModelTimestamp($rev),
    );
  }

  $approver_ids = array_keys(getApproverIDs());
  if (!empty($approver_ids)) {
    foreach (Comment::query()
      ->where('commentable_type', 'page')
      ->whereIn('commentable_id', $page_ids)
      ->whereIn('updated_by', $approver_ids)
      ->where('updated_at', '>=', $since)
      ->orderBy('updated_at')
      ->get()->all() as $c) {
      $cmd = Approval::extractCommand($c->html);
      if (is_null($cmd) || $cmd["action"] !== "approve") {
        continue;
      }
      $pid = (int) $c->commentable_id;
      if (!isset($pages[$pid])) {
        continue;
      }
      $approver_id = (int) $c->updated_by;
      $approver = $user_info[$approver_id] ?? array("name" => "", "neon_id" => null);
      $pages[$pid]["approvals"][] = array(
        "revision" => $cmd["rev"],
        "approver" => $approver["name"],
        "approver_neon_id" => $approver["neon_id"],
        "timestamp" => bookstackModelTimestamp($c),
      );
    }
  }

  $changes = array_values(array_filter($pages, function ($page) {
    return !empty($page["revisions"]) || !empty($page["approvals"]);
  }));
  return array("changes" => $changes);
}

Theme::listen(ThemeEvents::ROUTES_REGISTER_WEB, function (Router $router) {

  $router->get('/tool_clearance/{tool_code}', function ($tool_code) {
    $urls = getPageURLsWithToolCode($tool_code);
    return redirect($urls['clearance'] ?? clearance_not_found_url());
  });

  $router->get('/tool_tutorial/{tool_code}', function ($tool_code) {
    $urls = getPageURLsWithToolCode($tool_code);
    return redirect($urls['tool_tutorial'] ?? tutorial_not_found_url());
  });

  $router->get('/class_docs_report', function() {
    $neon_ids = approvalNeonIDMap();
    $tags = Tag::where('name', 'class_name')
      ->whereNotNull('value')
      ->with('entity')
      ->with('entity.book')
      ->get();
    $result = array();
    foreach ($tags as $tag) {
      $page = $tag->entity ?? null;
      if ($page instanceof \BookStack\Entities\Models\Page) {
        $name = trim($tag["value"]);
        $state = Approval::getPageState($page, 0, Approval::DEFAULT_APPROVAL_THRESH);
        $result[$name][getPageCategory($page)][] = approvalStateWithNeonApprovers($state, $neon_ids);
      }
    }
    echo json_encode($result);
  });

  $router->get('/tool_docs_changes', function() {
    $back_days = isset($_GET['back_days']) ? intval($_GET['back_days']) : 7;
    echo json_encode(getToolDocChanges($back_days));
  });

  $router->get('/tool_docs_report', function() {
    $neon_ids = approvalNeonIDMap();
    $tags = Tag::where('name', 'tool_code')
      ->whereNotNull('value')
      ->with('entity')
      ->with('entity.book')
      ->get();
    $result = array();
    $approval_result = array();
    foreach ($tags as $tag) {
      $page = $tag->entity ?? null;
      if ($page instanceof \BookStack\Entities\Models\Page) {
        $code = strtoupper($tag["value"]);
        $state = Approval::getPageState($page, 0, Approval::DEFAULT_APPROVAL_THRESH);
        $result[$code][getPageCategory($page)][] = approvalStateWithNeonApprovers($state, $neon_ids);
      }
    }
    echo json_encode([
      "by_code" => $result,
      "clearance_not_found_url" => clearance_not_found_url(),
      "tutorial_not_found_url" => tutorial_not_found_url()
    ]);
  });
});

?>
