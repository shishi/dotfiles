#!/usr/bin/env bash
ev=${1:?}
cat > /dev/null
out=$ev/procs-at-stop.tsv
skip=" $$ "
p=$$
while [ "$p" -gt 1 ]; do
  p=$(awk '{print $4}' "/proc/$p/stat" 2>/dev/null) || break
  [ -n "$p" ] || break
  skip="$skip$p "
done
if [ ! -r /proc/1/stat ]; then
  echo "# error: cannot read /proc" > "$out"
  exit 0
fi
{
  for dir in /proc/[0-9]*; do
    pid=${dir#/proc/}
    case $skip in *" $pid "*) continue ;; esac
    [ -r "$dir/cmdline" ] || continue
    args=$(tr '\0' ' ' < "$dir/cmdline" 2>/dev/null) || continue
    printf '%s\t%s\t%s\n' "$pid" "$(cat "$dir/comm" 2>/dev/null)" "$args"
  done
} > "$out"
exit 0
