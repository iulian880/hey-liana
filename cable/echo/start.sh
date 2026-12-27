#!/system/bin/sh
# Starts EchoLocal's echod from the memory of the Echo. Nothing is installed and nothing in
# /system changes: a restart of the Echo, or pulling its cable, undoes all of it but an empty
# folder, $STATE, and the right time.
#
# cable.py puts this folder in $HERE and runs this file as root. The last line it prints is
# READY, or FAIL and why.

HERE=/mnt/echolocal                     # /mnt is memory on this system
STATE=/data/misc/echolocal              # the only place echod looks in; memory is mounted over it
PORT=6053
PORT_HEX=17A5

# What holds the microphones, the speaker, the lights, the buttons or Bluetooth, or talks to
# Amazon: the list EchoLocal 0.0.19 turns off, and ledcontroller, whose place echod takes.
SERVICES="ledcontroller mixer BTSinkPlayer btmanagerd blemesh_service puffin puffinmrmd ahe smarthomed
commsd shs amakit_server tokend provisionerd oobed_on_boot UdssCampSvc assetmgrd dacd uxeventd adepd
fosflags ace_metricd aceusagestatd usagestat_protod acedropboxd minerva_service trackerd logmgr
ace_coex_metric otad ace_otad halo-bssid-scan acebuttond aceinputmanager ace_sensorsd perfmonitord
perfrecoveryd factory-reset avahi-daemon neo-coordinator neo-init fireos-dha"

fail() {
    echo "FAIL $*"
    exit 1
}

mount_of() {                            # type and options of what is mounted last at $1
    found=
    while read -r device point type options rest; do
        [ "$point" = "$1" ] && found="$type $options"
    done < /proc/mounts
    echo "$found"
}

system_is_read_only() {
    case "$(mount_of /)" in
        "ext4 ro,"*) return 0 ;;
    esac
    return 1
}

listening() {
    cat /proc/net/tcp /proc/net/tcp6 2>/dev/null | grep -q ":$PORT_HEX [0-9A-F]*:0000 0A "
}

runs() {                                # is the process whose number is in $HERE/$1 still $HERE/$2?
    read -r pid < $HERE/$1 && grep -q "$HERE/$2" /proc/$pid/cmdline
} 2>/dev/null

stop_services() {
    for service in $SERVICES; do
        case "$(getprop init.svc.$service)" in
            "" | stopped) ;;
            *) setprop ctl.stop $service ;;
        esac
    done
}

broken() {                              # is the last thing echod said about $1 that it could not open it?
    case "$(grep "service=$1 " $HERE/echod.log | tail -n 1)" in
        *unavailable* | *"could not be"* | *failed*) return 0 ;;
    esac
    return 1
}

why() {                                 # the end of echod's own log, then FAIL
    tail -n 15 $HERE/echod.log
    fail "$*"
}

[ "$(id -u)" = 0 ] || fail "not root"
[ "$(getprop ro.product.device)" = biscuit_puffin ] || fail "not an Echo Dot 2"
[ "$(getprop ro.build.version.incremental)" = 0013759592580 ] || fail "not the system this was checked on"
read -r up rest < /proc/uptime          # sys.boot_completed is 1 long before the last of $SERVICES has started
[ "${up%%.*}" -ge 120 ] || fail "the Echo started only ${up%%.*} s ago; it needs 120"
system_is_read_only || fail "the system is not read-only: $(mount_of /)"
[ ! -e /system/app/echod ] || fail "EchoLocal is installed on this Echo"
case "$(mount_of /mnt)" in
    tmpfs*) ;;
    *) fail "/mnt is not memory" ;;
esac

if listening; then                      # a second start changes nothing
    echo "READY already"
    exit 0
fi
runs start.pid start.sh && fail "an earlier start is still at work; try again in a minute"
echo $$ > $HERE/start.pid

if ! runs echod.pid echod; then         # one that is still coming up is waited for, never doubled
    case "$(mount_of $STATE)" in
        tmpfs*) ;;
        *)
            [ -z "$(ls -A $STATE 2>/dev/null)" ] || fail "$STATE already holds something"
            mkdir -p $STATE && mount -t tmpfs -o mode=0700,size=48m tmpfs $STATE || fail "no memory for $STATE"
            ;;
    esac
    case "$(mount_of $STATE)" in
        tmpfs*) ;;
        *) fail "$STATE is not memory" ;;
    esac
    mkdir -p $STATE/models && cp $HERE/models/* $STATE/models/ && cp $HERE/name $HERE/psk $STATE/ || fail "copying the settings"
    chmod 600 $STATE/psk

    # echod replaces these two scripts in /system when their text is not the one it expects. Showing
    # it that text is what keeps it from making the system writable.
    for name in start_animation.sh stop_animation.sh; do
        cmp -s $HERE/$name /system/bin/$name || mount -o bind $HERE/$name /system/bin/$name
        cmp -s $HERE/$name /system/bin/$name || fail "could not cover /system/bin/$name"
    done

    # EchoLocal is only used on systems like this; it lasts until the restart. Without it echod still
    # runs in the domain of this shell, which is permissive by itself.
    setenforce 0
    [ "$(getenforce)" = Permissive ] || echo "NOTE SELinux stays $(getenforce)"
    setprop service.adb.tcp.port -1         # echod wants adb on the cable only; done here, it need not restart adbd

    stop_services
    sleep 1

    chmod 755 $HERE/echod
    setprop echolocal.state ""
    setsid $HERE/echod > $HERE/echod.log 2>&1 < /dev/null &
    echo $! > $HERE/echod.pid
fi

tries=0
until listening; do
    tries=$((tries + 1))
    sleep 1
    runs echod.pid echod || why "echod stopped by itself"
    [ $tries -le 40 ] || why "echod does not listen on $PORT"
done

stop_services                           # whatever started meanwhile
wait=0
while [ $wait -lt 10 ] && { broken capture || broken speaker || broken buttons; }; do
    wait=$((wait + 1))
    sleep 1
done
for part in capture speaker buttons; do
    broken $part && { echo "NOTE not working: $part"; grep "service=$part " $HERE/echod.log | tail -n 1; }
done
for service in $SERVICES; do
    [ "$(getprop init.svc.$service)" = running ] && echo "NOTE still running: $service"
done
system_is_read_only || fail "the system became writable: $(mount_of /)"
echo "READY after $tries s"
