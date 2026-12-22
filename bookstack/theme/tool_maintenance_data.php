<?php
use BookStack\Entities\Models\Book;
use BookStack\Theming\ThemeEvents;
use BookStack\Facades\Theme;
use Illuminate\Routing\Router;
use Illuminate\Http\Request;

function loadToolData($page) {
  $TOOL_TAGS = ["maint_task", "maint_freq_days", "maint_asana_section", "maint_ref", "maint_level"];
  $tags = $page->tags()->get()->all();
  $result = [];
  $toolCodes = [];
  foreach ($tags as $t) {
    if ($t['name'] === "tool_code") {
      // A page can cover several tools; each is stored as its own tag.
      $code = trim((string) $t['value']);
      if ($code !== "" && !in_array($code, $toolCodes, true)) {
        $toolCodes[] = $code;
      }
      continue;
    }
    if (in_array($t['name'], $TOOL_TAGS)) {
      $result[$t['name']] = $t['value'];
    }
  }
  if ($toolCodes) {
    $result['tool_codes'] = $toolCodes;
    $result['tool_code'] = $toolCodes[0];  // Backwards compatibility
  }
  return $result;
}

Theme::listen(ThemeEvents::ROUTES_REGISTER_WEB, function (Router $router) {
  $router->get('/maintenance_data/{book_slug}', function ($book_slug, Request $request) {
    $book = Book::where('slug', $book_slug)->get()->first();
    if (!$book) {
      return response("Book with slug $book_slug not found", 404);
    }
    $result = [];
    $thresh = (int) $request->input('approval_threshold', Approval::DEFAULT_APPROVAL_THRESH);
    foreach ($book->pages()->get()->all() as $page) {
      $td = loadToolData($page);
      if ($td) {
        $td['book_slug'] = $book->slug;
        $td['page_slug'] = $page->slug;
        $td['approval_state'] = Approval::getPageState($page, 0, $thresh);
        $result[] = $td;
      }
    }
    return json_encode($result);
  });
});
?>
