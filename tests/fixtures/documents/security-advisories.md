# Security advisory notes for ExampleCloud services (synthetic context)

SYNTHETIC DEVELOPMENT DATA - not an official ExampleCloud procedure. The vulnerability facts below summarize public CVE records (affected and fixed versions only).
The ExampleCloud hosts, ticket numbers and internal addresses are synthetic.

## CVE-2021-44228 (Log4Shell) in Apache Log4j 2

Apache Log4j 2 (log4j-core) from 2.0-beta9 evaluates JNDI lookups in logged data, which allows remote code
execution when an attacker controls a logged string. CVSS 10.0. Upgrade log4j-core to 2.17.1 or later, which also
fixes the follow-up issues CVE-2021-45046, CVE-2021-45105 and CVE-2021-44832.

ExampleCloud context (synthetic): the webshop application bundles log4j-core 2.14.1
(pkg:maven/org.apache.logging.log4j/log4j-core@2.14.1). Ticket SEC-2041 tracks the upgrade.

## CVE-2024-3094 (xz-utils backdoor)

The upstream release tarballs of xz-utils 5.6.0 and 5.6.1 contained malicious code in liblzma. On some Linux
distributions sshd loads liblzma indirectly, which made remote compromise possible. CVSS 10.0. Use a version
outside 5.6.0 and 5.6.1, for example the distribution's patched package or upstream 5.6.2 or later.

ExampleCloud context (synthetic): the build host 10.40.8.15 had xz-utils 5.6.0 (pkg:deb/debian/xz-utils@5.6.0)
from a testing repository. It was rebuilt from a clean image.

## CVE-2014-0160 (Heartbleed) in OpenSSL

OpenSSL 1.0.1 through 1.0.1f does not check the length in TLS heartbeat messages, so a remote peer can read up to
64 KB of process memory per request, including private keys and session data. Fixed in OpenSSL 1.0.1g.
After patching, replace certificates and revoke the old keys.

ExampleCloud context (synthetic): a legacy appliance image still ships openssl 1.0.1f.

## CVE-2023-44487 (HTTP/2 Rapid Reset)

HTTP/2 servers can be overloaded when a client opens and immediately cancels many streams. The technique was used
in large distributed denial-of-service attacks in 2023. Apply the vendor patches for HTTP/2 servers and proxies
and limit stream resets per connection.

## Checking an SBOM for these vulnerabilities

Match SBOM components by package URL (purl) and version, not by name alone. For example, the webshop SBOM lists
pkg:maven/org.apache.logging.log4j/log4j-core@2.14.1, which is affected by CVE-2021-44228.
Record the SHA-256 hash of every release artifact. The webshop release artifact webshop-2.3.1.jar has
SHA-256 1a8a516855256a19185abf465020df03f5dcca7ca58bc8cfff333934e63facec.
