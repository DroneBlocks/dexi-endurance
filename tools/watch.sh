#!/bin/bash
# Read-only run watcher, polled once a minute from a laptop. Exits with an ALERT line when the aircraft
# leaves Offboard after flying, the tag is under 60% visible or p95 error over 60 cm two minutes running,
# p95 over 100 cm, height under 0.90 m, eph over 50 m (PX4 drops Offboard at 2.5 x COM_POS_FS_EPH), or
# the aircraft stops answering. Changes nothing on the aircraft.
#   DEXI_HOST=dexi-295d.local [CAM_HOST=<rtsp camera host>] [WATCH_DIR=dir] tools/watch.sh
# CAM_HOST: optional MediaMTX host; a frame from its `cam` and `cam1` streams is saved every 10 min.
D=${WATCH_DIR:-$HOME/_dev/dexi-endurance/watch};  mkdir -p $D/cm5_snaps; i=0; low=0; hi=0
while true; do
  L=$(sshpass -p dexi ssh -o StrictHostKeyChecking=no -o ConnectTimeout=8 dexi@${DEXI_HOST:?set DEXI_HOST} 'tail -1 $(ls -td /home/dexi/endurance/*/ | head -1)minutes.csv' 2>/dev/null)
  if [ -z "$L" ]; then echo "$(date +%T) ALERT: drone unreachable"; exit 2; fi
  IFS=, read -r min clk air modes off tag em er ep emax rng rest <<<"$L"
  eph=${L##*,}
  echo "$(date +%T) min $min air ${air}s $modes tag $tag% err $em/$ep cm rng $rng eph $eph" >> $D/watch.log
  # PX4 drops Offboard at eph > 2.5 x COM_POS_FS_EPH (25 -> 62.5 m): warn at 50 m
  awk "BEGIN{exit !($eph+0 > 50)}" 2>/dev/null && { echo "ALERT eph $eph m (Offboard drops at 62.5): $L"; exit 8; }
  [ "$modes" = "Offboard" ] && flown=1
  [ "${flown:-0}" = 1 ] && [ "$modes" != "Offboard" ] && { echo "ALERT min $min modes=$modes: $L"; exit 3; }
  [ "${flown:-0}" = 1 ] || { sleep 60; continue; }
  awk "BEGIN{exit !($rng < 0.90)}" && { echo "ALERT height $rng m: $L"; exit 7; }
  [ "${tag%.*}" -lt 60 ] && low=$((low+1)) || low=0
  [ $low -ge 2 ] && { echo "ALERT tag visible <60% two minutes running: $L"; exit 4; }
  [ "${ep%.*}" -gt 60 ] 2>/dev/null && hi=$((hi+1)) || hi=0
  [ $hi -ge 2 ] && { echo "ALERT p95 >60 cm two minutes running ($ep): $L"; exit 5; }
  [ "${ep%.*}" -gt 100 ] 2>/dev/null && { echo "ALERT p95 $ep cm: $L"; exit 6; }
  if [ -n "${CAM_HOST:-}" ] && [ $((i % 10)) -eq 0 ]; then t=$(date +%H%M); for p in cam cam1; do ffmpeg -loglevel error -y -rtsp_transport tcp -i rtsp://$CAM_HOST:8554/$p -frames:v 1 $D/cm5_snaps/${t}_$p.jpg; done; fi
  i=$((i+1)); sleep 60
done
