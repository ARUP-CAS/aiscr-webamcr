#!/bin/bash

# Sdílené názvy obrazů pro nasazení a následnou kontrolu služby.
set_deployment_images() {
    case "$1" in
        dockerhub) image_prefix="aiscr/webamcr" ;;
        github) image_prefix="ghcr.io/arup-cas/aiscr-webamcr" ;;
        *) echo "Invalid image source: $1" >&2; return 1 ;;
    esac
    export amcr_image="${image_prefix}:$2"
    export proxy_image="${image_prefix}-proxy:$2"
    export redis_image="${image_prefix}-redis:$2"
}
