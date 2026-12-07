# sourced by run.sh, grade.py (via bash -c) and judge.py. sbx WORKDIR PXDIR [extra bwrap args...] -- CMD...
# A fresh namespace for everything (pid, ipc, uts, net, user, cgroup): only /usr (+ /bin,/lib symlinks), a few /etc files,
# fresh /proc /dev /tmp, a tmpfs HOME at /home/eval, WORKDIR read-write at /work, and (if PXDIR is not -) the proxy socket
# folder at /run/px. Nothing of the owner's home, the eval folder, other runs or the real repo is mounted.
SBX_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
sbx() {
  local wd=$1 px=$2; shift 2
  local a=(--unshare-all --die-with-parent --new-session --clearenv
    --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib /lib64 --symlink usr/bin /sbin
    --ro-bind /etc/passwd /etc/passwd --ro-bind /etc/group /etc/group --ro-bind /etc/hosts /etc/hosts
    --ro-bind /etc/nsswitch.conf /etc/nsswitch.conf --ro-bind /etc/ssl /etc/ssl --ro-bind /etc/ca-certificates /etc/ca-certificates
    --ro-bind /etc/localtime /etc/localtime
    --proc /proc --dev /dev --tmpfs /tmp --tmpfs /home --dir /home/eval --chmod 0700 /home/eval
    --bind "$wd" /work --chdir /work --ro-bind "$SBX_DIR/bridge.py" /opt/bridge.py
    --setenv HOME /home/eval --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 --setenv TERM dumb --setenv TMPDIR /tmp)
  [ "$px" = - ] || a+=(--bind "$px" /run/px --setenv HTTPS_PROXY http://127.0.0.1:3128 --setenv HTTP_PROXY http://127.0.0.1:3128
    --setenv https_proxy http://127.0.0.1:3128 --setenv http_proxy http://127.0.0.1:3128 --setenv NO_PROXY "")
  while [ "$1" != -- ]; do a+=("$1"); shift; done; shift
  bwrap "${a[@]}" -- "$@"
}
# pxstart PXDIR LOG HOSTS... : start the host proxy for one sandbox; sets PXPID
pxstart() { local d=$1 l=$2; shift 2; python3 "$SBX_DIR/proxy.py" "$d/sock" "$l" "$@" & PXPID=$!
  for _ in $(seq 50); do [ -S "$d/sock" ] && return 0; sleep 0.1; done; echo "proxy did not start" >&2; return 1; }
