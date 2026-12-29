#!/bin/sh
# Chạy trong container NGINX tạm thời, --network none, không publish port.
set -eu
mkdir -p /etc/nginx/availability /etc/nginx/pools
for target in production staging; do
  echo 'server 127.0.0.1:8080;' > "/etc/nginx/pools/$target.inc"
done
echo 'server { listen 127.0.0.1:8080; location / { return 200 "fixture"; } }' > /etc/nginx/conf.d/fixture.conf
touch /etc/nginx/availability/production.ready
nginx -t
nginx
probe() {
  status=$(curl -skS -o /dev/null -w '%{http_code}' --resolve "$1:443:127.0.0.1" "https://$1/health/ready")
  echo "$1 $status"
  test "$status" = "$2"
}
check() {
  probe api.vonguyenanhkiet.id.vn 200
  probe api-staging.vonguyenanhkiet.id.vn "$1"
}
check 503
touch /etc/nginx/availability/staging.ready
check 200
mv /etc/nginx/availability/staging.ready /tmp/closed
check 503
# Hai upstream vòng lặp tách biệt, không mở cổng host.
cat > /etc/nginx/conf.d/fixture.conf <<'EOF'
log_format fixture '$http_x_release_probe $request_method $server_addr';
server {
    listen 127.0.0.2:8080;
    listen 127.0.0.3:8080;
    listen 127.0.0.1:8080;
    access_log /tmp/upstreams fixture;
    location / { return 200 "$server_addr"; }
}
EOF
pool=/etc/nginx/pools/production.inc
switch_pool() {
  : > "$pool.tmp"
  for ip in "$@"; do
    echo "server 127.0.0.$ip:8080;" >> "$pool.tmp"
  done
  mv "$pool.tmp" "$pool"
  nginx -t
  nginx -s reload
  sleep 1
}
switch_pool 2 3
(
  for i in $(seq 1 20); do
    method=GET
    if [ "$((i % 2))" = 0 ]; then method=POST; fi
    result=$(curl --max-time 4 --fail -skS -X "$method" -H "X-Release-Probe: test-$i" \
        --resolve api.vonguyenanhkiet.id.vn:443:127.0.0.1 https://api.vonguyenanhkiet.id.vn/api/fixture)
    case "$result" in 127.0.0.2|127.0.0.3) ;; *) exit 1 ;; esac
    echo "test-$i $method $result" >> /tmp/expected
    sleep 0.35
  done
) &
load=$!
for remove in 2 3 3 2; do
  keep=$((5-remove))
  switch_pool "$keep"
  test "$(curl --fail -skS --resolve api.vonguyenanhkiet.id.vn:443:127.0.0.1 https://api.vonguyenanhkiet.id.vn/api/fixture)" = "127.0.0.$keep"
  switch_pool 2 3
done
wait "$load"
grep '^test-' /tmp/upstreams > /tmp/observed
cmp /tmp/expected /tmp/observed
echo '20 requests verified'
nginx -s quit
