# Topology design

The topology is a separately versioned, operator-owned graph. Node IDs identify
logical entities; Registry IDs identify reporting clients; collector target IDs
identify monitored targets. Parent and site references describe ownership, not
the host that executes a collector. Nodes can be hidden without deleting their
children. The renderer reconnects visible descendants to the nearest visible
ancestor. Unbound nodes remain visible with unknown status.

The Server validates the file against its Registry without granting permissions.
One collector projection per reporting device cannot represent two target IDs.
Source selection follows explicit binding order, preferring fresh evidence. A
duplicate collector target is rejected rather than drawn twice. Runtime state,
source availability and configured relationships are independent.

The UI uses CSS Grid for placement and measured SVG paths for edges. Resize and
data changes schedule a single animation frame; unchanged content retains its
DOM and connections. Small screens use vertical groups. The optional file is
read at startup and never rewritten by the Server. See
[configuration](TOPOLOGY_CONFIGURATION.md) for migration and rollback.
