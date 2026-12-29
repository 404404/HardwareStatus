# A2 WebGL shader

The shader source comes from [archisvaze/liquid-glass](https://github.com/archisvaze/liquid-glass/tree/dd9e4acdbd614fa4335e51da0540f3b5e5811296), under the MIT license included in `LICENSE.txt`.

`shaders.js` exports the original fragment shader and a vertex shader with the Three.js attributes made explicit. The Dashboard uses the fragment shader's rounded surface, refraction and highlight equations. `js/liquid-glass.js` adapts the viewport coordinates, topology grid, shadow pass and background texture sampling. It preblurs the background once when it changes, with the original shader sampling loop available when Canvas 2D filtering is unavailable.

The material lab imports the same source. Its SVG and nordify implementations remain in `material-lab/vendor` with their license notices.
