FROM docker.io/library/nginx@sha256:e9eaa7298465eab06d618c51556fdcf3fb5061f9ff40bd28ee898fbd7ee7f900

ARG QUALIFICATION_REVISION

RUN set -eu; \
    test "$(cut -d. -f1-2 /etc/alpine-release)" = "3.24"; \
    printf '%s\n' \
      'https://dl-cdn.alpinelinux.org/alpine/v3.24/main' \
      'https://dl-cdn.alpinelinux.org/alpine/v3.24/community' \
      > /etc/apk/repositories; \
    awk '
      /^[[:space:]]*#/ || NF == 0 { next }
      {
        parts = split($1, segment, "/")
        if (segment[1] != "https:" || segment[2] != "" || segment[3] == "" || \
            segment[4] != "alpine" || segment[5] != "v3.24" || \
            (segment[6] != "main" && segment[6] != "community") || \
            (parts != 6 && !(parts == 7 && segment[7] == ""))) exit 1
        count++
      }
      END { if (count == 0) exit 1 }
    ' /etc/apk/repositories; \
    apk add --no-cache --upgrade \
      'busybox>=1.37.0-r32' \
      'busybox-binsh>=1.37.0-r32' \
      'ssl_client>=1.37.0-r32' \
      'libcrypto3>=3.5.10-r0' \
      'libssl3>=3.5.10-r0'; \
    package_floor() { \
      package="$1"; minimum="$2"; \
      version="$(awk -v wanted="$package" 'BEGIN { RS=""; FS="\n" } { name=""; version=""; for (i=1; i<=NF; i++) { if (substr($i,1,2)=="P:") name=substr($i,3); else if (substr($i,1,2)=="V:") version=substr($i,3) } if (name==wanted) { matches++; found=version } } END { if (matches==1 && found!="") print found; else exit 1 }' /lib/apk/db/installed)"; \
      comparison="$(apk version -t "$version" "$minimum")"; \
      if [ "$comparison" != "=" ] && [ "$comparison" != ">" ]; then echo "$package is below required security floor" >&2; exit 1; fi; \
      printf '%s=%s (%s %s)\n' "$package" "$version" "$comparison" "$minimum"; \
    }; \
    package_floor busybox 1.37.0-r32; \
    package_floor busybox-binsh 1.37.0-r32; \
    package_floor ssl_client 1.37.0-r32; \
    package_floor libcrypto3 3.5.10-r0; \
    package_floor libssl3 3.5.10-r0

LABEL org.opencontainers.image.title="HardwareStatus qualified Nginx Alpine slim" \
      org.opencontainers.image.source="https://github.com/404404/HardwareStatus" \
      org.opencontainers.image.revision="$QUALIFICATION_REVISION" \
      org.opencontainers.image.base.name="docker.io/library/nginx" \
      org.opencontainers.image.base.digest="sha256:e9eaa7298465eab06d618c51556fdcf3fb5061f9ff40bd28ee898fbd7ee7f900" \
      org.opencontainers.image.platform="linux/amd64"
