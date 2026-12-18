<?php

use BookStack\Facades\Theme;
use BookStack\Theming\ThemeEvents;
use Illuminate\Routing\Router;

require_once("oidc_roles.php");

function testProtohavenComputeRoleChanges() {
  $got = protohavenComputeRoleChanges(
    ["Shop Tech"],
    ["Admin", "Public", "Member"],
    array_map(
      function ($s) {
        return (object) ['id' => $s, 'display_name' => $s];
      },
      ["Admin", "Public", "Member", "Shop Tech"]
    )
  );

  assert_equal($got['detach'], ['Member'], "Member role is removed; Public & Admin roles unchanged");
  assert_equal($got['attach'], ['Shop Tech'], "Shop tech role added");
}

function testProtohavenComputeRoleChangesNullEntries() {
  $got = protohavenComputeRoleChanges(null, null, []);
  assert_equal($got['detach'], [], "no detach");
  assert_equal($got['attach'], [], "no attach");
}

function testProtohavenComputeRoleChangesGrantsApprover() {
  $roles = [
    (object) ['id' => 'Wiki Approver', 'display_name' => 'Wiki Approver'],
    (object) ['id' => 'Shop Tech Lead', 'display_name' => 'Shop Tech Lead'],
  ];
  $got = protohavenComputeRoleChanges(["Shop Tech Lead"], [], $roles);
  assert_equal($got['attach'], ['Wiki Approver', 'Shop Tech Lead'], "leadership grants approver and syncs leadership role");
}

function testProtohavenComputeRoleChangesInstructorGrantsApprover() {
  $roles = [
    (object) ['id' => 'Wiki Approver', 'display_name' => 'Wiki Approver'],
    (object) ['id' => 'Instructor', 'display_name' => 'Instructor'],
  ];
  $got = protohavenComputeRoleChanges(["Instructor"], [], $roles);
  assert_equal($got['attach'], ['Wiki Approver', 'Instructor'], "instructor grants approver and syncs instructor role");
}

function testProtohavenComputeRoleChangesInstructorKeepsApprover() {
  $roles = [
    (object) ['id' => 'Wiki Approver', 'display_name' => 'Wiki Approver'],
    (object) ['id' => 'Instructor', 'display_name' => 'Instructor'],
  ];
  $got = protohavenComputeRoleChanges(["Instructor"], ["Wiki Approver"], $roles);
  assert_equal($got['attach'], ['Instructor'], "existing approver role is not re-attached");
  assert_equal($got['detach'], [], "approver role is not revoked");
}

function testProtohavenComputeRoleChangesDoesNotRevokeApprover() {
  $roles = [
    (object) ['id' => 'Wiki Approver', 'display_name' => 'Wiki Approver'],
  ];
  $got = protohavenComputeRoleChanges([], ["Wiki Approver"], $roles);
  assert_equal($got['detach'], [], "Wiki Approver is never auto-revoked");
}

Theme::listen(ThemeEvents::ROUTES_REGISTER_WEB, function (Router $router) {
  $router->get('/unittest/oidc_roles', function () {
    testProtohavenComputeRoleChanges();
    testProtohavenComputeRoleChangesNullEntries();
    testProtohavenComputeRoleChangesGrantsApprover();
    testProtohavenComputeRoleChangesInstructorGrantsApprover();
    testProtohavenComputeRoleChangesInstructorKeepsApprover();
    testProtohavenComputeRoleChangesDoesNotRevokeApprover();
    echo "ALL TESTS PASS";
  });
});
?>
