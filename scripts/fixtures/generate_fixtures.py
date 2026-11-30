#!/usr/bin/env python3
"""Generate SYNTHETIC ExampleCloud development fixtures (no real ExampleCloud data).

Run inside the worker dev image:  make fixtures
Outputs to tests/fixtures/documents/.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "/app/repo-tests/fixtures/documents")
NOTICE = "SYNTHETIC DEVELOPMENT DATA - not an official ExampleCloud procedure."

VPS_SECTIONS = [
    ("1. VPS Internet Connectivity", [
        "Symptoms: the VPS boots normally and is reachable from the ExampleCloud console, but it cannot reach the internet. "
        "Package updates fail with 'Temporary failure resolving' or 'Network is unreachable', and outbound ping to 8.8.8.8 times out.",
        "Common causes are a missing default gateway after a network change, a disabled network interface, an outbound "
        "firewall rule that drops traffic, or a public IP that is not attached to the VPS.",
        "Troubleshooting steps:",
        "- Run 'ip addr' and confirm that the public interface (for example eth0) is UP and has the assigned public IP.",
        "- Run 'ip route' and confirm a default route exists, for example 'default via 203.0.113.1 dev eth0'.",
        "- Ping the gateway first, then a public address such as 1.1.1.1, to separate local and upstream problems.",
        "- Check the security group and the VPS firewall (ufw or firewalld) for rules that block outbound traffic.",
        "- If the gateway is missing, restart networking with 'systemctl restart systemd-networkd' or re-apply the netplan configuration.",
        "Resolution: restore the default route or re-attach the public IP from the ExampleCloud portal. Escalate to the NOC if the gateway does not answer ping.",
    ]),
    ("2. SSH Connection Failure", [
        "Symptoms: the customer cannot connect to the VPS through SSH. The SSH client reports 'Connection timed out', "
        "'Connection refused' or 'Permission denied (publickey)'.",
        "A timeout usually means a firewall or security group drops port 22, or the VPS is not running. "
        "'Connection refused' means the VPS answers but the sshd service is not listening on the port. "
        "'Permission denied (publickey)' means the key or user name is wrong.",
        "Troubleshooting steps:",
        "- Confirm in the ExampleCloud portal that the VPS is running and the public IP is correct.",
        "- Check that the security group allows inbound TCP port 22 from the customer's IP address.",
        "- Open the web console and run 'systemctl status sshd'. Start it with 'systemctl start sshd' if it is stopped.",
        "- Run 'ss -tlnp | grep ssh' to confirm the port. Some customers move SSH to a custom port such as 2222.",
        "- Check fail2ban with 'fail2ban-client status sshd'. Unban the customer IP with 'fail2ban-client set sshd unbanip <ip>'.",
        "- For publickey errors, verify ~/.ssh/authorized_keys permissions (600) and that the customer uses the correct user, such as ubuntu or root.",
        "Resolution: open port 22 in the security group, restart sshd or remove the fail2ban ban. Ask the customer to retry with 'ssh -v' for verbose output.",
    ]),
    ("3. High CPU Utilization", [
        "Symptoms: the VPS is slow, the CPU graph stays above 90 percent, and applications time out.",
        "Troubleshooting steps:",
        "- Run 'top' or 'htop' and sort by CPU to find the process using the most CPU.",
        "- Check the load average with 'uptime'. A load higher than the number of vCPUs means the VPS is overloaded.",
        "- Look for unknown processes with high CPU, which can indicate a compromised server running crypto mining malware.",
        "- Check web server logs for traffic spikes that may indicate a bot or a DDoS attack.",
        "Resolution: stop or optimize the runaway process, upgrade to a plan with more vCPUs, or isolate the VPS and follow the security incident procedure if malware is suspected.",
    ]),
    ("4. Disk Space Issues", [
        "Symptoms: applications fail with the error 'No space left on device', databases stop writing, and the disk usage graph shows 100 percent.",
        "Troubleshooting steps:",
        "- Run 'df -h' to find the full filesystem and 'df -i' to check inode usage.",
        "- Run 'du -sh /var/log/* | sort -h' to find large log files.",
        "- Clean the package cache with 'apt-get clean' and remove old kernels.",
        "- Rotate or truncate large logs and configure logrotate.",
        "Resolution: free space, or resize the disk from the ExampleCloud portal and then extend the partition with 'growpart' and 'resize2fs'.",
    ]),
    ("5. DNS Resolution Failure", [
        "Symptoms: the VPS can ping an IP address such as 1.1.1.1 but cannot resolve domain names. Commands fail with "
        "'Temporary failure in name resolution' or 'Could not resolve host'.",
        "Troubleshooting steps:",
        "- Check /etc/resolv.conf for valid nameserver entries.",
        "- Test resolution with 'dig examplecloud.example' or 'nslookup' against a specific resolver.",
        "- If systemd-resolved is used, check 'resolvectl status'.",
        "- Make sure outbound UDP and TCP port 53 are allowed in the firewall and security group.",
        "Resolution: set working DNS resolvers (for example the ExampleCloud resolvers 10.10.0.53 and 10.10.0.54 in this synthetic example), then restart systemd-resolved.",
    ]),
]


def vps_pdf(path: Path) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    story = [Paragraph("ExampleCloud VPS Troubleshooting Guide", styles["Title"]),
             Paragraph(NOTICE, styles["Italic"]), Spacer(1, 12),
             Paragraph("This guide helps ExampleCloud support engineers diagnose common VPS problems reported by customers.", styles["BodyText"]),
             Spacer(1, 12)]
    for i, (heading, paras) in enumerate(VPS_SECTIONS):
        story.append(Paragraph(heading, styles["Heading1"]))
        for p in paras:
            style = styles["BodyText"]
            text = p.replace("<", "&lt;").replace(">", "&gt;")
            story.append(Paragraph(("&bull; " + text[2:]) if p.startswith("- ") else text, style))
            story.append(Spacer(1, 4))
        if i in (1, 3):
            story.append(PageBreak())
    doc = SimpleDocTemplate(str(path), pagesize=A4, title="ExampleCloud VPS Troubleshooting Guide (synthetic)", author="Synthetic fixture")
    doc.build(story)


def vpc_docx(path: Path) -> None:
    import docx

    d = docx.Document()
    d.core_properties.title = "ExampleCloud VPC Configuration Guide (synthetic)"
    d.add_heading("ExampleCloud VPC Configuration Guide", 0)
    d.add_paragraph(NOTICE)
    d.add_heading("Overview", 1)
    d.add_paragraph("A Virtual Private Cloud (VPC) isolates customer workloads in a private network. Each VPC has a CIDR block, "
                    "subnets, route tables and security groups.")
    d.add_heading("Creating a VPC", 1)
    for step in ["Open the ExampleCloud portal and choose Networking > VPC.", "Click Create VPC and enter a CIDR block such as 10.20.0.0/16.",
                 "Choose the region and enable DNS hostnames.", "Save the VPC and wait until its status is Available."]:
        d.add_paragraph(step, style="List Number")
    d.add_heading("Subnets", 1)
    d.add_paragraph("Create a public subnet for load balancers and a private subnet for application servers. A private subnet has "
                    "no route to the internet gateway; outbound traffic uses a NAT gateway.")
    t = d.add_table(rows=1, cols=4)
    for cell, h in zip(t.rows[0].cells, ["Subnet", "CIDR", "Type", "Route"]):
        cell.text = h
    for row in [("public-a", "10.20.1.0/24", "Public", "Internet gateway"), ("private-a", "10.20.11.0/24", "Private", "NAT gateway"),
                ("db-a", "10.20.21.0/24", "Private", "None")]:
        cells = t.add_row().cells
        for c, v in zip(cells, row):
            c.text = v
    d.add_heading("Route conflicts", 2)
    d.add_paragraph("Error ERR-VPC-1042 means a new route overlaps an existing CIDR. Remove the overlapping route or choose a "
                    "different CIDR for the peered network.")
    d.add_heading("Security groups", 1)
    d.add_paragraph("Security groups are stateful firewalls attached to VPS network interfaces. Allow only required ports, for example "
                    "TCP 443 from 0.0.0.0/0 for a web server and TCP 22 only from the office IP range.")
    d.save(str(path))


KUBERNETES_MD = f"""# ExampleCloud Kubernetes Troubleshooting

> {NOTICE}

## Pod stuck in CrashLoopBackOff
A pod in **CrashLoopBackOff** starts, crashes and is restarted repeatedly.

1. Run `kubectl describe pod <name>` and read the Events section.
2. Run `kubectl logs <name> --previous` to see the logs of the crashed container.
3. Common causes: wrong command or environment variables, missing ConfigMap or Secret, failing liveness probe, or OOMKilled.

## Node NotReady
A node in **NotReady** state does not accept new pods.

- Check the kubelet with `systemctl status kubelet` on the node.
- Check disk pressure and memory pressure with `kubectl describe node <node>`.
- Make sure the node can reach the control plane API on port 6443.

## ImagePullBackOff
The image name or tag is wrong, or the registry needs credentials. Create an image pull secret and reference it in the pod spec.

## Service not reachable
Check that the Service selector matches the pod labels with `kubectl get endpoints <service>`. If the endpoint list is empty, the selector is wrong.
"""

WAF_HTML = f"""<!doctype html>
<html lang="en"><head><title>ExampleCloud WAF and DDoS Protection</title>
<script>trackVisitor();</script><style>.ad{{color:red}}</style></head>
<body>
<nav class="menu"><a href="/">Home</a> | <a href="/products">Products</a> | <a href="/pricing">Pricing</a></nav>
<div class="ad-banner advertisement">Buy more bandwidth today! Limited offer!</div>
<main>
<article>
<h1>ExampleCloud WAF and DDoS Protection</h1>
<p><em>{NOTICE}</em></p>
<h2>Web Application Firewall (WAF)</h2>
<p>The ExampleCloud WAF inspects HTTP and HTTPS traffic before it reaches the customer's web server. It blocks SQL injection,
cross-site scripting and known bad bots using managed rule sets.</p>
<h3>Configuring WAF rules</h3>
<ol><li>Open Security &gt; WAF in the ExampleCloud portal.</li><li>Select the protected domain.</li>
<li>Enable the managed rule sets and set the mode to Detect for one week before switching to Block.</li></ol>
<h3>False positives (legitimate requests blocked with 403)</h3>
<p>When the WAF blocks legitimate requests, the client receives HTTP 403 with a block reference ID. Search the WAF log for the
reference ID, identify the rule, and add an exception for the specific URL path instead of disabling the rule set.</p>
<h3>Rate limiting</h3>
<p>Create a rate limiting rule for sensitive paths such as /login, for example 20 requests per minute per IP address.</p>
<h2>DDoS mitigation</h2>
<p>ExampleCloud DDoS protection detects volumetric attacks (UDP floods, SYN floods) and scrubs traffic upstream.
During an attack the customer may see increased latency. Layer 7 HTTP floods are mitigated by the WAF with challenge pages and rate limits.</p>
<table><tr><th>Attack type</th><th>Layer</th><th>Mitigation</th></tr>
<tr><td>SYN flood</td><td>L4</td><td>SYN cookies and upstream scrubbing</td></tr>
<tr><td>UDP amplification</td><td>L3/L4</td><td>Upstream filtering</td></tr>
<tr><td>HTTP flood</td><td>L7</td><td>WAF rate limiting and challenge</td></tr></table>
</article>
</main>
<aside class="sidebar">Related: <a href="/blog">Blog</a></aside>
<footer>Copyright ExampleCloud (synthetic)</footer>
<script>document.write('ignored')</script>
</body></html>
"""

S3_TXT = f"""EXAMPLECLOUD S3 OBJECT STORAGE FAQ

{NOTICE}

1. Creating a bucket

Buckets are created in the ExampleCloud portal under Storage > Object Storage. Bucket names must be globally unique and use lowercase letters, numbers and hyphens.

2. Access denied errors

Uploads that fail with AccessDenied or HTTP 403 usually mean the access key does not have write permission on the bucket, the bucket policy denies the action, or the request is signed for the wrong region. Check the key permissions and use the endpoint https://s3.examplecloud.example with path-style addressing.

3. Lifecycle rules

Lifecycle rules expire old objects or old versions after a number of days to control storage cost.

4. Large uploads

Use multipart upload for objects larger than 100 MB. Most S3 clients do this automatically.
"""

TICKETS = [
    {"ticket_id": "SYN-1001", "subject": "Cannot SSH into VPS after reboot", "product": "VPS",
     "problem": "Customer cannot connect to the VPS through SSH after a scheduled reboot.",
     "symptoms": "ssh: connect to host port 22: Connection timed out", "error_codes": ["ETIMEDOUT"],
     "troubleshooting": ["Confirmed VPS running in portal", "Security group allowed port 22", "Console showed sshd failed to start"],
     "root_cause": "sshd_config contained an invalid directive added by the customer before the reboot.",
     "resolution": "Fixed sshd_config from the web console and restarted sshd. Customer connected successfully.",
     "customer_email": "synthetic.customer1@example.test"},
    {"ticket_id": "SYN-1002", "subject": "Website returns 403 after enabling WAF", "product": "WAF",
     "problem": "Checkout page returns HTTP 403 after the WAF managed rule set was enabled.",
     "symptoms": "403 Forbidden with block reference ID", "error_codes": ["WAF-403-942100"],
     "troubleshooting": ["Found block reference in WAF log", "Rule 942100 (SQL injection) matched a JSON field"],
     "root_cause": "False positive on a JSON payload containing SQL-like keywords.",
     "resolution": "Added a WAF exception for rule 942100 on /api/checkout only."},
    {"ticket_id": "SYN-1003", "subject": "VPC peering route conflict", "product": "VPC",
     "problem": "Cannot add a route for the peered VPC.", "symptoms": "Portal shows ERR-VPC-1042",
     "error_codes": ["ERR-VPC-1042"], "troubleshooting": ["Compared CIDR blocks of both VPCs"],
     "root_cause": "Both VPCs used 10.20.0.0/16.", "resolution": "Customer re-created the second VPC with 10.30.0.0/16 and re-peered."},
    {"ticket_id": "SYN-1004", "subject": "Disk full on database VPS", "product": "VPS",
     "problem": "MySQL stopped accepting writes.", "symptoms": "No space left on device in MySQL error log", "error_codes": ["ENOSPC"],
     "troubleshooting": ["df -h showed / at 100%", "du found 40 GB of binary logs in /var/lib/mysql"],
     "root_cause": "Binary log retention was not configured.",
     "resolution": "Purged old binary logs, set binlog_expire_logs_seconds to 7 days and resized the disk."},
    {"ticket_id": "SYN-1005", "subject": "Kubernetes pods CrashLoopBackOff after deploy", "product": "Kubernetes",
     "problem": "All pods of a deployment restart continuously after a new release.", "symptoms": "CrashLoopBackOff, exit code 1",
     "error_codes": ["CrashLoopBackOff"], "troubleshooting": ["kubectl logs --previous showed missing DATABASE_URL"],
     "root_cause": "The new release referenced a Secret that did not exist in the namespace.",
     "resolution": "Created the Secret and rolled out the deployment again."},
    {"ticket_id": "SYN-1006", "subject": "DNS not resolving on new VPS", "product": "VPS",
     "problem": "apt update fails on a new VPS.", "symptoms": "Temporary failure in name resolution", "error_codes": ["EAI_AGAIN"],
     "troubleshooting": ["Ping to 1.1.1.1 works", "/etc/resolv.conf was empty"],
     "root_cause": "Custom image overwrote resolv.conf.", "resolution": "Configured the ExampleCloud resolvers in netplan and applied the configuration."},
]

KHMER_MD = """# មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS (ទិន្នន័យសាកល្បង)

> ឯកសារនេះជាទិន្នន័យសំយោគសម្រាប់ការអភិវឌ្ឍប៉ុណ្ណោះ។ SYNTHETIC DEVELOPMENT DATA.

## មិនអាចភ្ជាប់ទៅ VPS តាមរយៈ SSH បាន

រោគសញ្ញា៖ អតិថិជនទទួលបានសារ "Connection timed out" ឬ "Connection refused" នៅពេលភ្ជាប់ទៅ VPS តាម SSH។

ជំហានដោះស្រាយ៖

1. ពិនិត្យថា VPS កំពុងដំណើរការនៅក្នុងផ្ទាំងគ្រប់គ្រង ExampleCloud។
2. ពិនិត្យថាច្រក 22 ត្រូវបានបើកនៅក្នុង Firewall និង Security Group។
3. ចូលតាម Console ហើយពិនិត្យសេវា sshd ដោយប្រើពាក្យបញ្ជា `systemctl status sshd`។
4. ប្រសិនបើ IP របស់អតិថិជនត្រូវបានហាមឃាត់ដោយ fail2ban សូមដោះការហាមឃាត់នោះ។

## VPS មិនអាចភ្ជាប់អ៊ីនធឺណិតបាន

ពិនិត្យ gateway និង route ដោយប្រើពាក្យបញ្ជា `ip route`។ ពិនិត្យថា network interface ដំណើរការ ហើយ Security Group អនុញ្ញាតចរាចរណ៍ចេញ។

## ការប្រើប្រាស់ CPU ខ្ពស់

រោគសញ្ញា៖ VPS ដំណើរការយឺត ហើយការប្រើប្រាស់ CPU លើសពី 90%។ ប្រើពាក្យបញ្ជា `top` ដើម្បីរកដំណើរការដែលប្រើ CPU ច្រើនបំផុត។ ពិនិត្យរកកម្មវិធីព្យាបាទដែលជីកកាក់គ្រីបតូ។

## ទំហំថាសពេញ

រោគសញ្ញា៖ កម្មវិធីបង្ហាញកំហុស "No space left on device"។ ប្រើ `df -h` ដើម្បីពិនិត្យទំហំថាស និង `du -sh /var/log/*` ដើម្បីរកឯកសារ log ធំៗ។ លុបឯកសារដែលមិនត្រូវការ ឬបង្កើនទំហំថាស។

## បញ្ហាការដោះស្រាយឈ្មោះ DNS

រោគសញ្ញា៖ VPS អាច ping ទៅអាសយដ្ឋាន IP បាន ប៉ុន្តែមិនអាចដោះស្រាយឈ្មោះដែនបានទេ។ ពិនិត្យឯកសារ `/etc/resolv.conf` ហើយកំណត់ DNS server ឲ្យបានត្រឹមត្រូវ។
"""

PORTS = [
    ("Service", "Protocol", "Port", "Direction", "Notes"),
    ("SSH", "TCP", "22", "Inbound", "Restrict to administrator IP ranges"),
    ("HTTP", "TCP", "80", "Inbound", "Redirect to HTTPS"),
    ("HTTPS", "TCP", "443", "Inbound", "Public web traffic"),
    ("DNS", "UDP/TCP", "53", "Outbound", "Required for name resolution"),
    ("NTP", "UDP", "123", "Outbound", "Time synchronization"),
    ("MySQL", "TCP", "3306", "Inbound", "Private subnet only"),
    ("PostgreSQL", "TCP", "5432", "Inbound", "Private subnet only"),
    ("Kubernetes API", "TCP", "6443", "Inbound", "Control plane"),
    ("RDP", "TCP", "3389", "Inbound", "Windows VPS; restrict source IPs"),
]

PLANS = [
    ("plan", "vcpu", "memory_gb", "disk_gb", "bandwidth_tb"),
    ("VPS-S (synthetic)", "1", "2", "40", "1"), ("VPS-M (synthetic)", "2", "4", "80", "2"),
    ("VPS-L (synthetic)", "4", "8", "160", "4"), ("VPS-XL (synthetic)", "8", "16", "320", "6"),
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    vps_pdf(OUT / "vps-troubleshooting.pdf")
    vpc_docx(OUT / "vpc-configuration.docx")
    (OUT / "kubernetes-troubleshooting.md").write_text(KUBERNETES_MD, encoding="utf-8")
    (OUT / "waf-ddos.html").write_text(WAF_HTML, encoding="utf-8")
    (OUT / "s3-faq.txt").write_text(S3_TXT, encoding="utf-8")
    (OUT / "support-tickets.json").write_text(json.dumps({"tickets": TICKETS}, indent=2), encoding="utf-8")
    (OUT / "vps-guide-khmer.md").write_text(KHMER_MD, encoding="utf-8")
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Firewall ports"
    for row in PORTS:
        ws.append(row)
    ws2 = wb.create_sheet("Totals")
    ws2.append(("Metric", "Value"))
    ws2.append(("Inbound rules", "=COUNTIF('Firewall ports'!D:D,\"Inbound\")"))
    wb.properties.title = "ExampleCloud firewall port reference (synthetic)"
    wb.save(OUT / "firewall-ports.xlsx")
    with (OUT / "vps-plans.csv").open("w", newline="") as f:
        csv.writer(f).writerows(PLANS)
    (OUT / "README.md").write_text("# Synthetic fixtures\n\nAll files in this directory are synthetic development data generated by "
                                   "scripts/fixtures/generate_fixtures.py. They contain no real real company information.\n")
    for p in sorted(OUT.iterdir()):
        print(f"{p.name}: {p.stat().st_size} bytes")


if __name__ == "__main__":
    main()
