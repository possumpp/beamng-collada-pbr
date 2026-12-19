# BeamNG Collada (.dae) + PBR Toolkit for Blender 5.x

A fast, pure-Python Collada (`.dae`) importer, exporter, and vehicle preparation toolkit for **Blender 5.0+** and **BeamNG.drive**.

## Features
- **High-Speed `.dae` Import & Export:** Uses vectorized `foreach_get` / `foreach_set` mesh construction to import and export high-poly vehicle meshes with `Z_UP` orientation, multi-UV sets (`UVMap`, `UVMap.001`), and vertex colors.
- **Exact Custom Split Normals & Crease Detection:** Restores per-loop split normals from `.dae` files and automatically flags hard edges via **Mark Sharp from Normals** (with adjustable angle threshold).
- **Outliner Collection Auto-Sorting:** Organizes imported vehicle parts into structured Collections (`Body & Panels`, `Glass & Lights`, `Interior`, `Wheels & Suspension`, `Engine & Mechanical`, and `Collisions`).
- **BeamNG `v1.5` PBR & `glowMap` Material Loader:**
  - Reads `*.materials.json` locally and from your configured `BeamNG.drive\content\vehicles` folder (including `common.zip` and donor vehicle `.zip` archives in memory).
  - Wires `baseColorMap`, `normalMap` (with automatic `DirectX -> OpenGL` green channel flip), `roughnessMap`, `metallicMap`, `opacityMap`, `emissiveMap`, and solid `baseColorFactor` / `emissiveFactor` values.
  - Resolves BeamNG `glowMap` light sub-materials (`*_lights`) so headlight signals and low/high beam meshes load with their base light textures.
- **`BeamNG Tools` Sidebar (`View3D -> N-Panel -> BeamNG Tools`):**
  - **Snap Vehicle to Ground (`Z = 0`):** Shifts visible vehicle meshes vertically so the lowest tire contact point sits at BeamNG's `Z = 0.0m` floor height.
  - **Toggle Reference Floor (`Z = 0`):** Creates or toggles a non-exported ground plane at `Z = 0` for checking tire contact and light throw.
  - **Apply BeamNG Lighting & Tone Map:** Configures official BeamNG `.exr` HDRI world lighting and **GT7** tone mapping (with automatic Nishita Sky + AgX fallback if optional BeamNG lighting files aren't installed).
  - **Interactive Light & Ground Glow Helpers:** Spawn directional light helpers in the viewport with live preview updates and built-in presets for `Low Beam`, `High Beam`, `Turn Signal L/R`, `Brake`, `Reverse`, `Running / DRL`, `Interior / Trunk / Door Light`, and US-spec compound overrides (`Brake + Turn Signal L/R`, `Running / DRL + Signal L/R`). Toggle **Emit Spotlight / Ground Glow** on or off—disabled lights export as commented-out (`//`) lines in `.jbeam` so they can be uncommented anytime.
  - **Quick Part Renamer & Transform Prep:** One-click standard BeamNG part naming (`_body`, `_door_L/R`, `_hood`, `_trunk`, `_bumper_F/R`, `_steer`, etc.), `(0, 0, 0)` flexbody origin setup, and prop pivot centering.
  - **One-Click Full Mod Export (`Export Full BeamNG Mod`):** Generates `<prefix>.dae`, `main.materials.json` (`v1.5` PBR with automatic `glowMap` stages), `<prefix>_generated.jbeam` (`flexbodies`, `props`, `glowMap`, and `spotLights`), and bundles linked textures into your Project Base Folder.

---

## Installation
1. Download the latest `beamng_collada_pbr.zip` from the **Releases** page.
2. Open Blender 5.0+ and go to **Edit -> Preferences -> Get Extensions**.
3. Click the top-right dropdown (`v`) -> **Install from Disk...** and select `beamng_collada_pbr.zip`.
4. Restart Blender.

---

## Optional Setup for 1:1 In-Game Materials & Lighting
Open **Edit -> Preferences -> Add-ons -> BeamNG Collada (.dae) + PBR** to configure:
- **BeamNG Vehicles / Content Folder:** Point to your legitimate `...\BeamNG.drive\content\vehicles` folder so shared vanilla textures inside `common.zip` load automatically when importing vehicles.
- **Extra Shared / Common Folder (Optional):** Point to an extracted `vehicles\common` folder or custom shared texture library.
- **BeamNG Environment HDRI (.exr / .hdr):** Point to any `.exr` sky map from the official [BeamNG Blender Lighting Workflow](https://beamng.com "BeamNG Blender Lighting Workflow") pack.
- **Official BeamNG Lighting Extensions (Recommended):** Installing `gt7_tonemapping_manager.zip` and `beamng_light_validation.py` from BeamNG's documentation enables exact in-game **GT7** tone mapping and real-world lighting units (`candela`, `lumens`, `Kelvin`, `nits`).

---

## Step-by-Step Vehicle Prep & Export Guide
1. **Set Project Prefix & Folder:** Press `N` in the 3D Viewport, open the **BeamNG Tools** tab, and enter your **Vehicle Prefix** (e.g., `cypher`) and **Project Base Folder**.
2. **Align to Ground (`Z = 0`):** Click **Snap Vehicle to Ground (`Z = 0`)** and **Toggle Reference Floor (`Z = 0`)** to verify the tires rest cleanly on the floor and the vehicle faces `-Y` forward with `+Z` up.
3. **Preview with BeamNG Lighting:** Click **Apply BeamNG Lighting & Tone Map** and switch the viewport to **Material Preview** or **Rendered** (`Z`) to check paint roughness, clearcoat, and glass.
4. **Separate & Rename Parts:** Split moving panels (doors, hood, trunk, bumpers, glass, steering wheel) into separate mesh objects and use the **Quick Part Renamer** buttons so every part follows BeamNG naming conventions and sorts into its Collection.
5. **Place Light & Ground Glow Helpers:** Place the 3D Cursor (`Shift + Right-Click`) at your headlight projectors, turn signals, taillights, or interior/door lamps and click **Add Light Helper at 3D Cursor**. Pick the matching **Function** preset and toggle **Emit Spotlight / Ground Glow** as needed.
6. **Apply Transforms & Origins:**
   - Select all deformable body panels (`_body`, doors, hood, trunk, bumpers, glass) and click **Prep Flexbody (`Origin 0,0,0`)**.
   - Select rotating props (steering wheel, pedals, gauge needles) and click **Set Prop Pivot to Geometry** (or place the 3D Cursor at the exact rotation hinge and set origin to 3D Cursor).
7. **Export:** Click **Export Full BeamNG Mod** to write `<prefix>.dae`, `main.materials.json`, `<prefix>_generated.jbeam`, and bundled textures into your Project Base Folder (or **Export .dae Only** for geometry alone). Any helper objects inside **`BeamNG_Helpers`** are automatically excluded.
