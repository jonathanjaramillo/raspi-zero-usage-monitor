#!/usr/bin/env bash
# Follow the dashboard service logs on the Pi.
exec ssh -t pi 'journalctl -u usage-monitor -f -n 50'
