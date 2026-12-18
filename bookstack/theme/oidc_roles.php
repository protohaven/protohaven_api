<?php

use BookStack\Facades\Theme;
use BookStack\Theming\ThemeEvents;
use BookStack\Users\Models\Role;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Facades\Session;

/*
 * BookStack role synchronization for Protohaven OIDC logins.
 *
 * Authentication is handled by BookStack's built-in OIDC provider support,
 * configured with AUTH_METHOD=oidc. The OIDC service passes Neon's "API
 * server role" values in the `roles` claim and a boolean `member` claim.
 *
 * We deliberately do not use BookStack's built-in OIDC group sync for role
 * assignment. Instead, this hook recreates the legacy Protohaven role behavior:
 *
 * - `Member` is added when the Neon membership is active.
 * - `Wiki Approver` is granted for leadership and instructor roles, and is
 *   never auto-revoked.
 * - `Admin` and `Public` BookStack roles are left alone.
 * - All other BookStack roles are attached/detached to match Neon roles.
 */

function protohavenComputeRoleChanges($neon_roles, $cur_roles, $all_roles) {
  // Given string arrays $neon_roles and $cur_roles, loop through $all_roles
  // and compute the mutation needed to sync a user to only have $neon_roles.
  $ROLES_GRANTING_APPROVER = [
    "Shop Tech Lead",
    "Education Lead",
    "Maintenance Crew",
    "Board Member",
    "Staff",
    "Instructor",
  ];
  $APPROVER_ROLE = "Wiki Approver";

  Log::info(
    "User has Neon roles" . json_encode($neon_roles)
    . " and Bookstack roles " . json_encode($cur_roles)
  );

  if (is_null($cur_roles)) {
    $cur_roles = [];
  }
  if (is_null($neon_roles)) {
    $neon_roles = [];
  }

  $result = ["attach" => [], "detach" => []];
  foreach ($all_roles as $role) {
    $name = $role->display_name;
    Log::info($name);

    if ($name == "Admin" || $name == "Public") {
      continue; // We don't mess with admin & public roles
    }

    if ($name == $APPROVER_ROLE) {
      // Approver role is a union of leadership/instructor roles and handled
      // specially.
      // Note that Approver role is NOT auto-revoked. This is intentional, as
      // otherwise a Tech Lead that leaves the program would get their Approver
      // role revoked and thus invalidate all of their prior approvals.
      foreach ($ROLES_GRANTING_APPROVER as $name2) {
        if (in_array($name2, $neon_roles) && !in_array($APPROVER_ROLE, $cur_roles)) {
          Log::info("Add approver");
          array_push($result["attach"], $role->id);
        }
      }
      continue;
    }

    if (in_array($name, $neon_roles) && !in_array($name, $cur_roles)) {
      Log::info("Add role " . $name);
      array_push($result["attach"], $role->id);
    } else if (!in_array($name, $neon_roles) && in_array($name, $cur_roles)) {
      Log::info("Remove role " . $name);
      array_push($result["detach"], $role->id);
    }
  }

  return $result;
}

function protohavenSyncNeonRoles($neon_roles, $user) {
  $all_roles = Role::all();
  $cur_role_names = array_map(function ($role) {
    return $role['display_name'];
  }, $user->roles->toArray());

  Log::info(
    "User has Neon roles" . json_encode($neon_roles)
    . " and Bookstack roles " . json_encode($cur_role_names)
  );

  $changes = protohavenComputeRoleChanges($neon_roles, $cur_role_names, $all_roles);
  foreach ($changes['attach'] as $a) {
    $user->roles()->attach($a);
  }
  foreach ($changes['detach'] as $d) {
    $user->roles()->detach($d);
  }

  if (!empty($changes['attach']) || !empty($changes['detach'])) {
    $user->unsetRelation('roles');
    $user->save();
  }
}

Theme::listen(
  ThemeEvents::OIDC_ID_TOKEN_PRE_VALIDATE,
  function (array $idTokenData, array $accessTokenData) {
    Session::put(
      'protohaven_oidc_roles',
      isset($idTokenData['roles']) && is_array($idTokenData['roles'])
        ? $idTokenData['roles']
        : []
    );
    Session::put('protohaven_oidc_member', !empty($idTokenData['member']));
    return null;
  }
);

Theme::listen(
  ThemeEvents::AUTH_LOGIN,
  function ($service, $user) {
    if (!Session::has('protohaven_oidc_roles')) {
      return;
    }

    $roles = Session::pull('protohaven_oidc_roles');
    $isMember = Session::pull('protohaven_oidc_member');

    if ($isMember && !in_array('Member', $roles, true)) {
      $roles[] = 'Member';
    }

    protohavenSyncNeonRoles($roles, $user);
  }
);
?>
