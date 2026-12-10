<?php
use BookStack\Theming\ThemeEvents;
use BookStack\Facades\Theme;
use Illuminate\Routing\Router;
use Illuminate\Support\Facades\Log;
use PHPUnit\Framework\TestCase;

require_once("backups.php");

function testBackupDumpAuthError() {
  $old_key = getenv('PH_BOOKSTACK_API_KEY');
  putenv('PH_BOOKSTACK_API_KEY=test-api-key');

  $validReq = new class {
    public function header($name) {
      return "Token test-api-key";
    }
  };
  assert_equal(backup_dump_auth_error($validReq), null, "Valid API key is authorized");

  $invalidReq = new class {
    public function header($name) {
      return "Token wrong-key";
    }
  };
  $resp = backup_dump_auth_error($invalidReq);
  assert_equal($resp->status(), 401, "Invalid API key is rejected");

  $missingReq = new class {
    public function header($name) {
      return null;
    }
  };
  $resp = backup_dump_auth_error($missingReq);
  assert_equal($resp->status(), 401, "Missing API key is rejected");

  if ($old_key === false) {
    putenv('PH_BOOKSTACK_API_KEY=');
  } else {
    putenv("PH_BOOKSTACK_API_KEY=$old_key");
  }
}

Theme::listen(ThemeEvents::ROUTES_REGISTER_WEB, function (Router $router) {
  $router->get('/unittest/backups', function () {
    testBackupDumpAuthError();
    echo "ALL TESTS PASS";
  });
});
