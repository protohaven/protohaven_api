<?php
use BookStack\Entities\Queries\PageQueries;
use BookStack\Entities\Models\Page;
use BookStack\Entities\Tools\PageContent;
use BookStack\Theming\ThemeEvents;
use BookStack\Facades\Theme;
use Illuminate\Routing\Router;
use BookStack\Users\Models\Role;
use Illuminate\Support\Facades\Log;
use BookStack\Util\CspService;

$approvers = array();
function getApproverIDs() {
  global $approvers;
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

function bannerHTML($inner, $style) {
  return "<div style=\"{$style}\">{$inner}</div>";
}

/**
 * Build the notice shown above a page's content, describing the page's
 * approval state and linking to any other revision worth looking at.
 *
 * $displayed is the content actually being rendered: "approved" if the most
 * recent approved revision is shown, "latest" if the latest revision is shown.
 * Returns an empty string when there's nothing to say.
 */
function approvalBanner($state, $page_url, $displayed) {
  $approved = $state["approved_revision"] ?? null;
  $latest = $state["latest_revision"] ?? null;
  if ($approved === "all" || is_null($latest)) {
    return "";
  }
  $url = htmlspecialchars($page_url, ENT_QUOTES);
  $latest_url = htmlspecialchars("{$page_url}?latest=1", ENT_QUOTES);
  $num_approvals = count($state["approvals"][$latest] ?? []);
  $thresh = $state["thresh"] ?? 0;
  $count = "<a href=\"/approvals\">{$num_approvals} of {$thresh} approvals given</a>";
  $warning_style = "color:white; background-color:#D9381E; border-radius:3px; padding:10px 14px; margin-bottom:18px; font-weight:bold;";

  if ($displayed === "approved") {
    return bannerHTML(
      "Showing <strong>revision #{$approved}</strong>, the most recent approved version of this page. " .
        "Revision #{$latest} is pending approval ({$count}). " .
        "<a href=\"{$latest_url}\">See the latest revision</a>.",
      "background-color:#EEF4FA; border:1px solid #C4D4E4; border-radius:3px; padding:10px 14px; margin-bottom:18px; font-size:0.9em;"
    );
  }

  if (is_null($approved)) {
    return bannerHTML(
      "This revision (#{$latest}) is pending approval ({$count}).",
      $warning_style
    );
  }

  if ($approved != $latest) {
    // The latest revision is being viewed, but an older one is approved.
    return bannerHTML(
      "This revision (#{$latest}) is pending approval ({$count}). " .
        "<a href=\"{$url}\">See revision #{$approved}</a> for the most recent approved content.",
      $warning_style
    );
  }

  $when = $state["approval_timestamp"] ?? null;
  $label = $when ? "Approved " . date("M j, Y", (int) $when) : "Approved";
  return bannerHTML(
    "<em><a href=\"/approvals\">{$label}</a></em>",
    "float:right; font-size:0.85em;"
  );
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
  return approvalBanner($state, $page->getUrl(), $mode) . $content;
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
    $nonce = app()->make(CspService::class)->getNonce();
    $items = [];
    $uniqueTags = [];
    foreach (Page::select('*')->get()->all() as $page) {
      if (!$page->slug) continue; // Skip book headers

      $thresh = approvalThresh($page);
      if ($thresh <= 0) continue;

      $state = Approval::getPageState($page, 0, $thresh);
      if ($state['current_revision'] == $state['approved_revision'] || $state['approved_revision'] == "all") continue;

      $needed = $state['thresh'] - count($state['approvals'][$state['current_revision']] ?? []);
      $chapname = $page->chapter()->first()->name ?? '';
      $book = $page->book()->first();
      $items[] = [
        $book,
        $chapname,
        $page,
        $needed,
        $state['approved_revision'],
        $state['approved_id'] ?? null,
        $state['current_revision'],
      ];

      foreach ($page->tags as $tag) {
          $uniqueTags["{$tag->name}=" . strtoupper($tag->value)] = true;
      }
    }
    ?>
    <!DOCTYPE html>
    <html>
      <head>
      </head>
      <body>
    <h2>Page approvals process:</h2>
    <p>The following pages need approvals; until they are approved, visitors see the last approved revision with a link to the newest one. Approvals may be given by anyone with the "Wiki Approver" role.</p>
    <p>To approve e.g. revision 3, comment "Approve #3" in the page comments. Approvers can also comment "Reject #3" to reset approvals.</p>
    <p>Pages show their most recent approved revision by default; use the "See the latest revision" link on a page (or append <code>?latest=1</code> to its URL) to view and comment on unapproved changes.</p>
    <p>To exclude permanently: "Approve #forever".</p>
    <p>Only books/pages matching $PAGE_APPROVAL_REGEXP are enrolled; see <a href="https://github.com/protohaven/server_config/" target="_blank">server_config</a> for details.</p>
    <hr/>
    <h2>Pages requiring approval:</h2>
    <select id="approval_tags">
        <option value="">Filter...</option>
        <?php foreach(array_keys($uniqueTags) as $tagPair): ?>
            <option value="<?= htmlentities($tagPair) ?>"><?= htmlentities($tagPair) ?></option>
        <?php endforeach; ?>
    </select>
    <?php foreach ($items as [$book, $chapname, $page, $needed, $ar, $approved_id, $cur_rev]): ?>
    <div class="item" style="padding:14px;margin:14px;border:1px grey solid;border-radius:3px;"
        <?php foreach($page->tags as $tag): ?>
        data-tag-<?= $tag->name ?>="<?= strtoupper($tag->value) ?>"
        <?php endforeach; ?>>
        <p><strong>
            <a href="<?= $page->getUrl() ?>?latest=1" target="blank">
                <?= "$book->name / $chapname / $page->name (#$page->id) rev $cur_rev" ?>
            </a>
        </strong></p>
        <ul>
            <?php foreach($page->tags as $tag): ?>
            <li><?= "{$tag->name} = {$tag->value}" ?></li>
            <?php endforeach; ?>
        </ul>
        <p>Approvals needed: <?= $needed ?></p>
        <?php if($ar): ?>
        <p>Last approved: <a href="<?= $approved_id ? "{$page->getUrl()}/revisions/$approved_id" : $page->getUrl() ?>" target="blank">rev <?= $ar ?></a></p>
        <?php endif; ?>
    </div>
    <?php endforeach; ?>
    </body>
    <script nonce="<?= $nonce ?>">
      document.getElementById('approval_tags').addEventListener('change', (e) => {
        let nv = e.target.value ? e.target.value.split('=') : [null, null];
        document.querySelectorAll(".item").forEach(el => {
          el.style.display = nv[0] === null ? 'block' : 'none';
        });
        document.querySelectorAll(`[data-tag-${nv[0]}="${nv[1]}"]`).forEach(el => {
          el.style.display = 'block';
        });
      });
    </script>
    </html>
<?php });

});

?>
