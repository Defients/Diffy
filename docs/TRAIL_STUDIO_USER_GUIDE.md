# Dïffy Trail Studio

Open **Trail Studio** from the Nest or double-click Dïffy’s Windows tray icon. To start the editor alongside Dïffy from a source checkout, run `python -m diffy --studio`. To open a particular trail at launch, use `python -m diffy --preset solar_flare --studio`.

## Try a look

1. In **Appearance**, choose a color theme. Each strip shows the five colors that shape the creature’s glow. Use **Normal** to return to 100% size. Adjust the opacity or scale trails with the body.
2. To make a personal palette, pick a theme under **Copy colors from**, then select any swatch to edit it. Editing a color or choosing **Randomize colors** activates the custom palette. **Use custom** returns to that palette after you try a different theme.
3. Try the flight paths under the preview. **Pause** freezes the preview while you inspect the effect. **Preview on desktop** controls whether ordinary edits appear on the desktop as you make them.
4. Choose **Apply** to save your edits or **Revert** to return to the last applied settings. **Undo** and **Redo** step through recent changes. The footer shows when changes still need applying.

Appearance changes keep the companion’s identity intact.

## Find a trail

**Presets** shows bundled effects and personal presets. Search by keyword, filter by collection, or sort by name, category or performance. Stars mark favorites. Select **Clear** to reset the filters.

**Choosing a preset applies and saves it immediately**, even with desktop preview off. Save a custom trail first if you want to keep it. Pending appearance and motion edits still need **Apply**.

- **Show trails** controls trail visibility. **Clear trails** removes existing strokes and particles from the desktop and preview.
- **Adaptive tail** lets Dïffy temporarily switch trails to suit its mood. Your saved preset stays in place.
- **Reset preset** reloads the bundled definition of the current trail. If the current preset is custom, it selects Nebula Silk.
- **Save as preset…** saves a named personal copy. Custom presets normally live under `%APPDATA%\Diffy\presets`.

## Fine-tune movement and effects

| Tab | What you can change |
| --- | --- |
| **Motion** | Start from a movement style, adjust windup and recovery, or tune an individual maneuver. **Clear override** restores that maneuver’s defaults. |
| **Trails** | Change shape, head and tail colors, length, width, glow, opacity, intensity and speed response. Choose how mood affects the trail, set quality, and reduce motion or flashing. |
| **Preview** | Set flight path, background and playback speed. Scrubbing pauses playback. Inspect preview performance and the desktop’s measured frame rate, timing and particle counts separately. |

Scroll within a tab to reach options on smaller screens. Keyboard focus follows **Tab** and **Shift+Tab**. Press **Space** to activate a focused switch or button.

## Expert mode

Turn on **Expert mode** in the header to reveal **Layers** and **Manage**. Turning it off hides those tabs and keeps your edits.

### Layers

Select a layer to edit it. Select the active layer again to turn it on or off. Add up to four layers, duplicate or delete them, reorder with the arrows, or use **Solo** to isolate one. **Copy** and **Paste** transfer layer settings.

Choose a palette or drag a stop on the gradient. Use **+ Stop** and **- Stop** to add and remove stops. Select a stop to adjust its position, color and opacity. Enter a color as `#RRGGBB` and press **Enter**, or use **Pick**.

The controls below the gradient are grouped by geometry, time, color, blend, glow, particles, motion, behavior and quality. Available controls depend on the layer’s shape.

### Manage

Save, duplicate, rename or delete personal presets. Import and export JSON files to move a trail between libraries.

For variations, choose a mode and check the settings you want to keep. **Randomize** generates a new result, **Use seed** applies a specific seed, and **Undo roll** returns to the previous variation. Share the recipe string to reproduce a variation from the same starting preset.
