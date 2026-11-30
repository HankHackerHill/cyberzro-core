#!/usr/bin/env bash
# This fixture needs a disposable GitHub-hosted VM. It refuses an existing inventory.
set -euo pipefail
[[ ${RUNNER_ENVIRONMENT:-} == github-hosted && ${GITHUB_ACTIONS:-} == true && $EUID -eq 0 ]]
root=$(cd "$(dirname "$0")/../../.." && pwd)
fixture="$root/security/tests/bridge_ci"
uuid=$(cat /proc/sys/kernel/random/uuid)
suffix=${uuid:0:7}
bridge=czb$suffix
uplink=czv$suffix
peer=czp$suffix
space=czns$suffix
domain=cz-containment-$uuid
inventory=/etc/cyberzro
engagement=CZ-2099-CITEST
image=$(mktemp -d /var/lib/libvirt/images/cz-bridge-ci.XXXXXXXX)
owned_inventory=0 owned_bridge=0 owned_peer=0 owned_space=0 owned_domain=0
filter_to_guest=0 filter_from_guest=0
peer_rule() {
  local operation=$1 input=$2 output=$3 source=$4 destination=$5 port_flag=$6
  iptables -w "$operation" FORWARD -m physdev --physdev-is-bridged --physdev-in "$input" \
    --physdev-out "$output" -s "$source" -d "$destination" -p tcp "$port_flag" 19004 -j ACCEPT
}
virsh_local() { virsh --connect qemu:///system "$@"; }
cleanup() {
  if (( filter_to_guest )); then peer_rule -D "$uplink" "$tap" 192.0.2.1 192.0.2.2 --dport; fi
  if (( filter_from_guest )); then peer_rule -D "$tap" "$uplink" 192.0.2.2 192.0.2.1 --sport; fi
  if (( owned_domain )); then
    virsh_local destroy "$uuid" >/dev/null 2>&1 || true
    virsh_local undefine "$uuid" >/dev/null || true
  fi
  if (( owned_space )); then ip netns del "$space"; fi
  if (( owned_peer )); then ip link del "$uplink" 2>/dev/null || true; fi
  if (( owned_bridge )); then ip link del "$bridge"; fi
  if (( owned_inventory )); then rm -f "$inventory/engagement-vms.json"; rmdir "$inventory"; fi
  rm -rf -- "$image"
}
trap cleanup EXIT
mkdir -m 700 "$inventory"
owned_inventory=1
(umask 077; printf '{"%s":"%s"}\n' "$engagement" "$uuid" > "$inventory/engagement-vms.json")
chmod 755 "$image"
install -m 644 "$root/security/controls/contain_vm.py" "$image/contain_vm.py"
kernel=$(find /boot -maxdepth 1 -name 'vmlinuz-*-generic' | sort -V | tail -1)
test -f "$kernel"
version=${kernel#/boot/vmlinuz-}
install -m 644 "$kernel" "$image/kernel"
ram="$image/root"
mkdir -p "$ram"/{bin,dev,proc,sys}
mknod "$ram/dev/console" c 5 1
mknod "$ram/dev/null" c 1 3
cp "$(command -v busybox)" "$ram/bin/busybox"
ln -s busybox "$ram/bin/sh"
gcc -static -O2 -Wall -Wextra -Werror "$fixture/guest-echo.c" -o "$ram/bin/fixture-echo"
modprobe --show-depends --set-version "$version" e1000 > "$image/drivers"
index=0
while read -r action module rest; do
  [[ $action == insmod ]] || continue
  printf -v destination '%s/driver-%03d.ko' "$ram" "$index"
  case "$module" in
    *.zst) zstd -dc "$module" > "$destination";;
    *.xz) xz -dc "$module" > "$destination";;
    *.gz) gzip -dc "$module" > "$destination";;
    *) cp "$module" "$destination";;
  esac
  index=$((index+1))
done < "$image/drivers"
cat > "$ram/init" <<'INIT'
#!/bin/sh
set -eu
/bin/busybox mount -t proc proc /proc
/bin/busybox mount -t sysfs sysfs /sys
for f in /driver-*.ko; do
  if [ -f "$f" ]; then /bin/busybox insmod "$f"; fi
done
/bin/busybox ifconfig eth0 192.0.2.2 netmask 255.255.255.252 up
exec /bin/fixture-echo
INIT
chmod 755 "$ram/init"
(cd "$ram" && find . -print0 | cpio --null --quiet -o -H newc | gzip -1) > "$image/initrd"
chmod 644 "$image/initrd"
ip link add "$bridge" type bridge
owned_bridge=1
ip link set "$bridge" up
ip netns add "$space"
owned_space=1
ip link add "$uplink" type veth peer name "$peer"
owned_peer=1
ip link set "$peer" netns "$space"
ip link set "$uplink" master "$bridge"
ip link set "$uplink" up
ip -n "$space" link set lo up
ip -n "$space" link set "$peer" up
ip -n "$space" addr add 192.0.2.1/30 dev "$peer"
mac=52:54:00:cc:42:02
cat > "$image/domain.xml" <<XML
<domain type="qemu"><name>$domain</name><uuid>$uuid</uuid><memory unit="MiB">512</memory><vcpu>1</vcpu>
<os><type arch="x86_64" machine="pc">hvm</type><kernel>$image/kernel</kernel><initrd>$image/initrd</initrd>
<cmdline>rdinit=/init net.ifnames=0 console=ttyS0 panic=0</cmdline></os>
<devices><interface type="bridge"><mac address="$mac"/><source bridge="$bridge"/><model type="e1000"/></interface>
<serial type="pty"/><memballoon model="none"/></devices></domain>
XML
if virsh_local dominfo "$uuid" >/dev/null 2>&1 || virsh_local dominfo "$domain" >/dev/null 2>&1; then exit 1; fi
virsh_local define "$image/domain.xml"
owned_domain=1
virsh_local start "$uuid"
# Only our peer and the single guest tap may be on this bridge.
tap=$(virsh_local domiflist "$uuid" | awk -v mac="$mac" '$5 == mac {print $1}')
test -n "$tap"
expected=$(printf '%s\n' "$uplink" "$tap" | sort)
actual=$(find "/sys/class/net/$bridge/brif" -mindepth 1 -maxdepth 1 -printf '%f\n' | sort)
[[ $actual == "$expected" ]]
# Some hosted images send bridged frames through Docker's FORWARD chain. Permit only
# the two fixture ports, addresses and application port; leave host policies intact.
if [[ $(sysctl -n net.bridge.bridge-nf-call-iptables 2>/dev/null || true) == 1 ]]; then
  peer_rule -I "$uplink" "$tap" 192.0.2.1 192.0.2.2 --dport
  filter_to_guest=1
  peer_rule -I "$tap" "$uplink" 192.0.2.2 192.0.2.1 --sport
  filter_from_guest=1
fi
ip netns exec "$space" /usr/bin/python3 -I "$fixture/probe.py" "$uuid" "$mac" "$bridge" "$engagement" "$image/contain_vm.py"
