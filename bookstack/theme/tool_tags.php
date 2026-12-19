<?php
use BookStack\Theming\ThemeEvents;
use BookStack\Theming\ThemeViews;
use BookStack\Facades\Theme;
use Illuminate\Routing\Router;
use Illuminate\Support\Facades\Cache;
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

  $error = null;
  if (count($errors) > 0) {
    $error = "Could not load " . implode(" or ", $errors) .
      " from the Protohaven API server. Check the theme's PH_API_URL setting.";
  }

  return [
    "tools" => toolTagsNormalizeTools($tools),
    "levels" => $levels,
    "sections" => $sections,
    "error" => $error,
  ];
}

/** Convert a raw HTTP status/body into our internal response shape. */
function toolTagsDecodeHTTPResponse($status, $body) {
  $status = (int) $status;
  $body = is_string($body) ? $body : "";
  if ($status !== 200) {
    $detail = trim($body);
    if (strlen($detail) > 200) {
      $detail = substr($detail, 0, 200) . "...";
    }
    $error = "HTTP $status";
    if ($detail !== "") {
      $error .= ": $detail";
    }
    return ["status" => $status, "data" => null, "error" => $error];
  }
  $decoded = json_decode($body, true);
  if (!is_array($decoded)) {
    return ["status" => $status, "data" => null, "error" => "Invalid JSON response"];
  }
  return ["status" => $status, "data" => $decoded, "error" => null];
}

/** GET a JSON API path from the Protohaven API server. */
function toolTagsHTTPGetJSON($path) {
  $url = toolTagsAPIURL($path);
  // Tests replace the transport with a stub returning [status, body].
  if (isset($GLOBALS["ph_tool_tags_http_get"]) && is_callable($GLOBALS["ph_tool_tags_http_get"])) {
    $raw = call_user_func($GLOBALS["ph_tool_tags_http_get"], $url);
    return toolTagsDecodeHTTPResponse($raw[0] ?? 0, $raw[1] ?? "");
  }
  if (!function_exists("curl_init")) {
    return ["status" => 0, "data" => null, "error" => "PHP curl extension not available"];
  }
  $headers = ["Accept: application/json"];
  $ch = curl_init($url);
  curl_setopt_array($ch, [
    CURLOPT_RETURNTRANSFER => true,
    CURLOPT_CONNECTTIMEOUT => 5,
    CURLOPT_TIMEOUT => 10,
    CURLOPT_HTTPHEADER => $headers,
  ]);
  $body = curl_exec($ch);
  $status = (int) curl_getinfo($ch, CURLINFO_RESPONSE_CODE);
  $err = curl_error($ch);
  curl_close($ch);
  if ($body === false) {
    return ["status" => 0, "data" => null, "error" => $err ?: "Request failed"];
  }
  return toolTagsDecodeHTTPResponse($status, $body);
}

/**
 * Fetch a JSON API path, caching successful responses for `$ttl` seconds.
 * Failures are never cached and return null; `$error` is populated with the
 * failure detail when a request fails.
 */
function toolTagsCachedAPIGet($cache_key, $path, $ttl, $refresh = false, &$error = null) {
  if (!$refresh && class_exists("\\Illuminate\\Support\\Facades\\Cache")) {
    try {
      $cached = Cache::get($cache_key);
      if (is_array($cached)) {
        return $cached;
      }
    } catch (Throwable $e) {
      // Cache is an optimization; fall through to a live request.
    }
  }
  $response = toolTagsHTTPGetJSON($path);
  if ($response["data"] === null) {
    $error = (string) ($response["error"] ?? "unknown error");
    Log::info("toolTags: failed fetching $path: $error");
    return null;
  }
  if (class_exists("\\Illuminate\\Support\\Facades\\Cache")) {
    try {
      Cache::put($cache_key, $response["data"], $ttl);
    } catch (Throwable $e) {
      // Ignore cache write failures.
    }
  }
  return $response["data"];
}

/** Options for the Maintenance Automation and Tool Association tabs. */
function toolTagsFetchOptions($refresh = false) {
  $errors = [];
  $error = null;
  $tools = toolTagsCachedAPIGet("ph_tool_tags_tools", "/wiki/tool_codes", 3600, $refresh, $error);
  if ($tools === null) {
    $errors[] = "the tool list ($error)";
  }
  $error = null;
  $maint = toolTagsCachedAPIGet("ph_tool_tags_maintenance", "/wiki/maintenance_options", 86400, $refresh, $error);
  if ($maint === null) {
    $errors[] = "maintenance options ($error)";
  }
  return toolTagsCombineOptions(
    is_array($tools) ? $tools : [],
    is_array($maint) ? $maint : [],
    $errors
  );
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
