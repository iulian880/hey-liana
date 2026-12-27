#!/system/bin/sh
# init runs this at every start of the Echo, in the place of Amazon's ledcontroller: see /init.base.rc.
# It prepares what echod needs and then becomes echod. If echod ever stops, init runs this again.

STATE=/data/misc/echolocal
HERE=$STATE/program
STARTS=$STATE/starts

say() {
    log -t echolocal "boot.sh: $*"
}

rest() {                                # no echod until the next start; adb and the rest of the Echo stay on
    say "$*"
    setprop echolocal.state "resting: $*"
    setprop ctl.stop ledcontroller      # init ends this script here
    sleep 60
    exit
}

remember() {                            # how many short runs came in a row
    echo $1 > $STARTS.new && mv $STARTS.new $STARTS
}

# The fuse. After five runs in a row that did not last two minutes, because echod stopped or because the
# whole Echo restarted, echod stays off until the next start of the Echo.
short=
[ -f $STARTS ] && read -r short < $STARTS
case "$short" in
    "" | *[!0-9]*) short=0 ;;
esac
short=$((short + 1))
if [ $short -gt 5 ]; then
    remember 0
    rest "five short runs in a row"
fi
remember $short
sync
( (sleep 120; remember 0) & )

[ -s $STATE/psk ] || rest "no key"      # without one echod lets anybody in the house listen

setenforce 0                            # what EchoLocal is made for; init turned it on a moment ago
setprop service.adb.tcp.port -1         # adb on the cable only

# echod replaces these two scripts of the system when their text is not the one it expects. Showing it that
# text keeps the system as it is.
for name in start_animation.sh stop_animation.sh; do
    cmp -s $HERE/$name /system/bin/$name || mount -o bind $HERE/$name /system/bin/$name
    cmp -s $HERE/$name /system/bin/$name || { say "could not cover $name"; exit 1; }
done

# Amazon's firewall goes first. Its script does not wait for its turn: a rule of echod's at the same moment
# makes it skip one of its own, and then the Echo cannot answer on Wi-Fi (EchoLocal issue 223).
tries=0
until [ "$(getprop init.svc.def_firewall)" = stopped ]; do
    tries=$((tries + 1))
    [ $tries -le 60 ] || { say "the firewall did not finish"; break; }
    sleep 1
done
iptables -C OUTPUT -o wlan0 -j ACCEPT 2> /dev/null || iptables -A OUTPUT -o wlan0 -j ACCEPT

# The label of the adb shell, where echod was tried first. It changes on the way through sh, because from
# /data, which is mounted nosuid, a program cannot start with another label than the one that starts it.
say "run $short, after $tries s"
exec runcon u:r:su:s0 /system/bin/sh -c "exec $HERE/echod"
