<?php
function testToolTagsAPIURL() {
  $old = getenv('PH_API_URL');
  putenv('PH_API_URL=https://api.example.test/');
  assert_equal(
    toolTagsAPIURL('/wiki/tool_codes'),
    'https://api.example.test/wiki/tool_codes',
    "API URL joins configured base with path"
  );
  putenv('PH_API_URL');
  assert_equal(
    toolTagsAPIURL('wiki/tool_codes'),
    'http://protohaven_api_flask:5000/wiki/tool_codes',
    "API URL falls back to the compose service name"
  );
  if ($old !== false) {
    putenv('PH_API_URL=' . $old);
  }
}

function testToolTagsStateFromTags() {
  $tags = [
    ["name" => "maint_task", "value" => "Clean filters"],
    ["name" => "maint_level", "value" => "tech_ready"],
    ["name" => "maint_freq_days", "value" => "30"],
    ["name" => "maint_ref", "value" => "abc123"],
    ["name" => "maint_asana_section", "value" => "Woodshop"],
    ["name" => "tool_code", "value" => "LS1"],
    ["name" => "tool_code", "value" => "ls1"],
    ["name" => "tool_code", "value" => "BND"],
    ["name" => "class_name", "value" => "Wood 101"],
  ];
  $state = toolTagsStateFromTags($tags);
  assert_equal($state["maint_task"], "Clean filters", "maint_task read");
  assert_equal($state["maint_level"], "tech_ready", "maint_level read");
  assert_equal($state["maint_freq_days"], "30", "maint_freq_days read");
  assert_equal($state["maint_ref"], "abc123", "maint_ref read");
  assert_equal($state["maint_asana_section"], "Woodshop", "maint_asana_section read");
  assert_equal($state["tool_codes"], ["LS1", "BND"], "tool_code deduped case-insensitively");

  $models = [(object) ["name" => "maint_level", "value" => "admin_required"]];
  assert_equal(
    toolTagsStateFromTags($models)["maint_level"],
    "admin_required",
    "object tag models are supported"
  );
  assert_equal(toolTagsStateFromTags(null)["tool_codes"], [], "non-iterable tags ignored");
}

function testToolTagsNormalizeBooks() {
  assert_equal(
    toolTagsNormalizeBooks([" Maintenance-Tech-Ready ", "it-maintenance", "IT-MAINTENANCE", "", 7]),
    ["maintenance-tech-ready", "it-maintenance"],
    "book slugs are trimmed, lower-cased and de-duplicated"
  );
  assert_equal(toolTagsNormalizeBooks("nope"), [], "non-array book lists ignored");
}

function testToolTagsBookSlug() {
  $book = (object) ["slug" => "maintenance-tech-ready"];
  $page = (object) ["slug" => "bandsaw", "book" => $book, "book_slug" => "tools"];
  assert_equal(
    toolTagsBookSlug($page, $book),
    "maintenance-tech-ready",
    "explicit book model wins over page book_slug"
  );
  assert_equal(
    toolTagsBookSlug($page),
    "maintenance-tech-ready",
    "page book relation is used when no book is passed"
  );
  // A page's own slug must never be mistaken for its book's slug.
  assert_equal(
    toolTagsBookSlug((object) ["slug" => "bandsaw", "book" => null, "book_slug" => "tools"]),
    "tools",
    "falls back to the page book_slug"
  );
  assert_equal(
    toolTagsBookSlug((object) ["book_slug" => ""]),
    "",
    "empty page book yields no slug"
  );
  assert_equal(toolTagsBookSlug(null), "", "null page yields no slug");
}

function testToolTagsNormalizeTools() {
  $tools = [
    ["code" => "bnd", "name" => "Bandsaw", "area" => "Woodshop"],
    ["code" => "BND", "name" => "Duplicate Bandsaw", "area" => "Other"],
    ["code" => "  ", "name" => "No code"],
    ["code" => "ls1", "name" => "Laser Saw", "area" => "Digital Fabrication"],
    ["code" => "ZZZ"],
  ];
  $got = toolTagsNormalizeTools($tools);
  assert_equal(count($got), 3, "duplicate/blank tool codes dropped");
  assert_equal($got[0]["code"], "BND", "codes are upper-cased and sorted by name");
  assert_equal($got[0]["name"], "Bandsaw", "first duplicate wins");
  assert_equal($got[1]["code"], "LS1", "laser saw sorted after bandsaw");
  assert_equal($got[2], ["code" => "ZZZ", "name" => "", "area" => ""], "fallback fields");
  assert_equal(toolTagsNormalizeTools("nope"), [], "non-array tools ignored");
}

function testToolTagsCombineOptions() {
  $got = toolTagsCombineOptions(
    [["code" => "ls1", "name" => "Laser Saw", "area" => "Shop"]],
    [
      "levels" => ["tech_ready", "tech_ready", "custom"],
      "sections" => ["Woodshop", "metal shop", ""],
      "books" => ["Maintenance-Tech-Ready", "it-maintenance"],
    ],
    []
  );
  assert_equal($got["tools"][0]["code"], "LS1", "tools normalized in combined payload");
  assert_equal($got["levels"], ["tech_ready", "custom"], "levels deduped");
  assert_equal($got["sections"], ["metal shop", "Woodshop"], "sections sorted case-insensitively");
  assert_equal($got["books"], ["maintenance-tech-ready", "it-maintenance"], "maintenance books normalized");
  assert_equal($got["error"], null, "no error when requests succeed");

  $fallback = toolTagsCombineOptions([], [], ["the tool list"]);
  assert_equal($fallback["levels"], toolTagsDefaultLevels(), "default levels used when API options missing");
  assert_equal($fallback["books"], [], "no maintenance books when options are missing");
  assert_contains($fallback["error"], "the tool list", "error names failed request");
  assert_contains($fallback["error"], "PH_API_URL", "error hints at configuration");
}

function testToolTagsViewRegistered() {
  $source = file_get_contents(__DIR__ . "/tool_tags.php");
  assert_contains(
    $source,
    "renderAfter('pages.parts.editor-toolbox', 'tool_tags')",
    "tabs render in the page editor toolbox"
  );
  assert_contains($source, "'/tool_tags/options'", "options proxy route registered");

  $blade = file_get_contents(__DIR__ . "/tool_tags.blade.php");
  assert_contains($blade, 'data-tab="ph-maintenance"', "maintenance tab button present");
  assert_contains($blade, 'data-tab="ph-tools"', "tool association tab button present");
  assert_contains($blade, "@icon('tools')", "tool association tab uses the theme's tools icon");
  assert_not_contains($blade, "@icon('link')", "tool association tab doesn't use the URL link icon");
  $tools_icon = file_get_contents(__DIR__ . "/icons/tools.svg");
  assert_contains($tools_icon, "<svg", "theme tools icon is an SVG");
  assert_contains($blade, 'refs="editor-toolbox@tab-button"', "buttons register as toolbox tabs");
  assert_equal(
    substr_count($blade, '<button type="button" refs="editor-toolbox@tab-button"'),
    2,
    "one button per new tab"
  );
  assert_equal(
    substr_count($blade, '<div refs="editor-toolbox@tab-content"'),
    2,
    "one panel per new tab"
  );
  foreach (TOOL_TAGS_MAINT_FIELDS as $field) {
    assert_contains($blade, "data-ph-maint-field=\"$field\"", "$field field present in maintenance tab");
  }
  assert_contains($blade, 'tags[', "hidden tags[...] inputs submitted with the page form");
  assert_contains($blade, '$cspNonce', "inline script carries the CSP nonce");
  assert_contains($blade, "'tool_code'", "tool_code tag written by the tool association tab");
  assert_contains($blade, 'data-ph-book-slug=', "page book slug exposed for maintenance tab scoping");
  assert_contains($blade, "toolTagsBookSlug(", "book slug helper used in the blade view");
  assert_contains($blade, "setMaintenanceAvailable(", "maintenance tab visibility reacts to the book list");
  assert_contains($blade, "ensureOptions(false);", "options loaded on init so the tab can be scoped");
}

function testToolTagsFetchOptions() {
  $calls = [];
  $responder = function ($url) use (&$calls) {
    $calls[] = $url;
    if (strpos($url, "/wiki/tool_codes") !== false) {
      return [200, [["code" => "ls1", "name" => "Laser Saw", "area" => "Shop"]]];
    }
    if (strpos($url, "/wiki/maintenance_options") !== false) {
      return [200, [
        "levels" => ["tech_ready"],
        "sections" => ["Woodshop"],
        "books" => ["maintenance-tech-ready"],
      ]];
    }
    return [404, "not found"];
  };
  \Illuminate\Support\Facades\Http::fake(["*" => $responder]);
  \Illuminate\Support\Facades\Cache::flush();

  $opts = toolTagsFetchOptions(true);
  assert_equal(count($calls), 2, "both API endpoints queried");
  assert_contains($calls[0], "/wiki/tool_codes", "tool codes endpoint queried");
  assert_contains($calls[1], "/wiki/maintenance_options", "maintenance options endpoint queried");
  assert_equal($opts["tools"][0]["code"], "LS1", "tool list normalized");
  assert_equal($opts["levels"], ["tech_ready"], "levels from API");
  assert_equal($opts["sections"], ["Woodshop"], "sections from API");
  assert_equal($opts["books"], ["maintenance-tech-ready"], "maintenance book slugs from API");
  assert_equal($opts["error"], null, "no error on success");

  $cached = toolTagsFetchOptions(false);
  assert_equal(count($calls), 2, "successful responses are cached");
  assert_equal($cached, $opts, "cached options match live options");

  \Illuminate\Support\Facades\Cache::flush();
  \Illuminate\Support\Facades\Http::fake(["*" => [500, "db is on fire"]]);
  $failed = toolTagsFetchOptions(true);
  assert_equal($failed["tools"], [], "no tools when the API fails");
  assert_equal($failed["levels"], toolTagsDefaultLevels(), "levels fall back when the API fails");
  assert_contains($failed["error"], "the tool list", "error names failed tool request");
  assert_contains($failed["error"], "status code 500", "error includes HTTP status");
  assert_contains($failed["error"], "db is on fire", "error includes response body summary");

  // Failures are never cached, so a later call recovers once the API does.
  \Illuminate\Support\Facades\Http::fake(["*" => $responder]);
  $recovered = toolTagsFetchOptions(false);
  assert_equal($recovered["error"], null, "failed requests are not cached");
  assert_equal($recovered["tools"][0]["code"], "LS1", "recovered call loads tools");
}

function testToolTagsFetchOptionsErrors() {
  \Illuminate\Support\Facades\Cache::flush();
  \Illuminate\Support\Facades\Http::fake(["*" => function ($url) {
    throw new RuntimeException("cURL error 6: Could not resolve host");
  }]);
  $transport = toolTagsFetchOptions(true);
  assert_contains($transport["error"], "Could not resolve host", "transport errors are surfaced");

  \Illuminate\Support\Facades\Cache::flush();
  \Illuminate\Support\Facades\Http::fake(["*" => [200, "not json"]]);
  $invalid = toolTagsFetchOptions(true);
  assert_contains($invalid["error"], "Invalid JSON", "invalid JSON is reported");
  assert_contains($invalid["error"], "PH_API_URL", "error hints at configuration");
}
