@die
!exec target "objedit #gs_object_name#"
!exec target "objput researchtime temprace"
!if target [temprace==100] @then0 // beast
!if target [temprace!=100] @then1 // human

@then0
!give target beast_stamina_boost 1 2

@then1
!give target human_fluxgun 250 1