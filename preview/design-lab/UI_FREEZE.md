# HardwareStatus 3.3 UI design freeze

The user approved the A2 Liquid Glass appearance. This change finishes the control colors and freezes the Dashboard design for core feature development.

## Scope

- Liquid Glass navigation, WAN tabs, view switches, settings, background controls and language controls use neutral translucent surfaces.
- Secondary labels and device types use theme-aware neutral text. Online, warning and error colors retain their status meaning. A zero attention count uses neutral text.
- Classic and Auto remain available. Auto and rendering failures retain the existing Classic fallback.
- Card content, geometry, typography, topology, A2 rendering and its parameters remain unchanged. The gateway height remains 204.45px in the desktop Preview.

## Verification

The synthetic Preview passed Chromium and Linux WebKit checks in light and dark themes with the original, light field and grid backgrounds. The checks cover card geometry against Classic, gateway alignment, selected controls, zero and nonzero attention counts, WAN switching, language switching, settings dialogs, topology and a synthetic custom background. Text and status colors reached at least 4.91 to 1 against the representative card samples used by the test. Arbitrary custom images can differ.

The [test summary](ui-freeze-results.json) records the checked scenarios. The browser regression can be rerun with `web/material-lab/qualify-frozen-ui.cjs` and a synthetic Preview URL in `LAB_URL`.

Screenshots and detailed results are saved in the local UI freeze evidence directory. Real Windows Chrome, macOS Safari, Android Chrome and Fold7 device performance qualification remains PENDING. Linux WebKit is not a substitute for Safari device evidence.

## Rollback

The pre-freeze revision is `b57bd074148cc365784a39ed40dd189a283c291d`. Revert the UI freeze commit to restore the previous control styles. The A2 integration and historical material experiments remain in Git.

No production deployment or PR merge is part of this phase.
