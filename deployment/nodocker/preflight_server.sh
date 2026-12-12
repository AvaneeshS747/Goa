#!/bin/bash
set -euo pipefail

# Read-only pre-flight inspection script for the target Ubuntu 24.04 VPS.
# Safe to run before installing or changing anything on the server.

echo "============================================================"
echo " Goa Electoral Platform — VPS Pre-Flight Check (Read-Only)"
echo "============================================================"
echo "Timestamp: $(date -u '+%Y-%m-%d %H:%M:%S UTC')"
echo "Hostname : $(hostname)"
echo "User     : $(id -un) (uid=$(id -u))"
echo ""

echo "--- 1. OS & Kernel ---"
if [ -r /etc/os-release ]; then
  grep -E '^(PRETTY_NAME|VERSION_ID|VERSION_CODENAME)=' /etc/os-release || true
else
  uname -a
fi
uname -r -m
if command -v systemd-detect-virt >/dev/null 2>&1; then
  echo "Virtualization: $(systemd-detect-virt || true)"
fi
echo ""

echo "--- 2. CPU & AVX Support (for MongoDB 7.0/8.0 vs 4.4) ---"
if [ -r /proc/cpuinfo ]; then
  echo "vCPU count: $(nproc 2>/dev/null || grep -c '^processor' /proc/cpuinfo)"
  grep -m1 'model name' /proc/cpuinfo || true
  if grep -qw 'avx2' /proc/cpuinfo; then
    echo "AVX2: YES (supports MongoDB 7.0 / 8.0)"
  elif grep -qw 'avx' /proc/cpuinfo; then
    echo "AVX : YES (supports MongoDB 7.0 / 8.0; AVX2 not present)"
  else
    echo "AVX : NO (MongoDB 5.0+ x86_64 binaries require AVX; 4.4 or non-AVX build needed)"
  fi
else
  echo "WARN: /proc/cpuinfo not readable"
fi
echo ""

echo "--- 3. Memory & Swap ---"
if command -v free >/dev/null 2>&1; then
  free -h || true
else
  echo "free command not available on $(uname -s)"
fi
echo "Swap devices:"
swapon --show 2>/dev/null || echo "(none active)"
echo ""

echo "--- 4. Disk Space ---"
df -h / /var /tmp 2>/dev/null || df -h
echo ""

echo "--- 5. Sudo Access ---"
if [ "$(id -u)" -eq 0 ]; then
  echo "Running as root (sudo not required)"
elif sudo -n true 2>/dev/null; then
  echo "sudo (passwordless): OK"
elif sudo -v 2>/dev/null; then
  echo "sudo (authenticated): OK"
else
  echo "WARN: sudo failed or not permitted for user $(id -un)"
fi
echo ""

echo "--- 6. Python 3 & venv ---"
if command -v python3 >/dev/null 2>&1; then
  python3 --version
  if python3 -m venv --help >/dev/null 2>&1; then
    echo "python3 -m venv: AVAILABLE"
  else
    echo "python3 -m venv: MISSING (install python3.12-venv)"
  fi
else
  echo "python3: NOT INSTALLED"
fi
echo ""

echo "--- 7. Installed Services & Tools ---"
for bin in nginx mongod mongosh mongorestore docker ufw certbot shellcheck; do
  if command -v "$bin" >/dev/null 2>&1; then
    ver="$("$bin" --version 2>&1 | head -n 1 || true)"
    echo "  $bin: INSTALLED ($ver)"
  else
    echo "  $bin: not installed"
  fi
done
echo ""

echo "--- 8. Listening TCP Ports ---"
if command -v ss >/dev/null 2>&1; then
  if [ "$(id -u)" -eq 0 ] || sudo -n true 2>/dev/null; then
    sudo ss -tlnp || ss -tln
  else
    ss -tlnp 2>/dev/null || ss -tln
  fi
else
  echo "ss not available (skipping Linux socket table)"
fi
echo ""

echo "--- 9. Outbound Internet & Repo Reachability ---"
check_url() {
  local label="$1"
  local url="$2"
  if command -v curl >/dev/null 2>&1; then
    if curl -fsSI --max-time 6 "$url" >/dev/null 2>&1; then
      echo "  $label ($url): REACHABLE"
    else
      echo "  $label ($url): UNREACHABLE"
    fi
  elif command -v python3 >/dev/null 2>&1; then
    if python3 -c "import urllib.request; urllib.request.urlopen('$url', timeout=6)" >/dev/null 2>&1; then
      echo "  $label ($url): REACHABLE"
    else
      echo "  $label ($url): UNREACHABLE"
    fi
  else
    echo "  $label: skipped (neither curl nor python3 found)"
  fi
}
check_url "Ubuntu archive" "http://archive.ubuntu.com/ubuntu/"
check_url "MongoDB PGP key" "https://www.mongodb.org/static/pgp/server-8.0.asc"
check_url "MongoDB Noble repo" "https://repo.mongodb.org/apt/ubuntu/dists/noble/mongodb-org/8.0/Release"
check_url "PyPI" "https://pypi.org/simple/"
echo ""

echo "--- 10. System Timezone & Clock ---"
if command -v timedatectl >/dev/null 2>&1; then
  timedatectl status 2>/dev/null | grep -E 'Local time|Universal time|Time zone|NTP|synchronized' || timedatectl
else
  date
  cat /etc/timezone 2>/dev/null || true
fi
echo ""
echo "Pre-flight check finished."
