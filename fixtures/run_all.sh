#!/usr/bin/env bash
# 一次跑完全部剔除收口夹具。
# 用法：  ./fixtures/run_all.sh
# 依赖：后端依赖可导入。若装在别处，先设 PYTHONPATH 指向它（如 PYTHONPATH=/opt/deps）。
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
fail=0
for f in erase_vanish erase_to_stash stash_recall_same_id peer_queue_safe \
         dequeue_while_erase kill_web_mid_erase; do
  echo "==================== $f ===================="
  if ! python3 "$HERE/$f.py"; then
    fail=1
  fi
  echo
done
if [ "$fail" -eq 0 ]; then echo "全部夹具通过"; else echo "有夹具失败"; fi
exit "$fail"
