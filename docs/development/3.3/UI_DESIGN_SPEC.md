# UI design specification

The dashboard uses the existing device card, resource ring, theme and status
vocabulary. The topology is a logical view: Internet → site/gateway → full client
→ service. Sites and gateways share a column; direct services bypass the device
column. Internet has no inferred health badge. Text, not product imagery, carries
identity. Cards expose configured addresses, observed RX/TX, WAN role, link and
reachability separately, and component evidence in an expandable section.

Desktop uses CSS Grid and measured SVG connectors. ResizeObserver and animation
frames coalesce line updates. Below 1100px the view becomes vertical groups;
there is no scaled desktop canvas. Long names and IPv6 wrap. The device list
remains available for unconfigured, invalid or complex deployments. Controls and
details are keyboard operable. Existing detail, Global, Tokens and Diagnostics
routes remain available. The topology controls support Chinese and English;
existing detail pages retain their current language.

Reference images specify layout direction only. All screenshots in
[the capture directory](../../images/3.3/) use synthetic documentation addresses
and carriers. Configured relationships are not collector execution locations.
