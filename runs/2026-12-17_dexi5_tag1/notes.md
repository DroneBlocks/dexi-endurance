# 2026-12-17 · DEXI-5 · tag 1 hold · 6 h 04 min in Offboard

| | |
|---|---|
| Airframe | DEXI-5, ARK Pi6X + CM4 (`dexi-295d`) |
| Power | external power supply set to 24.0 V, tethered; 23.5–24.2 V at the flight controller |
| Tag | tag36h11 ID 1, 145 mm black square, on the floor; detector `size` 0.145 |
| `tag_nav` | `align_yaw` on, `yaw_offset_deg 180`, `hold_refine: rate`, `hold_route_altitude` on, config `airframes/tag_nav_dexi5.yaml` |
| Start | `drone/ch7_autotakeoff_tag0.py`: CH7 to Offboard on the ground, `offboard_takeoff` 1.25 m climb, center, hold; lands after 5 s without the tag |
| PX4 parameters | `params.txt`, read over MAVLink before the flight |
| Armed | 16:42:02 to 22:55:50 companion clock, **6 h 13 min 48 s** |
| In the Offboard hold | 16:42:03 to 22:46:22, **6 h 04 min 19 s** |
| How it ended | PX4 navigation failsafe at 22:46:23 (below) switched to Position; the pilot landed by hand |

## Results (Offboard hold)

| Measure | Value |
|---|---|
| Tag visible | 99.6% of samples |
| Tag error, mean / median | 8.5 / 7.6 cm |
| Tag error, p95 / p99 / max | 18.5 / 25.1 / 146 cm |
| Time within 10 cm / 20 cm of the tag center | 68% / 96.5% |
| Height (rangefinder) | 1.42 m for the first 10 min, 1.12 m for the last 10 min (see below) |
| EKF height resets in the hold | 0 |
| Power, mean | 176 W |
| Energy used | 1,097 Wh |
| ESC temperature, max | 49 °C at the start, 45 °C settled; 0 ESC errors |
| Motor RPM, mean | M1 9.8k, M2 9.8k, M3 9.5k, M4 10.1k |
| CM4 | 83% mean CPU, 31% memory max, never throttled |

The tag error matched the 2026-11-10 run (8.4 cm mean, 16.5 cm p95) and held steady for six hours.

## Why the hold ended at 6 h 04 min

No pilot input and no RC loss: the flight bag shows the user intention still Offboard and `failsafe=True`.

1. On optical flow alone nothing measures absolute position, so the EKF's horizontal accuracy
   estimate (`eph`) grows the whole flight, about 2 m per hour. The tag held the aircraft within
   a few cm the whole time; `eph` only says the EKF can no longer vouch for its absolute position.
2. In flight, PX4 marks the local position invalid once `eph` exceeds 2.5 × `COM_POS_FS_EPH`
   (`estimatorCheck.cpp`, `was_valid ? required_accuracy * 2.5f`). With `COM_POS_FS_EPH 5.0`
   that limit is 12.5 m.
3. `eph` reached 12.50 m at 22:46:23.4. `local_position_invalid` and
   `offboard_control_signal_lost` came on together and PX4 fell back to Position
   (`COM_OBL_RC_ACT 0`). EKF flags, flow and range were healthy; the last hold chunk ended at 2 cm.
4. The script treated the mode change as the pilot taking over and stood down, so nothing landed
   the aircraft. It hovered in Position for 9 min until the pilot landed it.

Fixed after the run:

- `COM_POS_FS_EPH 25`: the limit moves to 62.5 m, about 30 h at this rate. It is in `airframes/dexi5.yaml`.
- `ch7_autotakeoff_tag0.py` lands on a PX4 failsafe, which it detects when `failsafe` is set while the
  user intention is still Offboard. A CH7 flip by the pilot still hands the aircraft back.
- The logger records `eph` (`samples.csv`: `eph`; `minutes.csv`: `eph_max_m`), and `tools/watch.sh`
  warns at 50 m.
- `eph` keeps its value until the flight controller restarts. Start long runs from a fresh power-up.

## Height drift

tag_nav holds one EKF height (D −1.50) for the whole flight. The rangefinder read 1.42 m at the start
and settled at 1.12 m after about 4 h. That is 30 cm, with most of it in the first 2 h. The EKF height
moved against the floor; the likely cause is the barometer (`EKF2_BARO_CTRL 1`, noise 15) following
air-pressure change while the terrain estimate (`EKF2_TERR_NOISE 0.5`) absorbs the difference.

## Setup changes from the 2026-12-16 attempt

- The 2026-12-16 hold read the tag at 2.0 m against a 1.62 m rangefinder (23% long). The cause was
  the tag size, not the camera calibration: the detector had 0.167 m and the black square is 145 mm.
  With 0.145 the tag range matched the rangefinder within 4%.
- `offboard_takeoff 1.25` is a 1.25 m climb from the ground. The rangefinder reads 0.15 m at rest, and
  the hold settled at 1.42 m on the rangefinder.
- Restarting the DEXI stack on DEXI-5 cut PX4's DDS link, so a power cycle followed. Change the stack
  on the ground and plan for the power cycle.

## Files

- `minutes.csv`, `samples.csv`, `report.txt`: companion logger, boot to after landing. These were
  recorded before `eph` was added.
- `report.html`: `python3 tools/build_report.py runs/2026-12-17_dexi5_tag1 --tag 1`.
- `params.txt`: PX4 parameters before the flight (`COM_POS_FS_EPH 5.0`).
- The flight bag (MCAP, about 11 GB) is on the CM4 under `/home/dexi/flight_bags/2026-12-17_163740/`.
  The flight controller ULog has not been pulled.

## For the next run

- Decide `COM_RCL_EXCEPT`: RC loss lands the aircraft in Offboard today.
- Hold height on the rangefinder, not the EKF height, so barometer drift cannot move it.
