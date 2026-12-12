#include "../ParkingCameraWS/MultiWifiPolicy.h"
static_assert(chooseNextSavedWifi(2,0,1)==1,"Prefer last successful saved AP");
static_assert(chooseNextSavedWifi(2,2,1)==0,"Failed preferred AP must not block alternatives");
static_assert(chooseNextSavedWifi(2,1,0)==1,"Try hotspot after P305 times out");
static_assert(chooseNextSavedWifi(2,0,-1)==0,"First use tries the first saved profile");
static_assert(chooseNextSavedWifi(0,0,0)==-1,"Do not connect to unknown APs");
static_assert(chooseNextSavedWifi(2,3,0)==-1,"Do not repeat failed passwords in the same round");
static_assert(!automaticPortalExpired(100000,0,true,false,false),"Manual setup must stay open");
static_assert(!automaticPortalExpired(100000,0,false,true,false),"Do not close an active user's portal");
static_assert(!automaticPortalExpired(100000,0,false,false,true),"Do not close during Save");
static_assert(automaticPortalExpired(90000,0,false,false,false),"Idle fallback must retry automatically");
static_assert(automaticPortalExpired(89900,UINT32_MAX-99U,false,false,false),"Portal timer rollover");
