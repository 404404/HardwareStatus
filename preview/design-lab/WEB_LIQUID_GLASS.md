# Web Liquid Glass

## Rendering paths

Classic supplies the layout, typography, content and interaction structure for all materials. The topology uses the same automatic fit and centering rules for every design. Cards contain no decorative device illustrations. Status dots, resource bars and controls retain their existing meaning.

The product setting in the Background dialog offers Auto, Classic and Liquid Glass. A preview URL can temporarily override the preference with `mode=auto`, `mode=classic` or `mode=liquid`.

Auto checks accessibility preferences and available device resources. It probes WebGL by compiling a shader and reading a pixel. Known software rendering or a slow probe selects Classic. When a WebGL context is unavailable, Auto selects neutral CSS glass when supported, with Classic as the final fallback. Explicit Liquid Glass can use SVG displacement when WebGL is unavailable. Reduced transparency, increased contrast and forced colors select Classic. Reduced motion avoids WebGL.

The WebGL path uses one shared canvas and two background textures. Rounded card bounds constrain the shader to each surface. The shader samples the background with a small displacement near the edge and adds directional highlights. Text, controls and resource indicators remain ordinary HTML. The topology adds its own grid to the sampled surface. The SVG path uses a masked edge sample with a displacement map and a bounded filter cache. The CSS path uses neutral translucent fill and backdrop blur. Background brightness adjusts the fill opacity for readability.

Rendering responds to changes, scrolling, resizing and pointer interaction. There is no continuous shader animation. The canvas resolution is capped to limit memory and rendering cost. Browser compositing can still consume GPU resources while a page is idle. Background sampling approximates CSS gradients and does not refract foreground content or arbitrary DOM elements.

## Comparing materials

Use the design panel or set `design=classic`, `glass`, `liquid-glass`, `neutral-glass`, `refractive-glass`, `optical-glass` or `web-liquid-glass`. The older HomeLab and Fusion experiments remain available. Use `scene=lightfield` for the shared light-field backdrop or `scene=optics-grid` to inspect displacement on fine lines. Uploaded shared backgrounds take priority. `view=cards` and `view=topology` select the view.

`optical-glass` explicitly exercises the shared WebGL experiment even with a software renderer. `web-liquid-glass` follows the product setting and its fallback policy. The renderer status appears in the Background dialog.

## Verification

Run the existing frontend and preview tests as described in the README. Browser verification should compare DOM geometry, text and computed typography against Classic after layout settles. For displacement, compare a grid screenshot with the edge filter enabled and disabled. Test actual target devices for visual quality, GPU utilization and power use. Linux WebKit automation is useful coverage for the engine and does not establish macOS Safari or iOS compatibility.
