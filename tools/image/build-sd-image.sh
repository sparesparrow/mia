#!/usr/bin/env bash
# Build the MIA Raspberry Pi SD card image: the pinned Raspberry Pi OS Lite image plus the secret-free overlay.
# No root, loop device or mount needed: the FAT boot partition is edited with mtools and the ext4 root with debugfs.
# usage: build-sd-image.sh <tag> [out-dir]          e.g. build-sd-image.sh v2.3.2 dist
# needs: curl xz sfdisk python3 mtools e2fsprogs (debugfs, e2fsck)
# env:   BASE_IMAGE_XZ=<local file>  use a cached copy of the base image (its SHA256 is still checked)
#        GITHUB_REPOSITORY           repository the Pi installs from (default sparesparrow/mia)
set -Eeuo pipefail

here=$(cd "$(dirname "$0")" && pwd)
ref=${1:?usage: build-sd-image.sh <tag> [out-dir]}
out=${2:-dist}
repo=${GITHUB_REPOSITORY:-sparesparrow/mia}
# shellcheck source=base-image.env
. "$here/base-image.env"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
log() { echo "[build-sd-image] $*"; }

xz_file=${BASE_IMAGE_XZ:-$work/base.img.xz}
if [ -z "${BASE_IMAGE_XZ:-}" ]; then
  log "download $BASE_URL"
  curl --http1.1 -fsSL --retry 5 --retry-delay 3 -C - -o "$xz_file" "$BASE_URL"
fi
echo "$BASE_SHA256  $xz_file" | sha256sum -c - >/dev/null || { log "base image SHA256 mismatch"; exit 1; }
img=$work/mia.img
xz -dc "$xz_file" > "$img"

# partition offsets in bytes
read -r boot_off root_off < <(sfdisk -J "$img" | python3 -c '
import json, sys
p = json.load(sys.stdin)["partitiontable"]["partitions"]
print(p[0]["start"] * 512, p[1]["start"] * 512)')
log "boot partition at $boot_off, root at $root_off"

# 1. boot partition (FAT): cloud-init seed and the provisioning template
export MTOOLS_SKIP_CHECK=1
for f in user-data network-config meta-data mia-provision.conf.example; do
  mcopy -o -i "$img@@$boot_off" "$here/overlay/$f" "::$f"
done

# 2. root filesystem (ext4): installer, provisioning, units and the source pin, so they exist before cloud-init runs
printf 'https://github.com/%s %s\n' "$repo" "$ref" > "$work/SOURCE"
cat > "$work/cmds" <<E2
mkdir /var/lib/mia-setup
sif /var/lib/mia-setup mode 040755
sif /var/lib/mia-setup uid 0
sif /var/lib/mia-setup gid 0
write $work/SOURCE /var/lib/mia-setup/SOURCE
write $here/overlay/mia-install.sh /usr/local/sbin/mia-install
write $here/overlay/mia-provision.py /usr/local/sbin/mia-provision
write $here/overlay/mia-firstboot.service /etc/systemd/system/mia-firstboot.service
write $here/overlay/mia-provision.service /etc/systemd/system/mia-provision.service
symlink /etc/systemd/system/multi-user.target.wants/mia-firstboot.service /etc/systemd/system/mia-firstboot.service
symlink /etc/systemd/system/sysinit.target.wants/mia-provision.service /etc/systemd/system/mia-provision.service
symlink /etc/systemd/system/multi-user.target.wants/ssh.service /usr/lib/systemd/system/ssh.service
E2
for f in /var/lib/mia-setup/SOURCE /etc/systemd/system/mia-firstboot.service /etc/systemd/system/mia-provision.service; do
  printf 'sif %s mode 0100644\n' "$f" >> "$work/cmds"
done
for f in /usr/local/sbin/mia-install /usr/local/sbin/mia-provision; do
  printf 'sif %s mode 0100755\n' "$f" >> "$work/cmds"
done
for f in /var/lib/mia-setup/SOURCE /usr/local/sbin/mia-install /usr/local/sbin/mia-provision \
         /etc/systemd/system/mia-firstboot.service /etc/systemd/system/mia-provision.service; do
  printf 'sif %s uid 0\nsif %s gid 0\n' "$f" "$f" >> "$work/cmds"
done
debugfs -w -f "$work/cmds" "$img?offset=$root_off" > "$work/debugfs.log" 2>&1 || { cat "$work/debugfs.log"; exit 1; }
if grep -E "^(write|mkdir|symlink|sif).*(: |Ext2)" "$work/debugfs.log" | grep -iE "error|not found|exists|cannot" ; then
  log "debugfs reported a problem"; exit 1
fi

# 3. checks on the result
e2fsck -fn "$img?offset=$root_off" >/dev/null || { log "root filesystem check failed"; e2fsck -fn "$img?offset=$root_off" | tail -20; exit 1; }
mkdir -p "$work/check/boot" "$work/check/root"
mcopy -s -i "$img@@$boot_off" ::user-data ::network-config ::meta-data ::mia-provision.conf.example "$work/check/boot/"
debugfs -R "rdump /usr/local/sbin $work/check/root" "$img?offset=$root_off" >/dev/null 2>&1
debugfs -R "rdump /var/lib/mia-setup $work/check/root" "$img?offset=$root_off" >/dev/null 2>&1
debugfs -R "rdump /etc/systemd/system $work/check/root" "$img?offset=$root_off" >/dev/null 2>&1
for need in "$work/check/boot/user-data" "$work/check/root/sbin/mia-install" "$work/check/root/sbin/mia-provision" "$work/check/root/mia-setup/SOURCE"; do
  [ -s "$need" ] || { log "missing in image: ${need#"$work/check/"}"; exit 1; }
done
grep -qx "https://github.com/$repo $ref" "$work/check/root/mia-setup/SOURCE" || { log "SOURCE pin wrong"; exit 1; }
# give the dumped scripts their source extensions, so the scanner treats them as code
mv "$work/check/root/sbin/mia-install" "$work/check/root/sbin/mia-install.sh"
mv "$work/check/root/sbin/mia-provision" "$work/check/root/sbin/mia-provision.py"
# the dump holds the whole of /etc/systemd/system; only the MIA files this build added are scanned
find "$work/check/root/system" -mindepth 1 ! -name "mia-*.service" -delete 2>/dev/null || true
"$here/scan-secrets.sh" "$work/check" "$here/overlay"

# 4. compress
version=${ref#v}
mkdir -p "$out"
dest=$out/mia-rpi-sd-$version.img.xz
log "compress to $dest"
xz -T0 -6 -c "$img" > "$dest"
ls -la "$dest"
