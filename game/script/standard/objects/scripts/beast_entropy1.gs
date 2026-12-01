@impact
# Fixed mode deliberately keeps Chaos Bolt to the single projectile emitted by
# the player or Entropy Spire.  It does not create the legacy follow-up bolt.
# Both sources use blockable beast_entropy1/beast_entropy1b projectile data.
!if null [sv_chaosRippleFix==0] @then0

@then0
# Legacy ripple behavior. Terrain/world impacts have no target, so validate the
# target through the null-safe GameScript expression path first.
!if target [gs_object_id>=0] @then1

@then1
!if target ally @then3
!ifnot target ally @then2

@then2
!search target 300 ally neutral unit 1st
!if found [gs_object_id>=0] @then5
!search target 300 ally neutral unit 2nd
!if found [gs_object_id>=0] @then5
!search target 300 ally neutral unit 3rd
!if found [gs_object_id>=0] @then5
!search target 300 ally neutral unit 4th
!if found [gs_object_id>=0] @then5

@then3
!search target 300 enemy neutral unit 1st
!if found [gs_object_id>=0] @then5
!search target 300 enemy neutral unit 2nd
!if found [gs_object_id>=0] @then5
!search target 300 enemy neutral unit 3rd
!if found [gs_object_id>=0] @then5
!search target 300 enemy neutral unit 4th
!if found [gs_object_id>=0] @then5

@then5
!weaponfire found beast_entropy1split
