# Restoring a VPS from a Snapshot (SYNTHETIC)

> Synthetic development article. Not an official ExampleCloud procedure.

## When to restore
Restore from a snapshot when a VPS does not boot after a kernel update or when files were deleted by mistake.

## Steps
1. Open the customer portal and select the VPS.
2. Choose **Snapshots** and pick the most recent snapshot taken before the incident.
3. Click **Restore**. The VPS is powered off during the restore.
4. After the restore, verify SSH access and application health.

## Notes
Restoring replaces the current disk. Take a new snapshot first if the current data must be kept.
