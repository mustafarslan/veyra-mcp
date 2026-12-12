# veyra-mcp design

**Intent.** Let Claude tune Veyra while the user plays a console game through a capture card,
aiming for the best picture the PC can sustain.

**Goals**
- Measure performance, look at real frames, change one setting at a time, compare.
- Hold a stable frame rate first, then get the best picture. Use 3X or 4X frame generation only
  if it is stable and artifacts stay low.
- The user sees before and after, and approves every change that is kept. Otherwise the original
  settings return.

**Non-goals.** Changing game or console settings. Replacing Veyra's Auto Configure. Judging
stutter from still frames.

**Anti-goals.** Losing the user's settings. Publishing clips, tokens or personal paths.

**Approaches considered**
1. Separate MCP server and skill, plus one small PR to Veyra for missing routes. **Chosen:** least
   C++ work, and reviewable. Cost: it depends on PR #651 and on keeping the two in step.
2. MCP server inside Veyra's repo. Easier to find, but a bigger review that overlaps #651.
3. MCP built into the Veyra app. Nothing extra to install, but the most C++ work.

**Veyra PR, three commits:** read-only metrics and saved file paths; fine settings for frame
generation, content rate, SR and NR; backup preset save and delete. Every write uses the same
setter as the interface. Local control stays off by default.

**Constraints.** Loopback and token only. Recording adds GPU load, so statistics are measured with
recording off. Only one PR to Veyra, opened after #651 is merged or adopted.
