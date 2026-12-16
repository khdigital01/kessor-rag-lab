# Retrieval evaluation (20261216T010401Z)

Dataset: KESSOR RAG Lab synthetic retrieval set v1 (SYNTHETIC, 19 queries)

Index coverage: {'documents': 15, 'indexed_documents': 15, 'document_coverage_pct': 100.0, 'published_set_chunks': 63, 'searchable_chunks': 63, 'chunk_coverage_pct': 100.0}

| k | method | P@k | R@k | MRR | nDCG@k | mean latency ms | p95 ms |
|---|---|---|---|---|---|---|---|
| 5 | vector | 0.3474 | 0.9737 | 1.0 | 0.9442 | 318.9 | 580.5 |
| 5 | keyword | 0.3368 | 0.9474 | 0.9211 | 0.9097 | 90.0 | 131.2 |
| 5 | hybrid | 0.3474 | 0.9737 | 0.9737 | 0.9348 | 367.0 | 414.9 |
| 10 | vector | 0.1842 | 1.0 | 1.0 | 0.9501 | 282.2 | 445.6 |
| 10 | keyword | 0.1737 | 0.9737 | 0.9211 | 0.9118 | 80.9 | 93.6 |
| 10 | hybrid | 0.1842 | 1.0 | 0.9737 | 0.9407 | 400.8 | 573.6 |

## By language (k=10)

| method | language | queries | MRR | R@k | nDCG@k |
|---|---|---|---|---|---|
| vector | en | 13 | 1.0 | 1.0 | 0.9617 |
| vector | km | 3 | 1.0 | 1.0 | 0.9665 |
| vector | mixed | 3 | 1.0 | 1.0 | 0.8835 |
| keyword | en | 13 | 0.9615 | 1.0 | 0.9521 |
| keyword | km | 3 | 1.0 | 0.8333 | 0.9291 |
| keyword | mixed | 3 | 0.6667 | 1.0 | 0.7198 |
| hybrid | en | 13 | 1.0 | 1.0 | 0.972 |
| hybrid | km | 3 | 1.0 | 1.0 | 0.9665 |
| hybrid | mixed | 3 | 0.8333 | 1.0 | 0.7791 |

## Per query (hybrid, k=10)

| query | lang | first relevant rank | RR | top result |
|---|---|---|---|---|
| Customer cannot connect to VPS through SSH. | en | 1 | 1.0 | ExampleCloud VPS Troubleshooting Guide (synthetic) > 2. SSH Connection Failure |
| ssh connection refused on port 22 | en | 1 | 1.0 | ExampleCloud VPS Troubleshooting Guide (synthetic) > 2. SSH Connection Failure |
| VPS has no internet access, cannot reach the gateway | en | 1 | 1.0 | ExampleCloud VPS Troubleshooting Guide (synthetic) > 1. VPS Internet Connectivity |
| No space left on device | en | 1 | 1.0 | ExampleCloud VPS Troubleshooting Guide (synthetic) > 4. Disk Space Issues |
| server CPU is at 100 percent and very slow | en | 1 | 1.0 | ExampleCloud VPS Troubleshooting Guide (synthetic) > 3. High CPU Utilization |
| domain names do not resolve but ping to an IP works | en | 1 | 1.0 | ExampleCloud VPS Troubleshooting Guide (synthetic) > 5. DNS Resolution Failure |
| How do I create a private subnet in my VPC? | en | 1 | 1.0 | ExampleCloud VPC Configuration Guide (synthetic) > Subnets |
| ERR-VPC-1042 | en | 1 | 1.0 | ExampleCloud Support Tickets (synthetic) > Ticket SYN-1003 |
| pod stuck in CrashLoopBackOff | en | 1 | 1.0 | ExampleCloud Kubernetes Troubleshooting (synthetic) > ExampleCloud Kubernetes Troubleshooting > Pod stuck in CrashLoopBackOff |
| Kubernetes node NotReady | en | 1 | 1.0 | ExampleCloud Kubernetes Troubleshooting (synthetic) > ExampleCloud Kubernetes Troubleshooting > Node NotReady |
| WAF blocks legitimate requests with 403 | en | 1 | 1.0 | ExampleCloud Support Tickets (synthetic) > Ticket SYN-1002 |
| How is a DDoS attack on my website mitigated? | en | 1 | 1.0 | ExampleCloud WAF and DDoS Protection (synthetic) > ExampleCloud WAF and DDoS Protection > DDoS mitigation |
| S3 upload fails with AccessDenied 403 | en | 1 | 1.0 | ExampleCloud S3 Object Storage FAQ (synthetic) > 2. Access denied errors |
| មិនអាចភ្ជាប់ទៅ VPS តាម SSH បានទេ | km | 1 | 1.0 | មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic) > មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS (ទិន្នន័យសាកល្បង) > មិនអាចភ្ជាប់ទៅ VPS តាមរយៈ SSH បាន |
| ទំហំថាសពេញ | km | 1 | 1.0 | មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic) > មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS (ទិន្នន័យសាកល្បង) > ទំហំថាសពេញ |
| ការប្រើប្រាស់ CPU ខ្ពស់ | km | 1 | 1.0 | មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic) > មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS (ទិន្នន័យសាកល្បង) > ការប្រើប្រាស់ CPU ខ្ពស់ |
| VPS មិនអាចភ្ជាប់ internet បាន | mixed | 2 | 0.5 | មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic) > មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS (ទិន្នន័យសាកល្បង) > មិនអាចភ្ជាប់ទៅ VPS តាមរយៈ SSH បាន |
| SSH timeout នៅលើ VPS | mixed | 1 | 1.0 | មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic) > មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS (ទិន្នន័យសាកល្បង) > មិនអាចភ្ជាប់ទៅ VPS តាមរយៈ SSH បាន |
| DNS មិនដំណើរការ | mixed | 1 | 1.0 | ExampleCloud VPS Troubleshooting Guide (synthetic) > 5. DNS Resolution Failure |
