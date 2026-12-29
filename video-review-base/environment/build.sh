set -eu
# Fixed release checked against upstream checksums.txt. No credentials at build time.
test "$(uname -m)" = x86_64
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
if curl -fsSL --connect-timeout 5 --max-time 15 https://github.com/volcengine/mediakit-cli/releases/download/v0.2.2/mediakit-cli_0.2.2_linux_amd64.tar.gz -o "$d/cli.tgz"; then
    printf '%s  %s\n' 95d7abdb78d40327c2fd2105051fa917ad47dda465405c203e1ec985727c1286 "$d/cli.tgz" | sha256sum -c -
    tar -xzf "$d/cli.tgz" -C "$d" mediakit-cli
else
    # Same upstream tag; avoid depending on GitHub release redirects on every cold build.
    src=github.com/volcengine/mediakit-cli
    for proxy in https://goproxy.cn https://proxy.golang.org; do
        if curl -fsSL --connect-timeout 5 --max-time 20 "$proxy/$src/@v/v0.2.2.zip" -o "$d/src.zip"; then break; fi
    done
    printf '%s  %s\n' 290da786e8ce54142ec12512a7d908903be2d31424551cdbe50b480d5f8840be "$d/src.zip" | sha256sum -c -
    python3 -m zipfile -e "$d/src.zip" "$d"
    (cd "$d/$src@v0.2.2" && CGO_ENABLED=0 GOPROXY='https://goproxy.cn|https://proxy.golang.org' go build -trimpath -ldflags '-s -w -X mediakit-cli/internal/build.Version=0.2.2' -o "$d/mediakit-cli" ./cmd/mediakit)
fi
install -m 755 "$d/mediakit-cli" /usr/local/bin/mediakit-cli
mediakit-cli --version
ffmpeg -version >/dev/null
ffprobe -version >/dev/null
