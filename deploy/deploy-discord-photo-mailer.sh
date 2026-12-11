#!/bin/bash
set -euo pipefail

if [[ $# -ne 3 || ! "$1" =~ ^[0-9a-f]{40}$ || ! "$2" =~ ^[1-9][0-9]{0,10}$ || "$3" != --sync-config ]]; then
    echo 'Expected a Git commit SHA, an expiration timestamp, and --sync-config.' >&2
    exit 1
fi

exec 9>/run/discord-photo-mailer-deploy.lock
if ! /usr/bin/flock -n 9; then
    echo 'Another deployment is running.' >&2
    exit 1
fi

current_time=$(/usr/bin/date +%s)
if (( current_time >= $2 )); then
    echo 'The deployment command expired before execution.' >&2
    exit 1
fi

# Only VM administrators can select the source repository and Vault secrets.
mapfile -t config < /etc/discord-photo-mailer/deploy.conf
project_dir=${config[0]:?Set the project directory on line 1 of deploy.conf}
docker_id=${config[1]:?Set the Docker Hub ID on line 2 of deploy.conf}
github_repository=${config[2]:?Set the GitHub repository on line 3 of deploy.conf}
env_secret_id=${config[3]:?Set the Vault .env secret OCID on line 4 of deploy.conf}
github_token_secret_id=${config[4]:-}

secret_ocid_pattern='^ocid1\.vaultsecret\.[a-z0-9.-]+$'
if [[ "$project_dir" != /* || ! "$docker_id" =~ ^[a-z0-9]{4,30}$ ||
      ! "$github_repository" =~ ^[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+$ ||
      ! "$env_secret_id" =~ $secret_ocid_pattern ||
      ( -n "$github_token_secret_id" && ! "$github_token_secret_id" =~ $secret_ocid_pattern ) ]]; then
    echo 'Invalid project directory, repository, or secret OCID in deploy.conf.' >&2
    exit 1
fi

read_secret() {
    /opt/discord-photo-mailer-oci-cli/bin/oci secrets secret-bundle get \
        --auth instance_principal --secret-id "$1" --stage CURRENT \
        --query 'data."secret-bundle-content".content' --raw-output | /usr/bin/base64 --decode
}

github_token=
if [[ -n "$github_token_secret_id" ]]; then
    github_token=$(read_secret "$github_token_secret_id")
    if [[ -z "$github_token" || "$github_token" == *[[:space:]]* ]]; then
        echo 'The GitHub read token in Vault is empty or contains whitespace.' >&2
        exit 1
    fi
fi

github_get() {
    local path=$1
    shift
    {
        printf 'X-GitHub-Api-Version: 2022-11-28\n'
        if [[ -n "$github_token" ]]; then
            printf 'Authorization: Bearer %s\n' "$github_token"
        fi
    } | /usr/bin/curl --disable --fail --silent --show-error --retry 2 \
        --connect-timeout 10 --max-time 30 --header @- "$@" \
        "https://api.github.com/repos/$github_repository/$path"
}

require_current_main() {
    local main_sha
    main_sha=$(github_get git/ref/heads/main | /usr/bin/jq -er '.object.sha')
    if [[ "$1" != "$main_sha" ]]; then
        echo 'The requested commit differs from the current GitHub main branch.' >&2
        exit 1
    fi
}

mkdir -p -- "$project_dir"
cd -- "$project_dir"
require_current_main "$1"

umask 077
staging_dir=$(mktemp -d -- "$project_dir/.deploy.XXXXXX")
trap 'rm -rf -- "$staging_dir"' EXIT

for file in compose.yaml compose.deploy.yaml; do
    github_get "contents/$file?ref=$1" --header 'Accept: application/vnd.github.raw+json' \
        --output "$staging_dir/$file"
done

read_secret "$env_secret_id" > "$staging_dir/.env"
if [[ ! -s "$staging_dir/.env" ]]; then
    echo 'The Vault .env secret is empty.' >&2
    exit 1
fi

export BOT_IMAGE="docker.io/${docker_id}/discord-photo-mailer:$1"
staged_compose=(/usr/bin/docker compose --project-directory "$staging_dir" --env-file "$staging_dir/.env"
    -f "$staging_dir/compose.yaml" -f "$staging_dir/compose.deploy.yaml")
if ! "${staged_compose[@]}" config --quiet >/dev/null 2>&1; then
    echo 'Compose validation failed for the downloaded configuration.' >&2
    exit 1
fi
"${staged_compose[@]}" pull bot

require_current_main "$1"
chmod 0644 "$staging_dir/compose.yaml" "$staging_dir/compose.deploy.yaml"
for file in compose.yaml compose.deploy.yaml .env; do
    mv -fT -- "$staging_dir/$file" "$project_dir/$file"
done

/usr/bin/docker compose -f compose.yaml -f compose.deploy.yaml \
    up -d --no-build --pull never --wait --wait-timeout 60 bot
