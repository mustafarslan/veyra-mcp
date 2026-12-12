# Live test, 2026-12-12

Setup: Windows 11, RTX 5090, Elgato 4K Pro (PCIe), Xbox Series X, GTA 6, HDR10, 4K 30 fps 10-bit
capture, 120 Hz VRR TV. Veyra 2.2.5 built from the `feat/control-tuning` branch, VFG 2X.

| Check | Result |
|---|---|
| 10 s measurement | 60.1 fps, 1% low 58.0 (submitted), no late or dropped frames, GPU 57% |
| 6 s recording | Saved; HDR, 351 frames |
| Changing options | Two changed, each reported with the value in effect |
| Requests that must fail | Refused; the settings stayed as they were |
| Ending without keeping | All 99 options and the detailed settings equal the start |

## Capture fault

Four times that day the picture turned green and shifted. It happened with 60 and 30 fps capture, and
with Veyra's effects off. `reconnect_capture` fixed it. Once, opening the card in another program also
fixed it, which points to the card or its driver. The cause is not proven.

## Not tested

- The last build in fast motion: in that measurement and recording the car was parked.
- Ending a session on the real Veyra after the MCP server was killed. Automated tests cover it.
- AMD and Intel cards, other capture cards, other sources.
- Most options on a live picture.
