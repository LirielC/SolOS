#!/usr/bin/env bash
# Test an in-place upgrade on a private file, never a block device.
set -euo pipefail
base=${SOL_BUILD:-$HOME/solbuild}
export PATH=$base/stage/usr/bin:$base/stage/usr/sbin:$PATH
original=$1
release=$2
[[ -f $original && -f $release ]]
dir=$(mktemp -d "$base/upgrade-test.XXXXXXXX")
echo "$dir"
echo "fc9b6f2b8ee8571ef1d9f45251cb6b7349ba0c8ed522b0a8a56c8f954575c2dd  $original" | sha256sum -c -
cp --sparse=always "$original" "$dir/disk.img"
img=$dir/disk.img
dd if="$img" of="$dir/data" bs=1M skip=1537 count=1024 conv=sparse status=none
python3 - "$dir/sol.db" <<'PY'
import sqlite3,sys
db=sqlite3.connect(sys.argv[1])
db.executescript("""
CREATE TABLE chat(model TEXT,q TEXT,a TEXT);
CREATE TABLE settings(k TEXT PRIMARY KEY,v TEXT);
INSERT INTO settings VALUES ('layers','12');
INSERT INTO chat VALUES ('qwen2.5-0.5b-instruct-q4_k_m.gguf','Upgrade 0.1','SOL-7429');
""")
db.close()
PY
debugfs -w -f - "$dir/data" <<EOF
write $dir/sol.db /sol.db
set_inode_field /sol.db uid 1000
set_inode_field /sol.db gid 1000
EOF
dd if="$dir/data" of="$img" bs=1M seek=1537 conv=notrunc status=none
hash_data() {
    dd if="$img" bs=1M skip=1537 count=1024 status=none | sha256sum
}
before=$(hash_data)
mcopy -o -i "$img@@1048576" "$release" ::EFI/BOOT/BOOTX64.EFI
mcopy -i "$img@@1048576" ::EFI/BOOT/BOOTX64.EFI - | cmp - "$release"
[[ $(hash_data) == "$before" ]]
sfdisk --verify "$img"
echo "ESP updated, data partition byte-identical"
bash scripts/console-test.sh upgraded "$img" "${DELAY:-170}"
