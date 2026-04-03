#!/bin/bash

# Start cron in foreground
cron -f

# Dump env variables at container startup (runtime)
printenv > /etc/environment

