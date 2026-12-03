#!/bin/sh
# Read-only pair validation shared by deployment and boot recovery.
# Call gateway_profile DIRECTORY ORIGINAL|PATCHED TARGETS_TSV.
gateway_profile(){
    profile_dir=$1
    profile_state=$2
    profile_targets=$3
    case "$profile_state" in ORIGINAL|PATCHED):;;*)return 1;;esac
    for profile_name in http-gateway http-gateway-b2b; do
        [ -f "$profile_dir/$profile_name" ] && [ ! -L "$profile_dir/$profile_name" ] || return 1
    done
    profile_b2c=$(sha256sum "$profile_dir/http-gateway") || return 1
    profile_b2c=${profile_b2c%% *}
    profile_b2b=$(sha256sum "$profile_dir/http-gateway-b2b") || return 1
    profile_b2b=${profile_b2b%% *}
    GATEWAY_PROFILE=$(awk -v b2c="$profile_b2c" -v b2b="$profile_b2b" -v state="$profile_state" '
        /^[[:space:]]*#/ || NF==0 {next}
        {hashes[$2,$1]=(state=="ORIGINAL" ? $3 : $4); variants[$2]=1}
        END {
            count=0
            for (variant in variants) {
                if (hashes[variant,"http-gateway"]==b2c && hashes[variant,"http-gateway-b2b"]==b2b) {
                    selected=variant; count++
                }
            }
            if (count!=1) exit 1
            print selected
        }' "$profile_targets") || return 1
}
