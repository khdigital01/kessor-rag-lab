# S3 Object Storage Quota Exceeded (SYNTHETIC)

> Synthetic development article.

## Symptoms
Uploads fail with `QuotaExceeded` or HTTP 403 and the bucket usage graph shows 100%.

## Resolution
Delete unused objects or old versions, or request a quota increase through a support ticket.
Lifecycle rules can expire objects automatically after a number of days.
