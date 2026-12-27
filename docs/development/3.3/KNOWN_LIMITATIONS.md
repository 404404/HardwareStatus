# Known limitations

- GK50 and RS820 handoff packages await manual receipt and checksum verification.
  Historical gaps and live production state remain unverified.
- My Book Duo dual LUN SMART source authenticity remains limited; retain the
  native-state warning. Lucky Remote API TLS trust needs a trusted certificate.
- Virtual 24-hour evidence and EasyTier Reporter live qualification are pending.
  Tokens stale tests can be timing sensitive. Real multi-site qualification is
  pending; synthetic screenshots do not establish it.
- Keystone's public 0.1.11 status contract was audited; live deployment and access
  remain unverified. The collector reports paired and relay counts, not camera
  online or configured counts. Other versions require a new contract audit.
- Physical collector targets require operator verification. No web editor is
  available; changes require a protected file and Server restart.
- Physical network sampling currently supports Linux physical NICs and bonds.
  Other platforms or container namespaces may have no observable physical NIC;
  those rates remain unknown. Snapshot timing and interface changes can create gaps.
