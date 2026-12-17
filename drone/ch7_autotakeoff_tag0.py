#!/usr/bin/env python3
"""Auto takeoff test: CH7 -> Offboard ON THE GROUND -> offboard_takeoff -> center on the tag -> hold,
with a tag-loss land.

Arm in Position near the tag and, still on the ground, flip CH7 to Offboard:
  1. the DroneBlocks manager's offboard_takeoff climbs to TARGET m.
  2. engage tag_nav, center on the tag, and hold until CH7 goes back.
  3. land (PX4 Land, straight down) when any of these happens:
       - the tag has not been seen for LOSS_S seconds (tag_nav status `visible`), or tag_nav
         stops reporting
       - the takeoff, the centering or the hold fails
       - PX4 drops Offboard on a failsafe (vehicle_status failsafe set while the user intention
         is still Offboard), e.g. eph over 2.5 x COM_POS_FS_EPH after hours on flow alone
         (DEXI-5 2026-12-17: Position at 6 h 04 min, nothing landed it)
Abort: flip CH7 back to Position at any time; the pilot has the aircraft and this script
commands nothing more. Sticks do not override Offboard with COM_RC_OVERRIDE 1.
After an auto land PX4 stays in Land (it latches): flip CH7 back and switch to Position
before the next arm. Run instead of ch7_center_tag0.py, never alongside it.
If this script dies outright nothing here lands the aircraft; that is PX4's offboard-loss failsafe.
The flight bag records the takeoff: tag first seen, flow dropout at liftoff, drift.
"""
import json, time
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy
from std_msgs.msg import Bool, String
from px4_msgs.msg import VehicleStatus, VehicleLocalPosition, VehicleLandDetected, VehicleCommand
from dexi_interfaces.srv import FlightCommand, TagNavCommand

TAG = 1
TARGET = 1.25         # m, offboard_takeoff height (DEXI-5 tag 1 runs, 2026-12-17)
LOSS_S = 5.0          # s without the tag before the land
HOLD_CHUNK_S = 30.0
OFFBOARD, LAND, DESCEND = 14, 18, 12
GROUND_M = 0.20       # forced-disarm backstop, as in tag_cycle.py: height under this ...
GROUND_S = 6.0        # ... for this long ...
LAND_MIN_S = 3.0      # ... and at least this long after the land started

rclpy.init()
node = Node('ch7_autotakeoff_tag0')
s = {'nav': -1, 'fs': False, 'intent': -1, 'armed': False, 'landed': True, 'rng': 0.0, 'tn': {}, 'seen': 0.0, 'tn_t': 0.0}
q = QoSProfile(reliability=ReliabilityPolicy.BEST_EFFORT, history=HistoryPolicy.KEEP_LAST, depth=1)


def on_vs(m):
    s['nav'] = m.nav_state; s['armed'] = m.arming_state == 2
    s['fs'] = bool(m.failsafe); s['intent'] = m.nav_state_user_intention


def on_tn(m):
    s['tn'] = json.loads(m.data); s['tn_t'] = time.time()
    if s['tn'].get('visible'):
        s['seen'] = time.time()


for t in ('/fmu/out/vehicle_status', '/fmu/out/vehicle_status_v1'):
    node.create_subscription(VehicleStatus, t, on_vs, q)
node.create_subscription(VehicleLocalPosition, '/fmu/out/vehicle_local_position_20hz', lambda m: s.__setitem__('rng', m.dist_bottom), q)
node.create_subscription(VehicleLandDetected, '/fmu/out/vehicle_land_detected', lambda m: s.__setitem__('landed', m.landed), q)
node.create_subscription(String, '/dexi/tag_nav/status', on_tn, 10)
engage = node.create_publisher(Bool, '/dexi/tag_nav/engage', 10)
cmd_pub = node.create_publisher(VehicleCommand, '/fmu/in/vehicle_command', q)
flight = node.create_client(FlightCommand, '/dexi/flight/command')
tagnav = node.create_client(TagNavCommand, '/dexi/tag_nav/command')
for c in (flight, tagnav):
    while not c.wait_for_service(timeout_sec=5.0):
        print(f'waiting for {c.srv_name}', flush=True)


def log(msg):
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


def spin(sec):
    end = time.time() + sec
    while time.time() < end:
        rclpy.spin_once(node, timeout_sec=0.02)


def call(client, req):
    f = client.call_async(req)
    while not f.done():
        rclpy.spin_once(node, timeout_sec=0.05)
    r = f.result()
    log(f'{req.command}: {"ok" if r.success else "FAILED"} {r.message}')
    return r.success


def fc(cmd):
    r = FlightCommand.Request(); r.command = cmd
    return call(flight, r)


def tn_req(cmd, timeout=0.0, hold_s=0.0):
    r = TagNavCommand.Request(); r.command = cmd; r.tag_id = TAG; r.timeout = float(timeout); r.hold_s = float(hold_s)
    return r


def offset_cm():
    o = s['tn'].get('offset') or {}
    return (o.get('forward', 0) ** 2 + o.get('right', 0) ** 2) ** 0.5 * 100 if o else float('nan')


def px4_failsafe():
    """PX4 left Offboard on its own: failsafe set, the pilot's selection is still Offboard."""
    return s['armed'] and s['nav'] not in (OFFBOARD, LAND, DESCEND) and s['fs'] and s['intent'] == OFFBOARD


def pilot_has_it():
    return s['armed'] and s['nav'] not in (OFFBOARD, LAND, DESCEND) and not px4_failsafe()


def loss_reason():
    now = time.time()
    if now - s['tn_t'] >= LOSS_S:
        return f'tag_nav silent for {now - s["tn_t"]:.1f} s'
    if now - s['seen'] >= LOSS_S:
        return f'tag {TAG} not seen for {now - s["seen"]:.1f} s'
    return None


def watched(req):
    """Run a tag_nav job, watching for tag loss. Returns (ok, reason_to_land); reason None = pilot or done."""
    f = tagnav.call_async(req)
    while not f.done():
        rclpy.spin_once(node, timeout_sec=0.05)
        if px4_failsafe():
            return False, f"PX4 failsafe (nav_state {s['nav']}, Offboard still selected)"
        if pilot_has_it() or not s['armed']:
            return False, None
        why = loss_reason()
        if why:
            return False, why
    r = f.result()
    log(f'{req.command}: {"ok" if r.success else "FAILED"} {r.message}')
    return r.success, (None if r.success else f'{req.command} failed: {r.message}')


def force_disarm():
    vc = VehicleCommand()
    vc.command = VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM
    vc.param1, vc.param2 = 0.0, 21196.0             # disarm, forced: skips the land detector like the kill switch
    vc.target_system = vc.target_component = vc.source_system = vc.source_component = 1
    vc.from_external = True
    for _ in range(3):
        vc.timestamp = node.get_clock().now().nanoseconds // 1000
        cmd_pub.publish(vc); spin(0.1)


def land(why):
    """PX4 Land with tag_cycle.py's backstop: forced disarm if it sits on the ground still armed."""
    log(f"LAND: {why} (height {s['rng']:.2f} m, tag offset {offset_cm():.1f} cm)")
    engage.publish(Bool(data=False)); spin(0.3)     # stands down any tag_nav job before the land
    r = FlightCommand.Request(); r.command = 'land'; r.value = 0.0; r.timeout = 30.0
    f = flight.call_async(r)
    t0, low_since, forced = time.time(), None, False
    while not f.done():
        rclpy.spin_once(node, timeout_sec=0.05)
        if pilot_has_it():
            log('pilot took over during the land: standing down'); return False
        on_ground = s['armed'] and s['nav'] in (LAND, DESCEND) and s['rng'] < GROUND_M
        if not forced and on_ground and time.time() - t0 >= LAND_MIN_S:
            low_since = low_since or time.time()
            if time.time() - low_since >= GROUND_S:
                log(f"on the ground {GROUND_S:.0f} s (height {s['rng']:.2f} m) and still armed: forced disarm")
                force_disarm(); forced = True
        else:
            low_since = None
    ok = f.result().success
    log(f'land: {"ok" if ok else "FAILED"} {f.result().message}' + (' (forced disarm)' if forced else ''))
    return ok


def climb():
    """offboard_takeoff to TARGET. True when reached."""
    r = FlightCommand.Request(); r.command = 'offboard_takeoff'; r.value = float(TARGET); r.timeout = 25.0
    t0 = time.time(); ok = call(flight, r)
    log(f"takeoff {'done' if ok else 'FAILED'}: range {s['rng']:.2f} m after {time.time() - t0:.1f} s")
    return ok and s['nav'] == OFFBOARD


def fly():
    """Takeoff, center, hold. Returns the reason to land, or None when the pilot has it."""
    if not climb():
        return None if pilot_has_it() or not s['armed'] else 'takeoff did not complete'
    engage.publish(Bool(data=True)); spin(0.3)
    s['seen'] = s['tn_t'] = time.time()       # the loss clock starts once tag_nav is engaged
    ok, why = watched(tn_req('center_on_tag', timeout=25.0))
    if not ok:
        return why
    next_log = time.time() + 60.0
    while True:
        ok, why = watched(tn_req('hold_on_tag', hold_s=HOLD_CHUNK_S))
        if not ok:
            return why
        if time.time() >= next_log:
            next_log = time.time() + 60.0
            log(f"holding: height {s['rng']:.2f} m, tag offset {offset_cm():.1f} cm")


fc('start_setpoint_stream')   # heartbeat without commanding Offboard, so PX4 accepts the CH7 flip
log(f'READY: arm in Position on the ground near tag {TAG}, then flip CH7 to take off '
    f'({TARGET} m, land after {LOSS_S:.0f} s without the tag)')
while rclpy.ok():
    spin(0.05)
    if not (s['armed'] and s['landed'] and s['nav'] == OFFBOARD):
        continue
    log('CH7 flipped on the ground: auto takeoff')
    why = fly()
    if why and s['armed'] and not pilot_has_it():
        land(why)
        log('auto land done: flip CH7 back and switch to Position before the next arm (Land latches)')
    else:
        while s['nav'] == OFFBOARD:      # wait for the pilot to take it back before re-arming the trigger
            spin(0.1)
        log('pilot has the aircraft; land in Position. Next takeoff: disarm, re-arm, flip CH7 on the ground')
    while s['armed']:
        spin(0.1)
    while s['nav'] == OFFBOARD or s['nav'] == LAND:   # do not re-trigger until CH7 is back
        spin(0.1)
