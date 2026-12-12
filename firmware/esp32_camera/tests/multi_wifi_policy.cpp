#include "../ParkingCameraWS/MultiWifiPolicy.h"
constexpr int16_t two[] = {-40,-65};
constexpr int16_t phoneOnly[] = {-128,-60};
constexpr int16_t absent[] = {-128,-128};
static_assert(chooseSavedWifi(two,2,0,1)==1,"Prefer the working saved AP, not strongest unknown AP");
static_assert(chooseSavedWifi(two,2,2,1)==0,"A failed preferred AP must not block alternatives");
static_assert(chooseSavedWifi(phoneOnly,2,0,0)==1,"Switch to hotspot when P305 is absent");
static_assert(chooseSavedWifi(two,2,0,-1)==0,"First use chooses strongest visible saved AP");
static_assert(chooseSavedWifi(absent,2,0,0)==-1,"Do not connect to unknown APs");
static_assert(chooseSavedWifi(two,2,3,0)==-1,"Do not repeat failed passwords in the same scan round");
static_assert(!automaticPortalExpired(100000,0,true,false,false),"Manual setup must stay open");
static_assert(!automaticPortalExpired(100000,0,false,true,false),"Do not close an active user's portal");
static_assert(!automaticPortalExpired(100000,0,false,false,true),"Do not close during Save");
static_assert(automaticPortalExpired(90000,0,false,false,false),"Idle fallback must retry automatically");
static_assert(automaticPortalExpired(89900,UINT32_MAX-99U,false,false,false),"Portal timer rollover");
