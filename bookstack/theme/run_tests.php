<?php

/**
 * Lightweight CLI runner for the BookStack logical-theme unit tests.
 *
 * The *_test.php files are written for execution inside BookStack's Laravel
 * runtime. For pre-commit, we want to run them without booting all of
 * BookStack. The code under test only calls a handful of Laravel/BookStack
 * facades at the top level (Theme, Log, etc.), so this file defines minimal
 * stubs before loading functions.php. The actual test functions are then
 * discovered by their `test*` naming convention and called directly.
 */

namespace BookStack\Theming {
    class ThemeEvents
    {
        public const WEB_MIDDLEWARE_BEFORE = 'web_middleware_before';
        public const ROUTES_REGISTER_WEB = 'routes_register_web';
        public const ROUTES_REGISTER_WEB_AUTH = 'routes_register_web_auth';
        public const THEME_REGISTER_VIEWS = 'theme_register_views';
        public const AUTH_LOGIN = 'auth_login';
        public const OIDC_ID_TOKEN_PRE_VALIDATE = 'oidc_id_token_pre_validate';
        public const PAGE_CONTENT_POST_RENDER = 'page_content_post_render';
        public const ACTIVITY_LOGGED = 'activity_logged';
    }

    class ThemeViews
    {
        public function renderBefore(string $targetView, string $localView, int $priority = 50): void
        {
        }

        public function renderAfter(string $targetView, string $localView, int $priority = 50): void
        {
        }
    }
}

namespace BookStack\Facades {
    class Theme
    {
        public static function listen($event, $callback): void
        {
            // Route/middleware registration is not needed by the unit tests.
        }
    }
}

namespace Illuminate\Routing {
    class Router
    {
    }
}

namespace BookStack\Entities\Models {
    /**
     * Minimal stand-in for BookStack's Page model, supporting only the queries
     * used by the approval display logic.
     */
    class Page
    {
        public $id = 7;
        public $slug = 'bandsaw';
        public $book_slug = 'tools';
        public $html = '';
        public $tags = [];
        public $comments = [];
        public $revisions = [];

        public function comments()
        {
            return new \ProtohavenQuery($this->comments);
        }

        public function revisions()
        {
            return new \ProtohavenQuery($this->revisions);
        }

        public function currentRevision()
        {
            $latest = null;
            foreach ($this->revisions as $revision) {
                if (is_null($latest) || $revision->id > $latest->id) {
                    $latest = $revision;
                }
            }

            return new \ProtohavenQuery($latest ? [$latest] : []);
        }

        public function getUrl(string $path = ''): string
        {
            $url = "https://wiki.test/books/{$this->book_slug}/page/{$this->slug}";

            return trim($url . '/' . trim($path, '/'), '/');
        }
    }
}

namespace BookStack\Entities\Tools {
    class PageContent
    {
        public function __construct(protected $page)
        {
        }

        public function render(): string
        {
            return $this->page->html;
        }
    }
}

namespace BookStack\Users\Models {
    class Role
    {
        public static array $approver_ids = [];
        public array $users = [];

        public static function whereIn($column, $values)
        {
            $role = new self();
            $role->users = array_map(function ($id) {
                return (object) ['id' => $id];
            }, self::$approver_ids);

            return new \ProtohavenQuery([$role]);
        }

        public function users()
        {
            return new \ProtohavenQuery($this->users);
        }
    }
}

namespace Illuminate\Support\Facades {
    class Log
    {
        public static function info($message): void
        {
        }
    }

    class Session
    {
        public static function has($key)
        {
            return false;
        }

        public static function get($key)
        {
            return null;
        }

        public static function put($key, $value): void
        {
        }

        public static function pull($key)
        {
            return null;
        }

        public static function forget($key): void
        {
        }
    }

    class Redirect
    {
        public static function to($url)
        {
            return new \ProtohavenTestResponse(302);
        }
    }

    class Cache
    {
        public static array $store = [];

        public static function get($key, $default = null)
        {
            return self::$store[$key] ?? $default;
        }

        public static function put($key, $value, $ttl = null)
        {
            self::$store[$key] = $value;
            return true;
        }

        public static function forget($key)
        {
            unset(self::$store[$key]);
            return true;
        }

        public static function flush()
        {
            self::$store = [];
            return true;
        }
    }

    class Http
    {
        public static array $fakes = [];

        /**
         * Register fake responses keyed by URL pattern (supports `*` wildcards),
         * mirroring Laravel's Http::fake(). Responses are `[status, body]`,
         * a ProtohavenHttpResponse, or a callable receiving the URL.
         */
        public static function fake(array $responses = []): void
        {
            self::$fakes = [];
            foreach ($responses as $pattern => $response) {
                self::$fakes[$pattern] = is_callable($response)
                    ? $response
                    : \ProtohavenHttpPendingRequest::toResponse($response);
            }
        }

        public static function match($pattern, $url)
        {
            $regex = "/^" . str_replace("\\*", ".*", preg_quote($pattern, "/")) . "$/";
            return (bool) preg_match($regex, $url);
        }

        public static function __callStatic($method, $args)
        {
            return (new \ProtohavenHttpPendingRequest())->$method(...$args);
        }
    }
}

namespace {
    // Theme files call Log::info() without a `use` statement. In BookStack
    // Laravel registers a global `Log` class alias; provide the same here.
    class Log
    {
        public static function info($message): void
        {
        }
    }

    class ProtohavenTestResponse
    {
        private int $status;

        public function __construct(int $status)
        {
            $this->status = $status;
        }

        public function status(): int
        {
            return $this->status;
        }
    }

    class ProtohavenHttpResponse
    {
        public int $status;
        public string $body;

        public function __construct(int $status, string $body)
        {
            $this->status = $status;
            $this->body = $body;
        }

        public function successful(): bool
        {
            return $this->status >= 200 && $this->status < 300;
        }

        public function status(): int
        {
            return $this->status;
        }

        public function body(): string
        {
            return $this->body;
        }

        public function json()
        {
            return json_decode($this->body, true);
        }

        public function throw()
        {
            if (!$this->successful()) {
                throw new RuntimeException(
                    "HTTP request returned status code {$this->status}: " . trim($this->body)
                );
            }
            return $this;
        }
    }

    class ProtohavenHttpPendingRequest
    {
        public static function toResponse($response): ProtohavenHttpResponse
        {
            if ($response instanceof ProtohavenHttpResponse) {
                return $response;
            }
            $body = $response[1] ?? "";
            return new ProtohavenHttpResponse(
                (int) ($response[0] ?? 200),
                is_string($body) ? $body : json_encode($body)
            );
        }

        public function acceptJson()
        {
            return $this;
        }

        public function connectTimeout($seconds)
        {
            return $this;
        }

        public function timeout($seconds)
        {
            return $this;
        }

        public function get($url): ProtohavenHttpResponse
        {
            foreach (\Illuminate\Support\Facades\Http::$fakes as $pattern => $response) {
                if (!\Illuminate\Support\Facades\Http::match($pattern, $url)) {
                    continue;
                }
                if (is_callable($response)) {
                    $response = $response($url);
                }
                return self::toResponse($response);
            }
            return new ProtohavenHttpResponse(404, "No fake HTTP response registered for $url");
        }
    }

    function env($key, $default = null)
    {
        $value = getenv($key);
        return $value === false ? $default : $value;
    }

    function redirect($url)
    {
        return new ProtohavenTestResponse(302);
    }

    function response($content, $status = 200)
    {
        return new ProtohavenTestResponse($status);
    }

    function csrf_field()
    {
        return '<input type="hidden" name="_token" value="test-token">';
    }

    function e($value)
    {
        return htmlspecialchars((string) $value, ENT_QUOTES, 'UTF-8');
    }

    /**
     * The currently logged-in user, set via $GLOBALS['protohaven_user'].
     */
    function user()
    {
        return $GLOBALS['protohaven_user'] ?? (object) ['id' => 0, 'name' => 'Guest'];
    }

    /**
     * Enough of Eloquent's query builder for the approval display logic.
     */
    class ProtohavenQuery
    {
        private array $filters = [];

        public function __construct(private array $items)
        {
        }

        public function where($column, $value)
        {
            $clone = clone $this;
            $clone->filters[] = [$column, $value];

            return $clone;
        }

        public function with($relation)
        {
            return $this;
        }

        public function get()
        {
            $items = array_values(array_filter($this->items, function ($item) {
                foreach ($this->filters as [$column, $value]) {
                    if (is_null($value) || ($item->{$column} ?? null) != $value) {
                        return false;
                    }
                }

                return true;
            }));

            return new ProtohavenCollection($items);
        }
    }

    class ProtohavenCollection
    {
        public function __construct(private array $items)
        {
        }

        public function all()
        {
            return $this->items;
        }

        public function first()
        {
            return $this->items[0] ?? null;
        }
    }

    /**
     * A page comment, which BookStack templates access as both property and array.
     */
    class ProtohavenComment implements ArrayAccess
    {
        public $updated_at;

        public function __construct(public string $html, public $updated_by, int $timestamp)
        {
            $this->updated_at = (object) ['timestamp' => $timestamp];
        }

        public function offsetExists($offset): bool
        {
            return $offset === 'updated_by';
        }

        public function offsetGet($offset): mixed
        {
            return $offset === 'updated_by' ? $this->updated_by : null;
        }

        public function offsetSet($offset, $value): void
        {
        }

        public function offsetUnset($offset): void
        {
        }
    }

    class ProtohavenRequest
    {
        public function __construct(private string $path = '/', private array $query = [], private string $method = 'GET')
        {
        }

        public function isMethod($method)
        {
            return strtoupper($method) === strtoupper($this->method);
        }

        public function getPathInfo()
        {
            return $this->path;
        }

        public function has($key)
        {
            return array_key_exists($key, $this->query);
        }
    }

    function request()
    {
        return $GLOBALS['protohaven_request'] ?? null;
    }

    // The theme's functions.php uses bare relative require_once paths that
    // assume the current working directory is the theme directory.
    chdir(__DIR__);
    require_once 'functions.php';

    $tests = array_values(array_filter(
        get_defined_functions()['user'],
        function ($name) {
            return strpos($name, 'test') === 0;
        }
    ));
    sort($tests, SORT_STRING);

    if (count($tests) === 0) {
        fwrite(STDERR, "No PHP unit tests found\n");
        exit(1);
    }

    $failures = [];
    foreach ($tests as $test) {
        try {
            $test();
            echo "PASS {$test}\n";
        } catch (Throwable $e) {
            $failures[] = [$test, $e->getMessage()];
            echo "FAIL {$test}: {$e->getMessage()}\n";
        }
    }

    if (count($failures) > 0) {
        fwrite(STDERR, count($failures) . " of " . count($tests) . " PHP tests failed\n");
        exit(1);
    }

    echo "ALL " . count($tests) . " PHP TESTS PASSED\n";
}
