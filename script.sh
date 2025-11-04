#!/bin/sh
# ===============================================================
# Script: unshelve_servers.sh
# Purpose: Unshelve OpenStack servers automatically (POSIX-compatible)
# Logs: /var/log/unshelve.log
# ===============================================================
LOG_FILE="/var/log/unshelve.log"
RC_FILE="/home/ubuntu/openrc1edafa6c-5856-4698-890c-f9b63df48704_SSP.sh"
PASS_FILE="/home/ubuntu/.os_password"

{
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] --- Starting UNSHELVE operation ---"
  
  # Check if password file exists
  if [ ! -f "$PASS_FILE" ]; then
    echo "[$(date '+%H:%M:%S')] ERROR: Password file $PASS_FILE not found!"
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] --- UNSHELVE operation aborted ---"
    exit 1
  fi
  
  # Read password into variable
  . "$PASS_FILE"
  SAVED_PASSWORD="$OS_PASSWORD"
  
  # Verify password was loaded
  if [ -z "$SAVED_PASSWORD" ]; then
    echo "[$(date '+%H:%M:%S')] ERROR: OS_PASSWORD not set after sourcing $PASS_FILE"
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] --- UNSHELVE operation aborted ---"
    exit 1
  fi
  
  # Load RC file non-interactively by providing password via stdin
  # This requires modifying how we source the RC file
  export OS_PASSWORD="$SAVED_PASSWORD"
  
  # Source RC file with password already in environment
  . "$RC_FILE" < /dev/null
  
  # Re-export password to ensure it's set correctly
  export OS_PASSWORD="$SAVED_PASSWORD"
  
  # Verify authentication
  if ! openstack token issue >/dev/null 2>&1; then
    echo "[$(date '+%H:%M:%S')] ERROR: OpenStack authentication failed!"
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] --- UNSHELVE operation aborted ---"
    exit 1
  fi
  
  # List of servers to unshelve
  for SERVER in MQ_STREAMLIVE MQ_Streamer MQ_Stage; do
    ID=$(openstack server list --status SHELVED_OFFLOADED -f value -c ID -c Name | grep -w "$SERVER" | awk '{print $1}')
    
    if [ -n "$ID" ]; then
      echo "[$(date '+%H:%M:%S')] Unshelving $SERVER ($ID)..."
      openstack server unshelve "$ID"
    fi
  done
  
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] --- UNSHELVE operation completed ---"
} >> "$LOG_FILE" 2>&1