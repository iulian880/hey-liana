#!/system/bin/sh
# The one moment in which the system of the Echo is changed: switch.sh on | off. install.py runs it as root
# from memory, after "adb remount". The last line it prints is DONE, or FAIL and why.
#
# In the system only one file is ever touched, /init.base.rc. Everything else is on /data. The file appears
# last and at once, so a power cut leaves the Echo either as it was or completely installed.

STATE=/data/misc/echolocal
HERE=$STATE/program
HOOK=/init.base.rc
MARK="# Put here by echo-dot-assist"

mount_of() {                            # type and options of what is mounted last at $1
    found=
    while read -r device point type options rest; do
        [ "$point" = "$1" ] && found="$type $options"
    done < /proc/mounts
    echo "$found"
}

# The system must be read-only again before the Echo restarts. The bootloader hands it to the next start on a
# read-only disk, where the journal of a system that was left open cannot be put in order: such an Echo does not start.
close() {
    sync
    for echod in $HERE/echod $HERE.new/echod; do
        [ ! -x $echod ] || $echod tools remount ro > /dev/null 2>&1
        closed && return
    done
    echo u > /proc/sysrq-trigger        # every storage at once, as a normal restart does it
    sleep 3
    closed
}

closed() {
    case "$(mount_of /)" in
        "ext4 ro,"*) return 0 ;;
    esac
    return 1
}

place_hook() {                          # with the rights and the label of /init.rc
    was=$(getenforce)
    setenforce 0                        # the rules of the Echo let nobody make a new file next to /init.rc
    cp $HERE/init.base.rc $HOOK.new && chown 0:2000 $HOOK.new && chmod 750 $HOOK.new \
        && chcon u:object_r:rootfs:s0 $HOOK.new && sync && cmp -s $HERE/init.base.rc $HOOK.new && mv $HOOK.new $HOOK
    placed=$?
    [ "$was" != Enforcing ] || setenforce 1
    return $placed
}

fail() {
    close
    echo "FAIL $*, system: $(mount_of /)"
    exit 1
}

[ "$(id -u)" = 0 ] || fail "not root"
[ "$(getprop ro.product.device)" = biscuit_puffin ] || fail "not an Echo Dot 2"
[ "$(getprop ro.build.version.incremental)" = 0013759592580 ] || fail "not the system this was checked on"
[ ! -s $HOOK ] || head -n 1 $HOOK | grep -q "^$MARK" || fail "$HOOK is not ours"
case "$(mount_of /)" in
    "ext4 rw,"*) ;;
    *) fail "the system cannot be written: $(mount_of /)" ;;
esac

case "$1" in
    on)
        [ -z "$(mount_of $STATE)" ] || fail "the trial is still running"
        for name in $HERE.new/echod $HERE.new/boot.sh $HERE.new/init.base.rc $STATE/psk $STATE/name; do
            [ -s $name ] || fail "$name is missing"
        done
        grep -q "^import $HOOK" /init.rc || fail "/init.rc does not read $HOOK"
        grep -q "^service ledcontroller " /system/etc/init/start_animation_noart.rc || fail "Amazon starts its lights in another way"
        chmod 700 $STATE $STATE/models $HERE.new $HERE.new/echod
        chmod 600 $STATE/psk $STATE/name $HERE.new/boot.sh $HERE.new/init.base.rc
        chmod 755 $HERE.new/*_animation.sh
        rm -rf $HERE.old $STATE/starts
        sync
        [ ! -d $HERE ] || mv $HERE $HERE.old || fail "putting the old program aside"
        mv $HERE.new $HERE || fail "putting the program in place"
        sync
        place_hook || { rm -f $HOOK.new; fail "writing $HOOK"; }
        ;;
    off)
        rm -f $HOOK $HOOK.new
        [ ! -e $HOOK ] || fail "$HOOK is still there"
        ;;
    *) fail "on or off?" ;;
esac
close
echo "DONE $1, system: $(mount_of /)"
