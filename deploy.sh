#!/usr/bin/env bash
# Deploys public/ to https://guzerchuk.site/demo/shina24/
# Uses the shared ../deploy.sh when this repo sits inside ~/Desktop/lead-demos, otherwise rsyncs itself.
set -euo pipefail
cd "$(dirname "$0")"
cmp -s bot/prices.json public/data/prices.json || { echo "public/data/prices.json is stale: cd bot && python -m shina_bot.sync_config"; exit 1; }
[[ -x ../deploy.sh ]] && exec ../deploy.sh shina24 "$@"
rsync -az --delete --exclude '.DS_Store' public/ root@217.77.1.166:/var/www/lead-demos/shina24/
ssh root@217.77.1.166 'chown -R www-data:www-data /var/www/lead-demos/shina24'
echo "Deployed: https://guzerchuk.site/demo/shina24/"
