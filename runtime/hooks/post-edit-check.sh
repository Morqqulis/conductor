#!/usr/bin/env bash
# Retired: does nothing. It used to check the syntax of every edited file (3 finds in 41,164 edits).
# The file stays because an update carried out by an updater older than 2026-11-04 keeps the
# registrations of its own release in settings.json, and a registered script that is missing
# would print an error on every call. The next install or update removes the registration.
exit 0
