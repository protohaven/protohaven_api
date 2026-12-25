<?php
use BookStack\Theming\ThemeEvents;
use BookStack\Theming\ThemeViews;
use BookStack\Facades\Theme;
use Illuminate\Routing\Router;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Log;

// Tag names managed by the Maintenance Automation and Tool Association tabs.
const TOOL_TAGS_MAINT_FIELDS = [
  "maint_task",
  "maint_level",
  "maint_asana_section",
  "maint_freq_days",
  "maint_ref",
];

/**
 * Fallback `maint_level` options (the keys of
 * `asana/shop_and_maintenance_tasks/tags` in config.yaml, minus `tool_report`).
 * Used while the API request is in flight or when it fails.
 */
function toolTagsDefaultLevels() {
  return ["tech_ready", "training_required", "admin_required"];
}

/** Base URL of the Protohaven API server that the theme queries for options. */
function toolTagsAPIURL($path) {
  $base = getenv("PH_API_URL");
  if (!$base) {
    $base = "http://protohaven_api_flask:5000";
  }
  return rtrim($base, "/") . "/" . ltrim($path, "/");
}

/**
 * Pull the maintenance/tool tags off a page's tags for initial UI state.
 * Accepts BookStack Tag models or plain arrays.
 */
function toolTagsStateFromTags($tags) {
  $state = [
    "maint_task" => "",
    "maint_ref" => "",
    "maint_level" => "",
    "maint_freq_days" => "",
    "maint_asana_section" => "",
    "tool_codes" => [],
  ];
  if (!is_iterable($tags)) {
    return $state;
  }
  foreach ($tags as $tag) {
    $name = is_array($tag) ? ($tag["name"] ?? "") : ($tag->name ?? "");
    $value = is_array($tag) ? ($tag["value"] ?? "") : ($tag->value ?? "");
    $name = trim((string) $name);
    $value = trim((string) $value);
    if ($name === "tool_code") {
      if ($value !== "") {
        $duplicate = false;
        foreach ($state["tool_codes"] as $existing) {
          if (strcasecmp($existing, $value) === 0) {
            $duplicate = true;
            break;
          }
        }
        if (!$duplicate) {
          $state["tool_codes"][] = $value;
        }
      }
      continue;
    }
    if (in_array($name, TOOL_TAGS_MAINT_FIELDS, true)) {
      $state[$name] = $value;
    }
  }
  return $state;
}

/**
 * Normalize the maintenance book slugs returned by the Protohaven API.
 * Slugs are trimmed, lower-cased and de-duplicated for case-insensitive matching.
 */
function toolTagsNormalizeBooks($books) {
  if (!is_array($books)) {
    return [];
  }
  $result = [];
  foreach ($books as $book) {
    if (!is_string($book)) {
      continue;
    }
    $slug = strtolower(trim($book));
    if ($slug !== "" && !in_array($slug, $result, true)) {
      $result[] = $slug;
    }
  }
  return $result;
}

/**
 * Slug of the book a page belongs to, used to scope maintenance automation to
 * the maintenance books. Accepts BookStack models or plain arrays.
 */
function toolTagsBookSlug($page, $book = null) {
  $candidates = [];
  if ($book) {
    $candidates[] = $book;
  }
  if (is_object($page) && isset($page->book)) {
    $candidates[] = $page->book;
  } elseif (is_array($page) && isset($page["book"])) {
    $candidates[] = $page["book"];
  }
  foreach ($candidates as $candidate) {
    if (is_object($candidate)) {
      $slug = $candidate->slug ?? "";
    } elseif (is_array($candidate)) {
      $slug = $candidate["slug"] ?? "";
    } else {
      $slug = "";
    }
    $slug = trim((string) $slug);
    if ($slug !== "") {
      return $slug;
    }
  }
  if (is_object($page)) {
    return trim((string) ($page->book_slug ?? ""));
  }
  if (is_array($page)) {
    return trim((string) ($page["book_slug"] ?? ""));
  }
  return "";
}

/** Normalize the tool list returned by the Protohaven API. */
function toolTagsNormalizeTools($tools) {
  if (!is_array($tools)) {
    return [];
  }
  $result = [];
  $seen = [];
  foreach ($tools as $tool) {
    if (!is_array($tool)) {
      continue;
    }
    $code = strtoupper(trim((string) ($tool["code"] ?? "")));
    if ($code === "" || isset($seen[$code])) {
      continue;
    }
    $seen[$code] = true;
    $result[] = [
      "code" => $code,
      "name" => trim((string) ($tool["name"] ?? "")),
      "area" => trim((string) ($tool["area"] ?? "")),
    ];
  }
  usort($result, function ($a, $b) {
    $an = $a["name"] !== "" ? $a["name"] : $a["code"];
    $bn = $b["name"] !== "" ? $b["name"] : $b["code"];
    return strcasecmp($an, $bn) ?: strcasecmp($a["code"], $b["code"]);
  });
  return $result;
}

/**
 * Combine the API server responses into the payload consumed by the page
 * editor tabs. Missing maintenance options fall back to the built-in level
 * list; the returned `error` is non-null whenever a request failed.
 */
function toolTagsCombineOptions($tools, $maint, $errors = []) {
  $levels = [];
  if (is_array($maint) && isset($maint["levels"]) && is_array($maint["levels"])) {
    foreach ($maint["levels"] as $level) {
      $level = trim((string) $level);
      if ($level !== "" && !in_array($level, $levels, true)) {
        $levels[] = $level;
      }
    }
  }
  if (count($levels) === 0) {
    $levels = toolTagsDefaultLevels();
  }

  $sections = [];
  if (is_array($maint) && isset($maint["sections"]) && is_array($maint["sections"])) {
    foreach ($maint["sections"] as $section) {
      $section = trim((string) $section);
      if ($section !== "" && !in_array($section, $sections, true)) {
        $sections[] = $section;
      }
    }
  }
  sort($sections, SORT_NATURAL | SORT_FLAG_CASE);

  $books = [];
  if (is_array($maint) && isset($maint["books"])) {
    $books = toolTagsNormalizeBooks($maint["books"]);
  }

  $error = null;
  if (count($errors) > 0) {
    $error = "Could not load " . implode(" or ", $errors) .
      " from the Protohaven API server. Check the theme's PH_API_URL setting.";
  }

  return [
    "tools" => toolTagsNormalizeTools($tools),
    "levels" => $levels,
    "sections" => $sections,
    "books" => $books,
    "error" => $error,
  ];
}

/**
 * GET a JSON API path from the Protohaven API server.
 * Returns [decoded data, error]; data is null when the request fails.
 */
function toolTagsAPIGetJSON($path) {
  try {
    $response = Http::acceptJson()
      ->connectTimeout(5)
      ->timeout(10)
      ->get(toolTagsAPIURL($path))
      ->throw();
  } catch (Throwable $e) {
    return [null, $e->getMessage()];
  }
  $data = $response->json();
  if (!is_array($data)) {
    return [null, "Invalid JSON response from " . toolTagsAPIURL($path)];
  }
  return [$data, null];
}

/**
 * Fetch a JSON API path, caching successful responses for `$ttl` seconds.
 * Returns [data, error]; failures are never cached.
 */
function toolTagsCachedAPIGet($cache_key, $path, $ttl, $refresh = false) {
  if (!$refresh) {
    $cached = Cache::get($cache_key);
    if (is_array($cached)) {
      return [$cached, null];
    }
  }
  [$data, $error] = toolTagsAPIGetJSON($path);
  if ($data === null) {
    Log::info("toolTags: failed fetching $path: $error");
    return [null, $error];
  }
  Cache::put($cache_key, $data, $ttl);
  return [$data, null];
}

/** Options for the Maintenance Automation and Tool Association tabs. */
function toolTagsFetchOptions($refresh = false) {
  $errors = [];
  [$tools, $toolsError] = toolTagsCachedAPIGet(
    "ph_tool_tags_tools",
    "/wiki/tool_codes",
    3600,
    $refresh
  );
  if ($tools === null) {
    $errors[] = "the tool list ($toolsError)";
  }
  // v2: responses include the `books` list, so don't reuse pre-books cache entries.
  [$maint, $maintError] = toolTagsCachedAPIGet(
    "ph_tool_tags_maintenance_v2",
    "/wiki/maintenance_options",
    86400,
    $refresh
  );
  if ($maint === null) {
    $errors[] = "maintenance options ($maintError)";
  }
  return toolTagsCombineOptions($tools ?? [], $maint ?? [], $errors);
}

Theme::listen(ThemeEvents::THEME_REGISTER_VIEWS, function (ThemeViews $themeViews) {
  $themeViews->renderAfter('pages.parts.editor-toolbox', 'tool_tags');
});

Theme::listen(ThemeEvents::ROUTES_REGISTER_WEB_AUTH, function (Router $router) {
  $router->get('/tool_tags/options', function () {
    $refresh = !empty(request()->query('refresh'));
    return response()->json(toolTagsFetchOptions($refresh));
  });
});
?>
