# Sunshine Backup Sanitization Guide

Copy your Sunshine config files here for backup:

```bash
cp ~/.config/sunshine/apps.json ./sunshine_backup/
cp ~/.config/sunshine/sunshine.conf ./sunshine_backup/
```

## Before Pushing to GitHub

Sanitize all copied files:

```bash
cd sunshine_backup/

# Replace private tokens
sed -i 's/"token":\s*"[^"]*"/"token": "PLACEHOLDER_TOKEN"/g' apps.json
sed -i 's/"secret":\s*"[^"]*"/"secret": "PLACEHOLDER_SECRET"/g' apps.json

# Replace hardware UUIDs
sed -i 's/[0-9a-f]\{8\}-[0-9a-f]\{4\}-[0-9a-f]\{4\}-[0-9a-f]\{4\}-[0-9a-f]\{12\}/PLACEHOLDER-UUID-0000-0000-000000000000/g' *.conf

# Replace IP addresses
sed -i 's/[0-9]\{1,3\}\.[0-9]\{1,3\}\.[0-9]\{1,3\}\.[0-9]\{1,3\}/0.0.0.0/g' *.conf

# Replace port numbers if unique
# sed -i 's/port = [0-9]*/port = 47990/g' sunshine.conf
```

## Verify Before Commit

```bash
# Check for any remaining sensitive data
grep -riE '(token|secret|password|uuid|[0-9a-f]{32})' *.json *.conf
```

All matches should show `PLACEHOLDER_*` values only.
