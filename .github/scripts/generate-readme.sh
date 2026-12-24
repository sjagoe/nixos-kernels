#!/usr/bin/env bash

replacement="$(jq -er .nodes.nixpkgs.original.ref < flake.lock)"
cat < .github/README.header.md | sed "s/UPSTREAM/$replacement/g"
cat <<'EOF'

## Included kernels

This project provides the following kernels:

| description | version | arch | package name |
|-------------|---------|------|--------------|
EOF

packages="$(nix eval --json .#packages)"

mapfile -t archs < <(echo "$packages" | jq -er '. | keys | .[]')

is_lts() {
    local version="$1"
    local release=
    release="$(cut -d '.' -f 1 <<< "$version")"."$(cut -d '.' -f 2 <<< "$version")"
    if ! jq -er --arg release "$release" '.lts | contains([$release])' < kernels.json >/dev/null; then
        return 1
    fi
    return 0
}

description() {
    kernel="$1"
    version="$2"
    if [[ "${kernel}" =~ surface ]]; then
        echo "Linux v$version with surface-linux patches applied"
    else
        if is_lts "$version"; then
            echo "Linux LTS v$version"
        else
            echo "Linux stable v$version"
        fi
    fi
}

for arch in "${archs[@]}"; do
    mapfile -t kernels < <(echo "$packages" | jq -er --arg arch "$arch" '.[$arch] | keys | .[]')
    for kernel in "${kernels[@]}"; do
        version="$(nix eval --json ".#packages.$arch.$kernel.version" | jq -er .)"
        desc="$(description "$kernel" "$version")"
        echo "| $desc | "'`'"$version"'`'" | "'`'"$arch"'`'" | "'`'"$kernel"'`'" |"
    done
done
