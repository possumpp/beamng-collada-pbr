import json
import math
import os
import shutil
import xml.etree.ElementTree as ET
import zipfile

import bmesh
import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    StringProperty,
)
from bpy_extras.io_utils import ExportHelper, ImportHelper
from mathutils import Matrix, Vector

EXPORT_COLLADA_NS = "http://collada.org"
HELPER_COL_NAME = "BeamNG_Helpers"


# ---------------------------------------------------------------------------
# Preferences & Scene Properties
# ---------------------------------------------------------------------------

class BeamNGColladaPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    beamng_content_dir: StringProperty(
        name="BeamNG Vehicles / Content Folder",
        description="Path to BeamNG.drive\\content\\vehicles (reads common.zip & shared zips in memory)",
        subtype="DIR_PATH",
        default="",
    )
    beamng_common_dir: StringProperty(
        name="Extra Shared / Common Folder (Optional)",
        description="Optional path to an extracted vehicles\\common folder or custom mod library",
        subtype="DIR_PATH",
        default="",
    )
    beamng_hdri_path: StringProperty(
        name="BeamNG Environment HDRI (.exr / .hdr)",
        description="Optional official BeamNG .exr sky map for matched viewport lighting",
        subtype="FILE_PATH",
        default="",
    )

    def draw(self, context):
        layout = self.layout
        layout.label(text="Shared Game Assets & Official Lighting Paths:")
        layout.prop(self, "beamng_content_dir")
        layout.prop(self, "beamng_common_dir")
        layout.prop(self, "beamng_hdri_path")


class BeamNGSceneSettings(bpy.types.PropertyGroup):
    project_dir: StringProperty(
        name="Project Base Folder",
        description="Target mod output folder (e.g. D:\\BeamNG_Mods\\cypher\\vehicles\\cypher)",
        subtype="DIR_PATH",
        default="",
    )
    vehicle_prefix: StringProperty(
        name="Vehicle Prefix",
        description="Internal vehicle prefix used for mesh and material naming (e.g. cypher)",
        default="cypher",
    )
    copy_textures_on_export: BoolProperty(
        name="Bundle Textures into Project Folder",
        description="Copy linked PNG/DDS textures into the Project Base Folder when generating main.materials.json",
        default=True,
    )


LIGHT_FUNCTION_PRESETS = {
    "lowbeam": {
        "light_type": "SPOTLIGHT",
        "light_color": (1.0, 0.96, 0.90),
        "intensity": 4.5,
        "light_range": 45.0,
        "inner_angle": 35.0,
        "outer_angle": 75.0,
        "emit_spotlight": True,
    },
    "highbeam": {
        "light_type": "SPOTLIGHT",
        "light_color": (1.0, 0.98, 0.95),
        "intensity": 8.0,
        "light_range": 95.0,
        "inner_angle": 22.0,
        "outer_angle": 48.0,
        "emit_spotlight": True,
    },
    "signal_L": {
        "light_type": "POINTLIGHT",
        "light_color": (1.0, 0.45, 0.02),
        "intensity": 1.2,
        "light_range": 3.5,
        "inner_angle": 60.0,
        "outer_angle": 120.0,
        "emit_spotlight": False,
    },
    "signal_R": {
        "light_type": "POINTLIGHT",
        "light_color": (1.0, 0.45, 0.02),
        "intensity": 1.2,
        "light_range": 3.5,
        "inner_angle": 60.0,
        "outer_angle": 120.0,
        "emit_spotlight": False,
    },
    "brake": {
        "light_type": "POINTLIGHT",
        "light_color": (1.0, 0.04, 0.02),
        "intensity": 1.8,
        "light_range": 5.0,
        "inner_angle": 60.0,
        "outer_angle": 120.0,
        "emit_spotlight": False,
    },
    "reverse": {
        "light_type": "SPOTLIGHT",
        "light_color": (0.95, 0.97, 1.0),
        "intensity": 2.5,
        "light_range": 12.0,
        "inner_angle": 45.0,
        "outer_angle": 95.0,
        "emit_spotlight": True,
    },
    "running": {
        "light_type": "POINTLIGHT",
        "light_color": (1.0, 0.97, 0.92),
        "intensity": 1.0,
        "light_range": 3.0,
        "inner_angle": 60.0,
        "outer_angle": 120.0,
        "emit_spotlight": False,
    },
    "dome": {
        "light_type": "POINTLIGHT",
        "light_color": (1.0, 0.88, 0.72),
        "intensity": 0.8,
        "light_range": 2.2,
        "inner_angle": 80.0,
        "outer_angle": 140.0,
        "emit_spotlight": False,
    },
        "brake_signal_L": {
        "light_type": "POINTLIGHT",
        "light_color": (1.0, 0.04, 0.02),
        "intensity": 1.8,
        "light_range": 5.0,
        "inner_angle": 60.0,
        "outer_angle": 120.0,
        "emit_spotlight": False,
    },
    "brake_signal_R": {
        "light_type": "POINTLIGHT",
        "light_color": (1.0, 0.04, 0.02),
        "intensity": 1.8,
        "light_range": 5.0,
        "inner_angle": 60.0,
        "outer_angle": 120.0,
        "emit_spotlight": False,
    },
    "running_signal_L": {
        "light_type": "POINTLIGHT",
        "light_color": (1.0, 0.97, 0.92),
        "signal_color": (1.0, 0.45, 0.02),
        "intensity": 1.2,
        "light_range": 3.5,
        "inner_angle": 60.0,
        "outer_angle": 120.0,
        "emit_spotlight": False,
    },
    "running_signal_R": {
        "light_type": "POINTLIGHT",
        "light_color": (1.0, 0.97, 0.92),
        "signal_color": (1.0, 0.45, 0.02),
        "intensity": 1.2,
        "light_range": 3.5,
        "inner_angle": 60.0,
        "outer_angle": 120.0,
        "emit_spotlight": False,
    },
}


def _sync_light_helper_obj(obj):
    if obj is None or obj.type != "LIGHT" or not obj.beamng_light.is_beamng_light:
        return
    lp = obj.beamng_light
    is_compound = lp.light_function in ("brake_signal_L", "brake_signal_R", "running_signal_L", "running_signal_R")
    obj.data.type = "SPOT" if lp.light_type == "SPOTLIGHT" else "POINT"
    obj.data.color = lp.signal_color if (is_compound and lp.preview_signal_state) else lp.light_color
    obj.data.energy = (lp.intensity * 40.0) if lp.emit_spotlight else 0.0
    if hasattr(obj.data, "use_custom_distance"):
        obj.data.use_custom_distance = True
        obj.data.cutoff_distance = lp.light_range
    if obj.data.type == "SPOT":
        obj.data.spot_size = math.radians(lp.outer_angle)
        obj.data.spot_blend = max(0.05, min(1.0, 1.0 - (lp.inner_angle / max(lp.outer_angle, 1.0))))


def _on_light_prop_update(self, context):
    obj = getattr(self, "id_data", None) or getattr(context, "active_object", None)
    _sync_light_helper_obj(obj)


def _on_light_function_update(self, context):
    if self.get("_applying_preset"):
        return
    preset = LIGHT_FUNCTION_PRESETS.get(self.light_function)
    if preset:
        self["_applying_preset"] = True
        try:
            self.light_type = preset["light_type"]
            self.light_color = preset["light_color"]
            if "signal_color" in preset:
                self.signal_color = preset["signal_color"]
            self.intensity = preset["intensity"]
            self.light_range = preset["light_range"]
            self.inner_angle = preset["inner_angle"]
            self.outer_angle = preset["outer_angle"]
            self.emit_spotlight = preset["emit_spotlight"]
        finally:
            self["_applying_preset"] = False
    _on_light_prop_update(self, context)


class BeamNGLightHelperProps(bpy.types.PropertyGroup):
    is_beamng_light: BoolProperty(default=False)

    light_function: EnumProperty(
        name="Function",
        description="BeamNG electrics signal that controls this light (auto-applies realistic beam presets)",
        items=[
            ("lowbeam", "Low Beam", "Low-beam headlight"),
            ("highbeam", "High Beam", "High-beam headlight"),
            ("signal_L", "Turn Signal Left", "Left turn indicator"),
            ("signal_R", "Turn Signal Right", "Right turn indicator"),
            ("brake", "Brake Light", "Brake light"),
            ("reverse", "Reverse Light", "Reverse backup light"),
            ("running", "Running / DRL", "Daytime running / parking light"),
            ("dome", "Interior / Trunk / Door Light", "Interior cabin, trunk, or door courtesy light"),
            ("brake_signal_L", "Brake + Turn Signal Left", "US-spec combined brake and left turn signal override"),
            ("brake_signal_R", "Brake + Turn Signal Right", "US-spec combined brake and right turn signal override"),
            ("running_signal_L", "Running / DRL + Signal Left", "Combined DRL/parking light with left turn signal override"),
            ("running_signal_R", "Running / DRL + Signal Right", "Combined DRL/parking light with right turn signal override"),
        ],
        default="lowbeam",
        update=_on_light_function_update,
    )
    emit_spotlight: BoolProperty(
        name="Emit Spotlight / Ground Glow",
        description="When checked, exports active SPOTLIGHT/POINTLIGHT to .jbeam; when unchecked, exports commented-out (//) line",
        default=True,
        update=_on_light_prop_update,
    )
    light_type: EnumProperty(
        name="Beam Type",
        items=[
            ("SPOTLIGHT", "Spotlight (Directional Cone)", "Directional spotlight cone for headlights/reverse/puddle lamps"),
            ("POINTLIGHT", "Point Light (Omni Glow)", "Omnidirectional glow for interior dome/trunk/marker lights"),
        ],
        default="SPOTLIGHT",
        update=_on_light_prop_update,
    )
    light_color: FloatVectorProperty(
        name="Primary / Steady Color",
        subtype="COLOR",
        size=3,
        min=0.0,
        max=1.0,
        default=(1.0, 0.96, 0.90),
        update=_on_light_prop_update,
    )
    signal_color: FloatVectorProperty(
        name="Signal Override Color",
        description="Secondary color used when turn signal is active (e.g. amber for DRL switchbacks)",
        subtype="COLOR",
        size=3,
        min=0.0,
        max=1.0,
        default=(1.0, 0.45, 0.02),
        update=_on_light_prop_update,
    )
    preview_signal_state: BoolProperty(
        name="Preview Signal Color in Viewport",
        description="Toggle between Primary/Steady color and Signal Override color in the 3D Viewport",
        default=False,
        update=_on_light_prop_update,
    )
    intensity: FloatProperty(
        name="Intensity",
        description="Light brightness in BeamNG units (1.0 - 15.0 typical)",
        min=0.05,
        max=100.0,
        default=4.5,
        update=_on_light_prop_update,
    )
    light_range: FloatProperty(
        name="Range (m)",
        description="Maximum throw distance in meters",
        min=0.2,
        max=250.0,
        default=45.0,
        update=_on_light_prop_update,
    )
    inner_angle: FloatProperty(
        name="Inner Cone (deg)",
        min=1.0,
        max=170.0,
        default=35.0,
        update=_on_light_prop_update,
    )
    outer_angle: FloatProperty(
        name="Outer Cone (deg)",
        min=5.0,
        max=179.0,
        default=75.0,
        update=_on_light_prop_update,
    )


def _get_prefs(context):
    addon = context.preferences.addons.get(__package__)
    return addon.preferences if addon else None


# ---------------------------------------------------------------------------
# Fast XML & Collection Helpers
# ---------------------------------------------------------------------------

def _local(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _find_child(el, name):
    for child in el:
        if _local(child.tag) == name:
            return child
    return None


def _findall_children(el, name):
    return [child for child in el if _local(child.tag) == name]


def _findall_descendants(el, name):
    return [desc for desc in el.iter() if _local(desc.tag) == name]


def _parse_floats(text):
    return [float(x) for x in text.split()] if text else []


def _parse_ints(text):
    return [int(x) for x in text.split()] if text else []


def _get_or_create_collection(name, parent):
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        parent.children.link(col)
    return col


def _move_obj_to_collection(obj, target_col):
    for col in list(obj.users_collection):
        col.objects.unlink(obj)
    target_col.objects.link(obj)


def _categorize_part(obj_name):
    low = obj_name.lower()
    if any(k in low for k in ("colmesh", "bounds", "collision")):
        return "Collisions"
    if any(k in low for k in ("wheel", "tire", "tyre", "brake", "caliper", "rotor", "hub", "susp", "strut", "spring", "axle")):
        return "Wheels & Suspension"
    if any(k in low for k in ("glass", "window", "windshield", "headlight", "taillight", "light", "lamp", "signal", "mirror")):
        return "Glass & Lights"
    if any(k in low for k in ("seat", "dash", "steer", "interior", "console", "pedal", "shifter", "gauge", "needle", "carpet", "roof_int")):
        return "Interior"
    if any(k in low for k in ("engine", "exhaust", "radiator", "intercooler", "turbo", "intake", "battery")):
        return "Engine & Mechanical"
    if any(k in low for k in ("door", "hood", "bonnet", "trunk", "tailgate", "bumper", "fender", "spoiler", "wing", "skirt", "grille", "body", "chassis", "frame")):
        return "Body & Panels"
    return "Misc Parts"


# ---------------------------------------------------------------------------
# BeamNG v1.5 PBR Material & Archive Scanner
# ---------------------------------------------------------------------------

def _scan_material_sources(folder_path, extra_dirs):
    mat_defs = {}
    search_dirs = []
    zip_archives = []

    def add_dir(d):
        if d and os.path.isdir(d) and d not in search_dirs:
            search_dirs.append(d)

    add_dir(folder_path)
    add_dir(os.path.dirname(folder_path))
    for ed in extra_dirs:
        if ed:
            abs_ed = bpy.path.abspath(ed)
            add_dir(abs_ed)
            add_dir(os.path.join(abs_ed, "common"))

    for base_dir in list(search_dirs):
        for root_dir, _, files in os.walk(base_dir):
            add_dir(root_dir)
            for fn in files:
                low_fn = fn.lower()
                full = os.path.join(root_dir, fn)
                if low_fn.endswith(".materials.json"):
                    try:
                        with open(full, "r", encoding="utf-8", errors="ignore") as f:
                            data = json.load(f)
                        if isinstance(data, dict):
                            for key, val in data.items():
                                if isinstance(val, dict):
                                    map_to = val.get("mapTo") or val.get("name") or key
                                    mat_defs[map_to.lower()] = val
                                    mat_defs[key.lower()] = val
                    except Exception:
                        pass
                elif low_fn.endswith(".zip") and (low_fn == "common.zip" or root_dir == base_dir):
                    if full not in zip_archives:
                        zip_archives.append(full)

    zip_index = {}
    for zpath in zip_archives:
        try:
            with zipfile.ZipFile(zpath, "r") as zf:
                for member in zf.namelist():
                    low_m = member.lower()
                    if low_m.endswith(".materials.json"):
                        try:
                            data = json.loads(zf.read(member).decode("utf-8", errors="ignore"))
                            if isinstance(data, dict):
                                for key, val in data.items():
                                    if isinstance(val, dict):
                                        map_to = val.get("mapTo") or val.get("name") or key
                                        mat_defs.setdefault(map_to.lower(), val)
                                        mat_defs.setdefault(key.lower(), val)
                        except Exception:
                            pass
                    elif low_m.endswith((".png", ".dds", ".jpg", ".tga")):
                        bname = os.path.basename(low_m)
                        stem = os.path.splitext(bname)[0]
                        zip_index.setdefault(low_m, (zpath, member))
                        zip_index.setdefault(bname, (zpath, member))
                        zip_index.setdefault(stem, (zpath, member))
        except Exception:
            pass

    return mat_defs, search_dirs, zip_index


def _resolve_texture_source(tex_rel, search_dirs, zip_index):
    if not tex_rel:
        return None, None
    cleaned = tex_rel.replace("\\", "/").lstrip("/")
    base_name = os.path.basename(cleaned)
    stem = os.path.splitext(base_name)[0]

    for d in search_dirs:
        direct = os.path.join(d, cleaned)
        if os.path.isfile(direct):
            return "FILE", direct
        flat = os.path.join(d, base_name)
        if os.path.isfile(flat):
            return "FILE", flat
        for ext in (".png", ".dds", ".jpg", ".tga"):
            cand = os.path.join(d, stem + ext)
            if os.path.isfile(cand):
                return "FILE", cand

    for key in (cleaned.lower(), base_name.lower(), stem.lower()):
        if key in zip_index:
            return "ZIP", zip_index[key]

    return None, None


def _load_image_cached(src_type, src_val, colorspace="sRGB", cache_dir=None, image_cache=None):
    cache_key = (src_type, src_val, colorspace)
    if image_cache is not None and cache_key in image_cache:
        return image_cache[cache_key]

    if src_type == "FILE":
        norm = os.path.normpath(src_val)
        img = bpy.data.images.load(norm, check_existing=True)
    elif src_type == "ZIP" and cache_dir:
        zpath, member = src_val
        os.makedirs(cache_dir, exist_ok=True)
        out_path = os.path.join(cache_dir, os.path.basename(member))
        if not os.path.isfile(out_path):
            with zipfile.ZipFile(zpath, "r") as zf:
                with open(out_path, "wb") as out_f:
                    out_f.write(zf.read(member))
        img = bpy.data.images.load(out_path, check_existing=True)
    else:
        return None

    try:
        img.colorspace_settings.name = colorspace
    except Exception:
        pass
    if image_cache is not None:
        image_cache[cache_key] = img
    return img


def _extract_stage_prop(mat_data, prop_name):
    if prop_name in mat_data:
        v = mat_data[prop_name]
        return v[0] if isinstance(v, list) and v else v
    stages = mat_data.get("Stages")
    if isinstance(stages, list):
        for st in stages:
            if isinstance(st, dict) and prop_name in st:
                v = st[prop_name]
                return v[0] if isinstance(v, list) and v else v
    return None


def _extract_stage_color(mat_data, prop_name):
    val = mat_data.get(prop_name)
    if val is None:
        stages = mat_data.get("Stages")
        if isinstance(stages, list):
            for st in stages:
                if isinstance(st, dict) and prop_name in st:
                    val = st[prop_name]
                    break
    if isinstance(val, list):
        if len(val) >= 3 and all(isinstance(x, (int, float)) for x in val[:3]):
            return (
                float(val[0]),
                float(val[1]),
                float(val[2]),
                float(val[3]) if len(val) > 3 else 1.0,
            )
        if val and isinstance(val[0], list) and len(val[0]) >= 3:
            c = val[0]
            return (
                float(c[0]),
                float(c[1]),
                float(c[2]),
                float(c[3]) if len(c) > 3 else 1.0,
            )
    return None


def _find_material_def(mat_name, mat_defs):
    clean_key = mat_name.lower()
    if clean_key.endswith("-material"):
        clean_key = clean_key[:-9]
    mdef = mat_defs.get(clean_key) or mat_defs.get(mat_name.lower())
    if mdef:
        has_maps = any(
            _extract_stage_prop(mdef, k)
            for k in ("baseColorMap", "diffuseMap", "normalMap", "emissiveMap", "glowMap")
        )
        if has_maps:
            return mdef
    # Fallback for BeamNG glowMap sub-materials (e.g. *_headlights_signal_L -> *_lights)
    if any(k in clean_key for k in ("light", "signal", "brake", "reverse", "lowhigh", "drl", "lamp")):
        prefix = clean_key.split("_")[0]
        for cand_key in (f"{prefix}_lights", f"{prefix}_main"):
            if cand_key in mat_defs:
                return mat_defs[cand_key]
        for k, v in mat_defs.items():
            if k.startswith(prefix + "_") and k.endswith("_lights"):
                return v
    return mdef


def _build_pbr_material(mat_name, mat_defs, search_dirs, zip_index, cache_dir, image_cache, flip_normal_green=True):
    existing = bpy.data.materials.get(mat_name)
    if existing is not None:
        return existing

    mat = bpy.data.materials.new(name=mat_name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (450, 0)

    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (120, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    mdef = _find_material_def(mat_name, mat_defs)
    if not mdef:
        return mat

    base_map = _extract_stage_prop(mdef, "baseColorMap") or _extract_stage_prop(mdef, "diffuseMap")
    norm_map = _extract_stage_prop(mdef, "normalMap")
    rough_map = _extract_stage_prop(mdef, "roughnessMap")
    metal_map = _extract_stage_prop(mdef, "metallicMap")
    opac_map = _extract_stage_prop(mdef, "opacityMap")
    emis_map = _extract_stage_prop(mdef, "emissiveMap") or _extract_stage_prop(mdef, "glowMap")

    base_col = _extract_stage_color(mdef, "baseColorFactor") or _extract_stage_color(mdef, "diffuseColor")
    emis_col = _extract_stage_color(mdef, "emissiveFactor")
    rough_val = _extract_stage_prop(mdef, "roughnessFactor")
    metal_val = _extract_stage_prop(mdef, "metallicFactor")
    coat_val = _extract_stage_prop(mdef, "clearCoatFactor")

    if base_col:
        bsdf.inputs["Base Color"].default_value = base_col
        if base_col[3] < 0.999:
            bsdf.inputs["Alpha"].default_value = base_col[3]
    if isinstance(rough_val, (int, float)):
        bsdf.inputs["Roughness"].default_value = float(rough_val)
    if isinstance(metal_val, (int, float)):
        bsdf.inputs["Metallic"].default_value = float(metal_val)
    if isinstance(coat_val, (int, float)) and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = float(coat_val)
    if emis_col and "Emission Color" in bsdf.inputs:
        bsdf.inputs["Emission Color"].default_value = emis_col
        if any(c > 0.01 for c in emis_col[:3]) and "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = 1.5

    y_pos = 360

    def attach_tex(tex_rel, colorspace, target_input_name, connect_alpha=False):
        nonlocal y_pos
        if not isinstance(tex_rel, str):
            return None
        stype, sval = _resolve_texture_source(tex_rel, search_dirs, zip_index)
        if not stype:
            return None
        img = _load_image_cached(stype, sval, colorspace, cache_dir, image_cache)
        if img is None:
            return None
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.location = (-360, y_pos)
        tex.image = img
        if target_input_name in bsdf.inputs:
            nt.links.new(tex.outputs["Color"], bsdf.inputs[target_input_name])
        if connect_alpha and not opac_map and img.depth == 32:
            nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
        y_pos -= 280
        return tex

    attach_tex(base_map, "sRGB", "Base Color", connect_alpha=True)
    attach_tex(rough_map, "Non-Color", "Roughness")
    attach_tex(metal_map, "Non-Color", "Metallic")
    attach_tex(opac_map, "Non-Color", "Alpha")
    emis_tex = attach_tex(emis_map, "sRGB", "Emission Color")
    if emis_tex and "Emission Strength" in bsdf.inputs:
        bsdf.inputs["Emission Strength"].default_value = 2.0

    if isinstance(norm_map, str):
        stype, sval = _resolve_texture_source(norm_map, search_dirs, zip_index)
        if stype:
            img = _load_image_cached(stype, sval, "Non-Color", cache_dir, image_cache)
            if img is not None:
                tex = nt.nodes.new("ShaderNodeTexImage")
                tex.location = (-680, y_pos)
                tex.image = img
                nmap = nt.nodes.new("ShaderNodeNormalMap")
                nmap.location = (-120, y_pos)
                nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
                if flip_normal_green:
                    sep = nt.nodes.new("ShaderNodeSeparateColor")
                    sep.location = (-430, y_pos)
                    sub = nt.nodes.new("ShaderNodeMath")
                    sub.operation = "SUBTRACT"
                    sub.inputs[0].default_value = 1.0
                    sub.location = (-280, y_pos - 40)
                    comb = nt.nodes.new("ShaderNodeCombineColor")
                    comb.location = (-280, y_pos + 110)
                    nt.links.new(tex.outputs["Color"], sep.inputs["Color"])
                    nt.links.new(sep.outputs["Red"], comb.inputs["Red"])
                    nt.links.new(sep.outputs["Green"], sub.inputs[1])
                    nt.links.new(sub.outputs["Value"], comb.inputs["Green"])
                    nt.links.new(sep.outputs["Blue"], comb.inputs["Blue"])
                    nt.links.new(comb.outputs["Color"], nmap.inputs["Color"])
                else:
                    nt.links.new(tex.outputs["Color"], nmap.inputs["Color"])

    return mat


# ---------------------------------------------------------------------------
# Vectorized High-Speed Collada Importer
# ---------------------------------------------------------------------------

def _parse_dae_geometries(root):
    geometries = {}
    lib_geo = _find_child(root, "library_geometries")
    if lib_geo is None:
        return geometries

    for geo in _findall_children(lib_geo, "geometry"):
        gid = geo.attrib.get("id", "")
        gname = geo.attrib.get("name", gid)
        mesh_el = _find_child(geo, "mesh")
        if mesh_el is None:
            continue

        sources = {}
        for src in _findall_children(mesh_el, "source"):
            sid = src.attrib.get("id", "")
            farr = _find_child(src, "float_array")
            if farr is not None:
                vals = _parse_floats(farr.text)
                tech = _find_child(src, "technique_common")
                stride = 3
                if tech is not None:
                    acc = _find_child(tech, "accessor")
                    if acc is not None and "stride" in acc.attrib:
                        stride = int(acc.attrib["stride"])
                sources[sid] = (vals, stride)

        vert_map = {}
        verts_el = _find_child(mesh_el, "vertices")
        if verts_el is not None:
            vid = verts_el.attrib.get("id", "")
            for inp in _findall_children(verts_el, "input"):
                if inp.attrib.get("semantic") == "POSITION":
                    vert_map[vid] = inp.attrib.get("source", "").lstrip("#")

        prim_groups = []
        for tag_name in ("triangles", "polylist", "polygons"):
            for prim in _findall_children(mesh_el, tag_name):
                mat_sym = prim.attrib.get("material", "DefaultMaterial")
                inputs = []
                max_offset = 0
                for inp in _findall_children(prim, "input"):
                    sem = inp.attrib.get("semantic", "")
                    src_id = inp.attrib.get("source", "").lstrip("#")
                    offset = int(inp.attrib.get("offset", "0"))
                    set_idx = int(inp.attrib.get("set", "0"))
                    max_offset = max(max_offset, offset)
                    if sem == "VERTEX" and src_id in vert_map:
                        src_id = vert_map[src_id]
                    inputs.append((sem, src_id, offset, set_idx))
                stride = max_offset + 1
                vcount_el = _find_child(prim, "vcount")
                vcounts = _parse_ints(vcount_el.text) if vcount_el is not None else None
                p_els = _findall_children(prim, "p")
                if not p_els:
                    continue
                if vcounts is None and tag_name == "triangles":
                    indices = _parse_ints(p_els[0].text)
                    vcounts = [3] * (len(indices) // (3 * stride))
                elif vcounts is None and tag_name == "polygons":
                    indices = []
                    vcounts = []
                    for pel in p_els:
                        row = _parse_ints(pel.text)
                        vcounts.append(len(row) // stride)
                        indices.extend(row)
                else:
                    indices = _parse_ints(p_els[0].text)
                prim_groups.append((mat_sym, inputs, stride, vcounts, indices))
        geometries[gid] = (gname, sources, prim_groups)
    return geometries


def _node_matrix(node_el):
    mat = Matrix.Identity(4)
    for child in node_el:
        t = _local(child.tag)
        vals = _parse_floats(child.text)
        if t == "matrix" and len(vals) == 16:
            mat = mat @ Matrix((vals[0:4], vals[4:8], vals[8:12], vals[12:16]))
        elif t == "translate" and len(vals) >= 3:
            mat = mat @ Matrix.Translation(Vector(vals[:3]))
        elif t == "rotate" and len(vals) >= 4:
            axis = Vector(vals[:3])
            if axis.length > 0:
                mat = mat @ Matrix.Rotation(math.radians(vals[3]), 4, axis.normalized())
        elif t == "scale" and len(vals) >= 3:
            s = Matrix.Identity(4)
            s[0][0], s[1][1], s[2][2] = vals[0], vals[1], vals[2]
            mat = mat @ s
    return mat


def _build_blender_mesh_fast(
    mesh_name,
    geo_data,
    mat_binding,
    mat_defs,
    search_dirs,
    zip_index,
    cache_dir,
    image_cache,
    import_pbr,
    flip_green,
    mark_sharp,
    sharp_angle_deg,
):
    _, sources, prim_groups = geo_data
    me = bpy.data.meshes.new(mesh_name)
    pos_src_id = None
    for _, inputs, _, _, _ in prim_groups:
        for sem, src_id, _, _ in inputs:
            if sem == "VERTEX" and src_id in sources:
                pos_src_id = src_id
                break
        if pos_src_id:
            break
    if not pos_src_id:
        return me

    p_flat, p_stride = sources[pos_src_id]
    verts = [(p_flat[i], p_flat[i + 1], p_flat[i + 2]) for i in range(0, len(p_flat), p_stride)]
    faces = []
    face_mats = []
    uv_data_by_set = {}
    col_data_by_set = {}
    loop_normals = []
    has_any_normals = False
    mat_slot_map = {}

    for mat_sym, inputs, stride, vcounts, indices in prim_groups:
        target_mat_name = mat_binding.get(mat_sym, mat_sym)
        if target_mat_name not in mat_slot_map:
            if import_pbr:
                bmat = _build_pbr_material(
                    target_mat_name, mat_defs, search_dirs, zip_index, cache_dir, image_cache, flip_green
                )
            else:
                bmat = bpy.data.materials.get(target_mat_name) or bpy.data.materials.new(target_mat_name)
            me.materials.append(bmat)
            mat_slot_map[target_mat_name] = len(me.materials) - 1
        slot_idx = mat_slot_map[target_mat_name]

        p_off = 0
        norm_info = None
        uv_infos = []
        col_infos = []
        for sem, src_id, offset, set_idx in inputs:
            if sem == "VERTEX":
                p_off = offset
            elif sem == "NORMAL" and src_id in sources:
                norm_info = (sources[src_id], offset)
            elif sem == "TEXCOORD" and src_id in sources:
                uv_infos.append((set_idx, sources[src_id], offset))
                uv_data_by_set.setdefault(set_idx, [])
            elif sem == "COLOR" and src_id in sources:
                col_infos.append((set_idx, sources[src_id], offset))
                col_data_by_set.setdefault(set_idx, [])

        cursor = 0
        total_idx = len(indices)
        for vc in vcounts:
            if cursor + vc * stride > total_idx:
                break
            f_verts = [indices[cursor + k * stride + p_off] for k in range(vc)]
            if vc < 3 or len(set(f_verts)) < 3:
                cursor += vc * stride
                continue
            faces.append(f_verts)
            face_mats.append(slot_idx)
            for k in range(vc):
                base = cursor + k * stride
                if norm_info is not None:
                    (n_flat, n_stride), n_off = norm_info
                    ni = indices[base + n_off] * n_stride
                    if ni + 2 < len(n_flat):
                        nv = Vector((n_flat[ni], n_flat[ni + 1], n_flat[ni + 2]))
                        loop_normals.append(nv.normalized() if nv.length > 0 else Vector((0, 0, 1)))
                        has_any_normals = True
                    else:
                        loop_normals.append(None)
                else:
                    loop_normals.append(None)
                for set_idx, (u_flat, u_stride), u_off in uv_infos:
                    ui = indices[base + u_off] * u_stride
                    if ui + 1 < len(u_flat):
                        uv_data_by_set[set_idx].extend((u_flat[ui], u_flat[ui + 1]))
                    else:
                        uv_data_by_set[set_idx].extend((0.0, 0.0))
                for set_idx, (c_flat, c_stride), c_off in col_infos:
                    ci = indices[base + c_off] * c_stride
                    if ci + 2 < len(c_flat):
                        alpha = c_flat[ci + 3] if c_stride > 3 and ci + 3 < len(c_flat) else 1.0
                        col_data_by_set[set_idx].extend((c_flat[ci], c_flat[ci + 1], c_flat[ci + 2], alpha))
                    else:
                        col_data_by_set[set_idx].extend((1.0, 1.0, 1.0, 1.0))
            cursor += vc * stride

    me.from_pydata(verts, [], faces)
    if not me.polygons:
        return me

    num_polys = len(me.polygons)
    num_loops = len(me.loops)
    me.polygons.foreach_set("use_smooth", [True] * num_polys)
    if len(face_mats) == num_polys:
        me.polygons.foreach_set("material_index", face_mats)

    for set_idx in sorted(uv_data_by_set.keys()):
        flat_uvs = uv_data_by_set[set_idx]
        if len(flat_uvs) == num_loops * 2:
            lname = "UVMap" if set_idx == 0 else f"UVMap.{set_idx:03d}"
            uv_layer = me.uv_layers.new(name=lname)
            uv_layer.data.foreach_set("uv", flat_uvs)

    for set_idx in sorted(col_data_by_set.keys()):
        flat_cols = col_data_by_set[set_idx]
        if len(flat_cols) == num_loops * 4:
            cname = "Color" if set_idx == 0 else f"Color.{set_idx:03d}"
            attr = me.color_attributes.new(name=cname, type="FLOAT_COLOR", domain="CORNER")
            attr.data.foreach_set("color", flat_cols)

    if has_any_normals and len(loop_normals) == num_loops:
        resolved = [
            n if n is not None else me.polygons[me.loops[i].face_index].normal
            for i, n in enumerate(loop_normals)
        ]
        me.normals_split_custom_set(resolved)
        if mark_sharp:
            thresh_rad = math.radians(sharp_angle_deg)
            edge_loop_normals = {}
            for poly in me.polygons:
                for li in poly.loop_indices:
                    loop = me.loops[li]
                    edge_loop_normals.setdefault(loop.edge_index, []).append((loop.vertex_index, resolved[li]))
            sharp_flags = [False] * len(me.edges)
            for eidx, items in edge_loop_normals.items():
                by_vert = {}
                for vidx, nvec in items:
                    by_vert.setdefault(vidx, []).append(nvec)
                for nlist in by_vert.values():
                    if len(nlist) >= 2 and nlist[0].angle(nlist[1]) > thresh_rad:
                        sharp_flags[eidx] = True
                        break
            me.edges.foreach_set("use_edge_sharp", sharp_flags)

    me.update()
    return me


class IMPORT_OT_beamng_collada(bpy.types.Operator, ImportHelper):
    bl_idname = "import_scene.beamng_collada"
    bl_label = "Import BeamNG Collada (.dae)"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".dae"
    filter_glob: StringProperty(default="*.dae", options={"HIDDEN"})

    group_collections: BoolProperty(
        name="Auto-Group Parts into Collections",
        description="Sort imported vehicle parts into Collections (Body, Glass, Wheels, Interior)",
        default=True,
    )
    import_materials: BoolProperty(
        name="Auto-Load BeamNG PBR Materials",
        description="Read *.materials.json (local + BeamNG Preferences folder) and connect PBR & Emissive textures",
        default=True,
    )
    flip_normal_green: BoolProperty(
        name="Flip Normal Green Channel (DirectX -> OpenGL)",
        description="Invert the Green channel of normal maps so BeamNG/DirectX normals shade properly in Blender",
        default=True,
    )
    mark_sharp_from_normals: BoolProperty(
        name="Mark Sharp from Normals",
        description="Apply custom split normals from the .dae and mark edges sharp where normals split",
        default=True,
    )
    sharp_threshold: FloatProperty(
        name="Sharp Threshold (deg)",
        description="Minimum normal split angle in degrees to flag an edge as Sharp",
        default=1.0,
        min=0.01,
        max=180.0,
    )
    global_scale: FloatProperty(
        name="Scale",
        default=1.0,
        min=0.0001,
        max=1000.0,
    )

    def execute(self, context):
        filepath = self.filepath
        folder = os.path.dirname(filepath)
        base_title = os.path.splitext(os.path.basename(filepath))[0]

        tree = ET.parse(filepath)
        root = tree.getroot()

        up_axis = "Z_UP"
        asset_el = _find_child(root, "asset")
        if asset_el is not None:
            up_el = _find_child(asset_el, "up_axis")
            if up_el is not None and up_el.text:
                up_axis = up_el.text.strip()

        axis_fix = Matrix.Identity(4)
        if up_axis == "Y_UP":
            axis_fix = Matrix.Rotation(math.radians(90.0), 4, "X")
        if self.global_scale != 1.0:
            axis_fix = Matrix.Scale(self.global_scale, 4) @ axis_fix

        prefs = _get_prefs(context)
        extra_dirs = [prefs.beamng_content_dir, prefs.beamng_common_dir] if prefs else []
        cache_dir = os.path.join(bpy.app.tempdir, "beamng_collada_tex_cache")
        image_cache = {}

        mat_defs, search_dirs, zip_index = ({}, [], {})
        if self.import_materials:
            mat_defs, search_dirs, zip_index = _scan_material_sources(folder, extra_dirs)

        geometries = _parse_dae_geometries(root)
        root_col = _get_or_create_collection(base_title, context.scene.collection)
        mesh_count = 0

        def walk_node(node_el, parent_mat):
            nonlocal mesh_count
            nname = node_el.attrib.get("name") or node_el.attrib.get("id") or "Node"
            local_mat = _node_matrix(node_el)
            world_mat = parent_mat @ local_mat
            inst_geos = _findall_children(node_el, "instance_geometry")

            if inst_geos:
                for ig in inst_geos:
                    gid = ig.attrib.get("url", "").lstrip("#")
                    if gid not in geometries:
                        continue
                    mat_binding = {}
                    for imat in _findall_descendants(ig, "instance_material"):
                        sym = imat.attrib.get("symbol", "")
                        tgt = imat.attrib.get("target", "").lstrip("#")
                        if sym:
                            mat_binding[sym] = tgt or sym
                    me = _build_blender_mesh_fast(
                        nname,
                        geometries[gid],
                        mat_binding,
                        mat_defs,
                        search_dirs,
                        zip_index,
                        cache_dir,
                        image_cache,
                        self.import_materials,
                        self.flip_normal_green,
                        self.mark_sharp_from_normals,
                        self.sharp_threshold,
                    )
                    obj = bpy.data.objects.new(nname, me)
                    obj.matrix_world = axis_fix @ world_mat
                    target_col = (
                        _get_or_create_collection(_categorize_part(nname), root_col)
                        if self.group_collections
                        else root_col
                    )
                    target_col.objects.link(obj)
                    mesh_count += 1
            else:
                obj = bpy.data.objects.new(nname, None)
                obj.empty_display_size = 0.2
                obj.matrix_world = axis_fix @ world_mat
                root_col.objects.link(obj)

            for child_node in _findall_children(node_el, "node"):
                walk_node(child_node, world_mat)

        lib_scenes = _find_child(root, "library_visual_scenes")
        if lib_scenes is not None:
            for vs in _findall_children(lib_scenes, "visual_scene"):
                for top_node in _findall_children(vs, "node"):
                    walk_node(top_node, Matrix.Identity(4))

        self.report({"INFO"}, f"Imported {mesh_count} meshes from {base_title}.dae into '{base_title}'")
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Fast Collada Exporter (Excludes BeamNG_Helpers)
# ---------------------------------------------------------------------------

def _is_helper_object(obj):
    if obj.get("beamng_helper") or obj.beamng_light.is_beamng_light:
        return True
    return any(col.name == HELPER_COL_NAME for col in obj.users_collection)


def _write_dae_file(context, filepath, use_selection=False, apply_modifiers=True, triangulate=True):
    raw_objs = (
        context.selected_objects
        if use_selection
        else [o for o in context.scene.objects if o.visible_get()]
    )
    objs = [o for o in raw_objs if o.type == "MESH" and not _is_helper_object(o)]
    if not objs:
        return []

    collada = ET.Element("COLLADA", xmlns=EXPORT_COLLADA_NS, version="1.4.1")
    asset = ET.SubElement(collada, "asset")
    ET.SubElement(asset, "up_axis").text = "Z_UP"

    lib_mats = ET.SubElement(collada, "library_materials")
    lib_effs = ET.SubElement(collada, "library_effects")
    lib_geos = ET.SubElement(collada, "library_geometries")
    lib_scenes = ET.SubElement(collada, "library_visual_scenes")
    vscene = ET.SubElement(lib_scenes, "visual_scene", id="Scene", name="Scene")

    exported_mats = set()
    depsgraph = context.evaluated_depsgraph_get()

    for obj in objs:
        eval_obj = obj.evaluated_get(depsgraph) if apply_modifiers else obj
        me = eval_obj.to_mesh()
        if me is None:
            continue

        if triangulate and any(len(p.vertices) > 3 for p in me.polygons):
            bm = bmesh.new()
            bm.from_mesh(me)
            bmesh.ops.triangulate(bm, faces=bm.faces[:])
            bm.to_mesh(me)
            bm.free()

        safe_id = "".join(c if c.isalnum() or c == "_" else "_" for c in obj.name)
        geo_id = f"{safe_id}-mesh"
        geo_el = ET.SubElement(lib_geos, "geometry", id=geo_id, name=obj.name)
        mesh_el = ET.SubElement(geo_el, "mesh")

        vcount = len(me.vertices)
        pos_flat = [0.0] * (vcount * 3)
        me.vertices.foreach_get("co", pos_flat)
        pos_src_id = f"{geo_id}-positions"
        pos_src = ET.SubElement(mesh_el, "source", id=pos_src_id)
        ET.SubElement(pos_src, "float_array", id=f"{pos_src_id}-array", count=str(len(pos_flat))).text = (
            " ".join(f"{x:.6f}" for x in pos_flat)
        )
        tc = ET.SubElement(pos_src, "technique_common")
        acc = ET.SubElement(tc, "accessor", source=f"#{pos_src_id}-array", count=str(vcount), stride="3")
        for param in ("X", "Y", "Z"):
            ET.SubElement(acc, "param", name=param, type="float")

        lcount = len(me.loops)
        uv_sets = []
        for uv_idx, uv_layer in enumerate(me.uv_layers):
            uv_flat = [0.0] * (lcount * 2)
            uv_layer.data.foreach_get("uv", uv_flat)
            uv_src_id = f"{geo_id}-uv{uv_idx}"
            uv_src = ET.SubElement(mesh_el, "source", id=uv_src_id)
            ET.SubElement(uv_src, "float_array", id=f"{uv_src_id}-array", count=str(len(uv_flat))).text = (
                " ".join(f"{x:.6f}" for x in uv_flat)
            )
            utc = ET.SubElement(uv_src, "technique_common")
            uacc = ET.SubElement(utc, "accessor", source=f"#{uv_src_id}-array", count=str(lcount), stride="2")
            ET.SubElement(uacc, "param", name="S", type="float")
            ET.SubElement(uacc, "param", name="T", type="float")
            uv_sets.append((uv_idx, uv_src_id))

        norm_flat = [0.0] * (lcount * 3)
        me.loops.foreach_get("normal", norm_flat)
        norm_src_id = f"{geo_id}-normals"
        norm_src = ET.SubElement(mesh_el, "source", id=norm_src_id)
        ET.SubElement(norm_src, "float_array", id=f"{norm_src_id}-array", count=str(len(norm_flat))).text = (
            " ".join(f"{x:.6f}" for x in norm_flat)
        )
        ntc = ET.SubElement(norm_src, "technique_common")
        nacc = ET.SubElement(ntc, "accessor", source=f"#{norm_src_id}-array", count=str(lcount), stride="3")
        for param in ("X", "Y", "Z"):
            ET.SubElement(nacc, "param", name=param, type="float")

        verts_id = f"{geo_id}-vertices"
        verts_el = ET.SubElement(mesh_el, "vertices", id=verts_id)
        ET.SubElement(verts_el, "input", semantic="POSITION", source=f"#{pos_src_id}")

        slot_names = [m.name if m else "DefaultMaterial" for m in me.materials] or ["DefaultMaterial"]
        for mname in slot_names:
            if mname not in exported_mats:
                exported_mats.add(mname)
                eff_id = f"{mname}-effect"
                ET.SubElement(lib_mats, "material", id=mname, name=mname).append(
                    ET.Element("instance_effect", url=f"#{eff_id}")
                )
                eff = ET.SubElement(lib_effs, "effect", id=eff_id)
                prof = ET.SubElement(eff, "profile_COMMON")
                tech = ET.SubElement(prof, "technique", sid="common")
                ET.SubElement(tech, "phong")

        polys_by_slot = {i: [] for i in range(len(slot_names))}
        for poly in me.polygons:
            s = poly.material_index if poly.material_index < len(slot_names) else 0
            polys_by_slot[s].append(poly)

        for slot_idx, mname in enumerate(slot_names):
            plist = polys_by_slot[slot_idx]
            if not plist:
                continue
            tri_el = ET.SubElement(mesh_el, "triangles", material=mname, count=str(len(plist)))
            ET.SubElement(tri_el, "input", semantic="VERTEX", source=f"#{verts_id}", offset="0")
            ET.SubElement(tri_el, "input", semantic="NORMAL", source=f"#{norm_src_id}", offset="1")
            for uv_idx, uv_src_id in uv_sets:
                ET.SubElement(tri_el, "input", semantic="TEXCOORD", source=f"#{uv_src_id}", offset="2", set=str(uv_idx))
            p_indices = []
            for poly in plist:
                for li in poly.loop_indices:
                    v_idx = me.loops[li].vertex_index
                    if uv_sets:
                        p_indices.extend((v_idx, li, li))
                    else:
                        p_indices.extend((v_idx, li))
            ET.SubElement(tri_el, "p").text = " ".join(str(x) for x in p_indices)

        node_el = ET.SubElement(vscene, "node", id=safe_id, name=obj.name, type="NODE")
        mw = obj.matrix_world
        mat_vals = [mw[r][c] for r in range(4) for c in range(4)]
        ET.SubElement(node_el, "matrix", sid="transform").text = " ".join(f"{x:.6f}" for x in mat_vals)
        inst_geo = ET.SubElement(node_el, "instance_geometry", url=f"#{geo_id}", name=obj.name)
        bind_mat = ET.SubElement(inst_geo, "bind_material")
        tech_common = ET.SubElement(bind_mat, "technique_common")
        for mname in slot_names:
            ET.SubElement(tech_common, "instance_material", symbol=mname, target=f"#{mname}")

        eval_obj.to_mesh_clear()

    scene_el = ET.SubElement(collada, "scene")
    ET.SubElement(scene_el, "instance_visual_scene", url="#Scene")
    ET.indent(collada, space="  ")
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    ET.ElementTree(collada).write(filepath, encoding="utf-8", xml_declaration=True)
    return objs


class EXPORT_OT_beamng_collada(bpy.types.Operator, ExportHelper):
    bl_idname = "export_scene.beamng_collada"
    bl_label = "Export BeamNG Collada (.dae)"
    bl_options = {"REGISTER"}

    filename_ext = ".dae"
    filter_glob: StringProperty(default="*.dae", options={"HIDDEN"})

    use_selection: BoolProperty(
        name="Selection Only",
        description="Export selected objects only",
        default=False,
    )
    apply_modifiers: BoolProperty(
        name="Apply Modifiers",
        description="Apply mesh modifiers on export",
        default=True,
    )
    triangulate: BoolProperty(
        name="Triangulate Faces",
        description="Triangulate polygons for BeamNG compatibility",
        default=True,
    )

    def execute(self, context):
        objs = _write_dae_file(
            context,
            self.filepath,
            use_selection=self.use_selection,
            apply_modifiers=self.apply_modifiers,
            triangulate=self.triangulate,
        )
        if not objs:
            self.report({"ERROR"}, "No exportable vehicle mesh objects found")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Exported {len(objs)} meshes to {self.filepath}")
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Phase 2: main.materials.json (v1.5 PBR) & Starter .jbeam Generators
# ---------------------------------------------------------------------------

def _find_bsdf_tex_image(bsdf, input_name):
    inp = bsdf.inputs.get(input_name)
    if not inp or not inp.is_linked:
        return None
    node = inp.links[0].from_node
    visited = set()
    while node and node not in visited:
        visited.add(node)
        if node.type == "TEX_IMAGE" and node.image:
            return node.image
        if node.inputs:
            linked_in = next((i for i in node.inputs if i.is_linked), None)
            node = linked_in.links[0].from_node if linked_in else None
        else:
            break
    return None


def _bundle_image_to_project(img, out_dir, prefix, copy_textures):
    if not img:
        return None
    src_path = bpy.path.abspath(img.filepath) if img.filepath else ""
    base_name = os.path.basename(src_path) if src_path else f"{img.name}.png"
    if not os.path.splitext(base_name)[1]:
        base_name += ".png"
    if copy_textures and out_dir:
        os.makedirs(out_dir, exist_ok=True)
        dst_path = os.path.join(out_dir, base_name)
        if src_path and os.path.isfile(src_path):
            if os.path.normpath(src_path) != os.path.normpath(dst_path):
                shutil.copy2(src_path, dst_path)
        elif img.has_data:
            img.filepath_raw = dst_path
            img.file_format = "PNG"
            img.save()
    return f"/vehicles/{prefix}/{base_name}"


def _is_light_material_name(mat_name):
    low = mat_name.lower()
    return any(
        k in low
        for k in ("light", "signal", "brake", "reverse", "lowhigh", "drl", "lamp", "emissive", "screen", "gauge")
    )


def _export_materials_json(objs, out_dir, prefix, copy_textures):
    used_mats = []
    seen = set()
    for obj in objs:
        if obj.type != "MESH" or not obj.data:
            continue
        for mat in obj.data.materials:
            if mat and mat.name not in seen:
                seen.add(mat.name)
                used_mats.append(mat)

    mat_json = {}
    light_mat_names = []
    for mat in used_mats:
        mname = mat.name
        stage0 = {}
        stage1 = None
        if mat.use_nodes and mat.node_tree:
            bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if bsdf:
                base_img = _find_bsdf_tex_image(bsdf, "Base Color")
                norm_img = _find_bsdf_tex_image(bsdf, "Normal")
                rough_img = _find_bsdf_tex_image(bsdf, "Roughness")
                metal_img = _find_bsdf_tex_image(bsdf, "Metallic")
                alpha_img = _find_bsdf_tex_image(bsdf, "Alpha")
                emis_img = _find_bsdf_tex_image(bsdf, "Emission Color")

                bcol = list(bsdf.inputs["Base Color"].default_value)
                stage0["baseColorFactor"] = [round(bcol[0], 4), round(bcol[1], 4), round(bcol[2], 4), round(bcol[3], 4)]
                stage0["roughnessFactor"] = round(float(bsdf.inputs["Roughness"].default_value), 4)
                stage0["metallicFactor"] = round(float(bsdf.inputs["Metallic"].default_value), 4)
                if "Coat Weight" in bsdf.inputs:
                    coat = float(bsdf.inputs["Coat Weight"].default_value)
                    if coat > 0.01:
                        stage0["clearCoatFactor"] = round(coat, 4)
                        stage0["clearCoatRoughnessFactor"] = round(float(bsdf.inputs["Coat Roughness"].default_value), 4)

                if base_img:
                    rel = _bundle_image_to_project(base_img, out_dir, prefix, copy_textures)
                    if rel:
                        stage0["baseColorMap"] = rel
                if norm_img:
                    rel = _bundle_image_to_project(norm_img, out_dir, prefix, copy_textures)
                    if rel:
                        stage0["normalMap"] = rel
                if rough_img:
                    rel = _bundle_image_to_project(rough_img, out_dir, prefix, copy_textures)
                    if rel:
                        stage0["roughnessMap"] = rel
                if metal_img:
                    rel = _bundle_image_to_project(metal_img, out_dir, prefix, copy_textures)
                    if rel:
                        stage0["metallicMap"] = rel
                if alpha_img:
                    rel = _bundle_image_to_project(alpha_img, out_dir, prefix, copy_textures)
                    if rel:
                        stage0["opacityMap"] = rel

                ecol = list(bsdf.inputs["Emission Color"].default_value) if "Emission Color" in bsdf.inputs else [0, 0, 0, 1]
                estr = float(bsdf.inputs["Emission Strength"].default_value) if "Emission Strength" in bsdf.inputs else 0.0
                has_emission = emis_img is not None or (estr > 0.05 and any(c > 0.01 for c in ecol[:3]))
                if _is_light_material_name(mname) or has_emission:
                    light_mat_names.append(mname)
                    stage1 = dict(stage0)
                    glow_rgb = [round(max(ecol[0], 0.8), 3), round(max(ecol[1], 0.8), 3), round(max(ecol[2], 0.8), 3)]
                    stage1["emissiveFactor"] = glow_rgb
                    if emis_img:
                        erel = _bundle_image_to_project(emis_img, out_dir, prefix, copy_textures)
                        if erel:
                            stage1["emissiveMap"] = erel
                    elif "baseColorMap" in stage0:
                        stage1["emissiveMap"] = stage0["baseColorMap"]

        stages = [stage0, stage1] if stage1 is not None else [stage0]
        entry = {
            "name": mname,
            "mapTo": mname,
            "class": "Material",
            "version": 1.5,
            "Stages": stages,
        }
        if "glass" in mname.lower() or "opacityMap" in stage0:
            entry["translucent"] = True
            entry["translucentBlendOp"] = "PreMulAlpha"
        mat_json[mname] = entry

    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "main.materials.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(mat_json, f, indent=2)
    return out_path, len(mat_json), light_mat_names


def _guess_jbeam_node_group(mesh_name, prefix):
    low = mesh_name.lower()
    if "door_l" in low:
        return f"{prefix}_door_L"
    if "door_r" in low:
        return f"{prefix}_door_R"
    if "hood" in low or "bonnet" in low:
        return f"{prefix}_hood"
    if "trunk" in low or "tailgate" in low:
        return f"{prefix}_trunk"
    if "bumper_f" in low:
        return f"{prefix}_bumper_F"
    if "bumper_r" in low:
        return f"{prefix}_bumper_R"
    if "fender_l" in low:
        return f"{prefix}_fender_L"
    if "fender_r" in low:
        return f"{prefix}_fender_R"
    if "headlight_l" in low:
        return f"{prefix}_headlight_L"
    if "headlight_r" in low:
        return f"{prefix}_headlight_R"
    if "taillight_l" in low:
        return f"{prefix}_taillight_L"
    if "taillight_r" in low:
        return f"{prefix}_taillight_R"
    if "windshield" in low:
        return f"{prefix}_windshield"
    return f"{prefix}_body"


def _guess_electrics_from_mat(mat_name):
    low = mat_name.lower()
    if "brake" in low and "signal_l" in low:
        return "brake_signal_L"
    if "brake" in low and "signal_r" in low:
        return "brake_signal_R"
    if ("running" in low or "drl" in low) and "signal_l" in low:
        return "running_signal_L"
    if ("running" in low or "drl" in low) and "signal_r" in low:
        return "running_signal_R"
    if "signal_l" in low:
        return "signal_L"
    if "signal_r" in low:
        return "signal_R"
    if "brake" in low:
        return "brake"
    if "reverse" in low:
        return "reverse"
    if "high" in low:
        return "highbeam"
    if "low" in low or "headlight" in low:
        return "lowhighbeam"
    if "drl" in low or "running" in low:
        return "running"
    return "lowhighbeam"


def _export_starter_jbeam(context, exported_meshes, light_mat_names, out_dir, prefix):
    lines = [
        "{",
        f'"{prefix}_generated": {{',
        '    "information":{',
        '        "authors":"BeamNG Collada + PBR Toolkit",',
        f'        "name":"{prefix} Generated Flexbodies, Props & Lights",',
        "    },",
        f'    "slotType" : "{prefix}_body",',
        "",
        "    // ==========================================================================",
        "    // FLEXBODIES (Deformable meshes anchored at 0,0,0)",
        "    // ==========================================================================",
        '    "flexbodies": [',
        '         ["mesh", "[group]:", "nonFlexMaterials"],',
    ]
    prop_objs = []
    for obj in exported_meshes:
        low = obj.name.lower()
        if any(k in low for k in ("_steer", "pedal", "needle", "shifter")):
            prop_objs.append(obj)
            continue
        if any(k in low for k in ("colmesh", "bounds")):
            continue
        ngroup = _guess_jbeam_node_group(obj.name, prefix)
        lines.append(f'         ["{obj.name}", ["{ngroup}"]],')

    lines.extend([
        "    ],",
        "",
        "    // ==========================================================================",
        "    // PROPS (Rotating steering wheel, pedals, gauges)",
        "    // ==========================================================================",
        '    "props": [',
        '        ["func", "mesh", "idRef:", "idX:", "idY:", "baseRotation", "rotation", "translation", "min", "max", "offset", "multiplier"],',
    ])
    for pobj in prop_objs:
        loc = pobj.matrix_world.translation
        func = "steering" if "steer" in pobj.name.lower() else "throttle"
        min_v, max_v, mult = (-450, 450, 1) if func == "steering" else (0, 1, 1)
        lines.append(
            f'        ["{func}", "{pobj.name}", "f1l","f1r","f6l", {{"x":20, "y":0, "z":0}}, {{"x":0, "y":0, "z":1}}, {{"x":0, "y":0, "z":0}}, {min_v}, {max_v}, 0, {mult}], // Pivot at ({loc.x:.3f}, {loc.y:.3f}, {loc.z:.3f})'
        )

    lines.extend([
        "    ],",
        "",
        "    // ==========================================================================",
        "    // GLOWMAP (Emissive material switching for lights & screens)",
        "    // ==========================================================================",
        '    "glowMap":{',
    ])
    for mname in light_mat_names:
        elec = _guess_electrics_from_mat(mname)
        lines.append(
            f'        "{mname}":{{"simpleFunction":{{"{elec}":1.0}}, "off":"{mname}", "on":"{mname}", "on_intense":"{mname}"}},'
        )

    lines.extend([
        "    },",
        "",
        "    // ==========================================================================",
        "    // SPOTLIGHTS & GROUND GLOW (Uncomment '//' lines to enable ground projection)",
        "    // ==========================================================================",
        '    "props_lights_reference": [',
        '        ["func", "mesh", "idRef:", "idX:", "idY:", "baseRotation", "rotation", "translation", "min", "max", "offset", "multiplier"],',
    ])
    light_helpers = [o for o in context.scene.objects if o.beamng_light.is_beamng_light]
    for lh in light_helpers:
        lp = lh.beamng_light
        pos = lh.matrix_world.translation
        # Local -Y is forward in Blender vehicle space
        fwd = (lh.matrix_world.to_3x3() @ Vector((0.0, -1.0, 0.0))).normalized()
        comment_prefix = "        " if lp.emit_spotlight else "        // "
        status_note = "ACTIVE" if lp.emit_spotlight else "DISABLED IN BLENDER - uncomment to enable ground glow"
    
        if lp.light_function in ("running_signal_L", "running_signal_R", "brake_signal_L", "brake_signal_R"):
            steady_func = "running" if lp.light_function.startswith("running") else "brake"
            sig_func = "signal_L" if lp.light_function.endswith("_L") else "signal_R"
            entries = [
                (steady_func, lp.light_color, f"{lh.name} (Steady {steady_func})"),
                (sig_func, lp.signal_color, f"{lh.name} (Signal Override {sig_func})"),
            ]
        else:
            func_name = "lowhighbeam" if lp.light_function in ("lowbeam", "highbeam") else lp.light_function
            entries = [(func_name, lp.light_color, lh.name)]
    
        for fn_name, col_vec, label in entries:
            r = int(col_vec[0] * 255)
            g = int(col_vec[1] * 255)
            b = int(col_vec[2] * 255)
            lines.append(
                f'{comment_prefix}["{fn_name}", "{lp.light_type}", "f1l","f1r","f6l", '
                f'{{"x":0, "y":0, "z":0}}, {{"x":0, "y":0, "z":0}}, {{"x":0, "y":0, "z":0}}, 0, 0, 0, 1, '
                f'{{"baseTranslation":{{"x":{pos.x:.4f}, "y":{pos.y:.4f}, "z":{pos.z:.4f}}}, '
                f'"lightRange":{lp.light_range:.1f}, "lightBrightness":{lp.intensity:.2f}, '
                f'"lightOuterAngle":{lp.outer_angle:.1f}, "lightInnerAngle":{lp.inner_angle:.1f}, '
                f'"lightColor":{{"r":{r}, "g":{g}, "b":{b}, "a":255}}, '
                f'"flareScale":0.05}}], // {label} dir=({fwd.x:.2f},{fwd.y:.2f},{fwd.z:.2f}) [{status_note}]'
            )

    lines.extend([
        "    ],",
        "},",
        "}",
    ])
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{prefix}_generated.jbeam")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return out_path, len(light_helpers)


# ---------------------------------------------------------------------------
# Sidebar Toolkit Operators (Ground Snap, Lighting, Part Prep, Light Helpers, Mod Export)
# ---------------------------------------------------------------------------

class BEAMNG_OT_toggle_ground_plane(bpy.types.Operator):
    bl_idname = "beamng.toggle_ground_plane"
    bl_label = "Toggle Reference Floor (Z = 0)"
    bl_description = "Create or toggle a non-exported Z=0 ground plane for tire height and light checks"

    def execute(self, context):
        plane = bpy.data.objects.get("BeamNG_Ground_Plane")
        if plane is not None:
            plane.hide_set(not plane.hide_get())
            return {"FINISHED"}

        helper_col = _get_or_create_collection(HELPER_COL_NAME, context.scene.collection)
        mesh = bpy.data.meshes.new("BeamNG_Ground_Plane_Mesh")
        mesh.from_pydata([(-8, -8, 0), (8, -8, 0), (8, 8, 0), (-8, 8, 0)], [], [[0, 1, 2, 3]])
        mesh.update()

        mat = bpy.data.materials.get("BeamNG_Floor_Mat") or bpy.data.materials.new("BeamNG_Floor_Mat")
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = (0.08, 0.08, 0.09, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.85
        mesh.materials.append(mat)

        plane = bpy.data.objects.new("BeamNG_Ground_Plane", mesh)
        plane["beamng_helper"] = True
        helper_col.objects.link(plane)
        self.report({"INFO"}, "Created non-exported reference ground plane at Z = 0")
        return {"FINISHED"}


class BEAMNG_OT_snap_to_ground(bpy.types.Operator):
    bl_idname = "beamng.snap_to_ground"
    bl_label = "Snap Vehicle to Ground (Z = 0)"
    bl_description = "Shift visible vehicle meshes vertically so the lowest tire contact point rests at Z = 0.0m"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        veh_objs = [
            o
            for o in context.scene.objects
            if o.type == "MESH"
            and o.visible_get()
            and not _is_helper_object(o)
            and "colmesh" not in o.name.lower()
            and "bounds" not in o.name.lower()
        ]
        if not veh_objs:
            self.report({"ERROR"}, "No visible vehicle meshes found")
            return {"CANCELLED"}

        min_z = float("inf")
        for o in veh_objs:
            for corner in o.bound_box:
                wz = (o.matrix_world @ Vector(corner)).z
                if wz < min_z:
                    min_z = wz

        if not math.isfinite(min_z) or abs(min_z) < 1e-5:
            self.report({"INFO"}, "Vehicle already rests at Z = 0.000m")
            return {"FINISHED"}

        top_roots = [o for o in veh_objs if o.parent is None or o.parent not in veh_objs]
        for o in top_roots:
            o.location.z -= min_z
        self.report({"INFO"}, f"Shifted vehicle by {-min_z:.4f}m so tires rest at Z = 0.000m")
        return {"FINISHED"}


class BEAMNG_OT_setup_lighting(bpy.types.Operator):
    bl_idname = "beamng.setup_lighting"
    bl_label = "Apply BeamNG Lighting & Tone Map"
    bl_description = "Configure GT7/AgX tone mapping, HDRI world shader, and BeamNG directional sun rig"

    def execute(self, context):
        scene = context.scene
        view_settings = scene.view_settings
        available_transforms = [item.identifier for item in view_settings.bl_rna.properties["view_transform"].enum_items]
        if "GT7" in available_transforms:
            view_settings.view_transform = "GT7"
        elif "AgX" in available_transforms:
            view_settings.view_transform = "AgX"
        view_settings.exposure = 0.0

        prefs = _get_prefs(context)
        hdri_path = bpy.path.abspath(prefs.beamng_hdri_path) if (prefs and prefs.beamng_hdri_path) else ""

        world = scene.world
        if world is None:
            world = bpy.data.worlds.new("BeamNG_World")
            scene.world = world
        world.use_nodes = True
        nt = world.node_tree
        nt.nodes.clear()

        w_out = nt.nodes.new("ShaderNodeOutputWorld")
        w_out.location = (300, 0)
        bg = nt.nodes.new("ShaderNodeBackground")
        bg.location = (60, 0)
        bg.inputs["Strength"].default_value = 1.0
        nt.links.new(bg.outputs["Background"], w_out.inputs["Surface"])

        if hdri_path and os.path.isfile(hdri_path):
            env = nt.nodes.new("ShaderNodeTexEnvironment")
            env.location = (-260, 0)
            env.image = bpy.data.images.load(hdri_path, check_existing=True)
            nt.links.new(env.outputs["Color"], bg.inputs["Color"])
        else:
            sky = nt.nodes.new("ShaderNodeTexSky")
            sky.location = (-260, 0)
            if hasattr(sky, "sky_type"):
                sky.sky_type = "NISHITA"
            if hasattr(sky, "sun_elevation"):
                sky.sun_elevation = math.radians(42.0)
            nt.links.new(sky.outputs["Color"], bg.inputs["Color"])

        helper_col = _get_or_create_collection(HELPER_COL_NAME, scene.collection)
        sun_obj = bpy.data.objects.get("BeamNG_Sun_Preview")
        if sun_obj is None:
            sun_data = bpy.data.lights.new("BeamNG_Sun_Preview", type="SUN")
            sun_data.energy = 3.0
            sun_data.color = (1.0, 0.97, 0.92)
            sun_obj = bpy.data.objects.new("BeamNG_Sun_Preview", sun_data)
            sun_obj.rotation_euler = (math.radians(48.0), math.radians(15.0), math.radians(135.0))
            sun_obj["beamng_helper"] = True
            helper_col.objects.link(sun_obj)

        self.report({"INFO"}, f"Applied BeamNG lighting ({view_settings.view_transform} tone mapping)")
        return {"FINISHED"}


class BEAMNG_OT_add_light_helper(bpy.types.Operator):
    bl_idname = "beamng.add_light_helper"
    bl_label = "Add Light Helper at 3D Cursor"
    bl_description = "Spawn a non-exported BeamNG Light Helper at the 3D Cursor for headlight/signal/interior placement"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = context.scene.beamng_settings
        prefix = settings.vehicle_prefix.strip() or "vehicle"
        helper_col = _get_or_create_collection(HELPER_COL_NAME, context.scene.collection)
        idx = 1
        while f"{prefix}_light_helper_{idx:02d}" in bpy.data.objects:
            idx += 1
        hname = f"{prefix}_light_helper_{idx:02d}"
        ldata = bpy.data.lights.new(hname + "_Data", type="SPOT")
        ldata.energy = 150.0
        ldata.color = (1.0, 0.96, 0.90)
        ldata.spot_size = math.radians(75.0)
        ldata.spot_blend = 0.45
        ldata.shadow_soft_size = 0.08
        lobj = bpy.data.objects.new(hname, ldata)
        lobj.location = context.scene.cursor.location.copy()
        # Point -Y forward in Blender vehicle coordinates (+90 deg around X points Spot -Z to -Y)
        lobj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
        lobj["beamng_helper"] = True
        lobj.beamng_light.is_beamng_light = True
        helper_col.objects.link(lobj)
        bpy.ops.object.select_all(action="DESELECT")
        lobj.select_set(True)
        context.view_layer.objects.active = lobj
        self.report({"INFO"}, f"Spawned '{hname}' at 3D Cursor (excluded from .dae export)")
        return {"FINISHED"}


class BEAMNG_OT_sync_light_preview(bpy.types.Operator):
    bl_idname = "beamng.sync_light_preview"
    bl_label = "Sync Viewport Light Preview"
    bl_description = "Update the active Light Helper's viewport Spot/Point preview from its BeamNG properties"

    def execute(self, context):
        obj = context.active_object
        if obj is None or not obj.beamng_light.is_beamng_light or obj.type != "LIGHT":
            self.report({"ERROR"}, "Select a BeamNG Light Helper first")
            return {"CANCELLED"}
        lp = obj.beamng_light
        obj.data.type = "SPOT" if lp.light_type == "SPOTLIGHT" else "POINT"
        obj.data.color = lp.light_color
        obj.data.energy = (lp.intensity * 40.0) if lp.emit_spotlight else 0.0
        if obj.data.type == "SPOT":
            obj.data.spot_size = math.radians(lp.outer_angle)
            obj.data.spot_blend = max(0.05, min(1.0, 1.0 - (lp.inner_angle / max(lp.outer_angle, 1.0))))
        self.report({"INFO"}, f"Updated viewport preview for '{obj.name}'")
        return {"FINISHED"}


class BEAMNG_OT_rename_part(bpy.types.Operator):
    bl_idname = "beamng.rename_part"
    bl_label = "Rename Selected Part"
    bl_description = "Rename active mesh using the Vehicle Prefix and sort it into its BeamNG Collection"
    bl_options = {"REGISTER", "UNDO"}

    suffix: StringProperty(default="_body")

    def execute(self, context):
        obj = context.active_object
        if obj is None or obj.type != "MESH":
            self.report({"ERROR"}, "Select a mesh object first")
            return {"CANCELLED"}
        settings = context.scene.beamng_settings
        prefix = settings.vehicle_prefix.strip() or "vehicle"
        new_name = f"{prefix}{self.suffix}"
        obj.name = new_name
        if obj.data:
            obj.data.name = new_name
        root_col = _get_or_create_collection(prefix, context.scene.collection)
        cat_col = _get_or_create_collection(_categorize_part(new_name), root_col)
        _move_obj_to_collection(obj, cat_col)
        self.report({"INFO"}, f"Renamed to '{new_name}' -> {cat_col.name}")
        return {"FINISHED"}


def _make_single_user_meshes(objs):
    for o in objs:
        if o.type == "MESH" and o.data and o.data.users > 1:
            o.data = o.data.copy()


class BEAMNG_OT_prep_flexbody(bpy.types.Operator):
    bl_idname = "beamng.prep_flexbody"
    bl_label = "Prep Flexbody (Origin 0,0,0)"
    bl_description = "Apply Location, Rotation, and Scale so deformable BeamNG parts sit at (0,0,0)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        meshes = [o for o in context.selected_objects if o.type == "MESH"]
        if not meshes:
            self.report({"ERROR"}, "Select one or more mesh objects")
            return {"CANCELLED"}
        _make_single_user_meshes(meshes)
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        self.report({"INFO"}, f"Applied All Transforms (0,0,0 origin) on {len(meshes)} flexbody object(s)")
        return {"FINISHED"}


class BEAMNG_OT_prep_prop_pivot(bpy.types.Operator):
    bl_idname = "beamng.prep_prop_pivot"
    bl_label = "Set Prop Pivot to Geometry"
    bl_description = "Center object origin to mesh bounds and apply scale for rotating props (steering wheel/pedals)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        meshes = [o for o in context.selected_objects if o.type == "MESH"]
        if not meshes:
            self.report({"ERROR"}, "Select a rotating prop mesh first")
            return {"CANCELLED"}
        _make_single_user_meshes(meshes)
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
        bpy.ops.object.origin_set(type="ORIGIN_GEOMETRY", center="BOUNDS")
        self.report({"INFO"}, f"Centered pivot origin on {len(meshes)} prop object(s)")
        return {"FINISHED"}


class BEAMNG_OT_generate_colmesh(bpy.types.Operator):
    bl_idname = "beamng.generate_colmesh"
    bl_label = "Generate Collision Hull (colmesh)"
    bl_description = "Create a simplified convex collision mesh (colmesh_1) from selected body meshes"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        meshes = [o for o in context.selected_objects if o.type == "MESH" and not _is_helper_object(o)]
        if not meshes:
            self.report({"ERROR"}, "Select one or more body meshes first")
            return {"CANCELLED"}

        settings = context.scene.beamng_settings
        prefix = settings.vehicle_prefix.strip() or "vehicle"
        bm = bmesh.new()
        depsgraph = context.evaluated_depsgraph_get()

        for obj in meshes:
            eval_obj = obj.evaluated_get(depsgraph)
            temp_me = eval_obj.to_mesh()
            if temp_me is None:
                continue
            temp_me.transform(obj.matrix_world)
            bm.from_mesh(temp_me)
            eval_obj.to_mesh_clear()

        if not bm.verts:
            bm.free()
            self.report({"ERROR"}, "Selected meshes contain no vertices")
            return {"CANCELLED"}

        bmesh.ops.convex_hull(bm, input=bm.verts[:])
        bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(8.0), verts=bm.verts[:], edges=bm.edges[:])

        col_me = bpy.data.meshes.new("colmesh_1")
        bm.to_mesh(col_me)
        bm.free()
        col_me.update()

        col_obj = bpy.data.objects.get("colmesh_1")
        if col_obj is not None:
            col_obj.data = col_me
        else:
            col_obj = bpy.data.objects.new("colmesh_1", col_me)

        col_obj.display_type = "WIRE"
        root_col = _get_or_create_collection(prefix, context.scene.collection)
        cat_col = _get_or_create_collection("Collisions", root_col)
        _move_obj_to_collection(col_obj, cat_col)
        self.report({"INFO"}, f"Generated simplified convex 'colmesh_1' ({len(col_me.polygons)} faces) in Collisions")
        return {"FINISHED"}


class BEAMNG_OT_validate_vehicle(bpy.types.Operator):
    bl_idname = "beamng.validate_vehicle"
    bl_label = "Validate Vehicle for BeamNG"
    bl_description = "Check visible vehicle meshes for unapplied transforms, non-(0,0,0) flexbody origins, and missing UVs"

    def execute(self, context):
        objs = [o for o in context.scene.objects if o.type == "MESH" and o.visible_get() and not _is_helper_object(o)]
        if not objs:
            self.report({"ERROR"}, "No visible vehicle meshes found")
            return {"CANCELLED"}

        issues = []
        for o in objs:
            low = o.name.lower()
            if any(k in low for k in ("colmesh", "bounds")):
                continue
            is_prop = any(k in low for k in ("_steer", "pedal", "needle", "shifter", "wheel"))
            if (o.scale - Vector((1.0, 1.0, 1.0))).length > 1e-4:
                issues.append(f"{o.name}: unapplied scale")
            if not is_prop and o.location.length > 1e-4:
                issues.append(f"{o.name}: flexbody origin not at (0,0,0)")
            if o.data and len(o.data.uv_layers) == 0:
                issues.append(f"{o.name}: missing UVMap")

        if issues:
            preview = "; ".join(issues[:4])
            extra = f" (+{len(issues) - 4} more)" if len(issues) > 4 else ""
            self.report({"WARNING"}, f"{len(issues)} issue(s) found: {preview}{extra}")
        else:
            self.report({"INFO"}, f"All {len(objs)} visible vehicle meshes passed BeamNG checks!")
        return {"FINISHED"}


class BEAMNG_OT_export_full_mod(bpy.types.Operator):
    bl_idname = "beamng.export_full_mod"
    bl_label = "Export Full BeamNG Mod (.dae + JSON + .jbeam)"
    bl_description = "Export .dae, main.materials.json, _generated.jbeam, and textures into Project Base Folder"

    def execute(self, context):
        settings = context.scene.beamng_settings
        proj_dir = bpy.path.abspath(settings.project_dir).strip()
        prefix = settings.vehicle_prefix.strip() or "vehicle"
        if not proj_dir:
            self.report({"ERROR"}, "Set 'Project Base Folder' at the top of BeamNG Tools first")
            return {"CANCELLED"}
        dae_path = os.path.join(proj_dir, f"{prefix}.dae")
        exported_meshes = _write_dae_file(context, dae_path, use_selection=False, apply_modifiers=True, triangulate=True)
        if not exported_meshes:
            self.report({"ERROR"}, "No visible vehicle meshes to export")
            return {"CANCELLED"}
        _, mat_count, light_mats = _export_materials_json(
            exported_meshes, proj_dir, prefix, settings.copy_textures_on_export
        )
        _, light_count = _export_starter_jbeam(
            context, exported_meshes, light_mats, proj_dir, prefix
        )
        self.report(
            {"INFO"},
            f"Exported {len(exported_meshes)} meshes, {mat_count} materials, & {light_count} light helpers to {proj_dir}",
        )
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# N-Panel Sidebar UI (View3D -> Sidebar -> BeamNG Tools)
# ---------------------------------------------------------------------------

class BEAMNG_PT_sidebar_panel(bpy.types.Panel):
    bl_label = "BeamNG Tools"
    bl_idname = "BEAMNG_PT_sidebar_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "BeamNG Tools"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.beamng_settings

        box = layout.box()
        box.label(text="Project Setup", icon="FILE_FOLDER")
        box.prop(settings, "project_dir")
        box.prop(settings, "vehicle_prefix")
        box.prop(settings, "copy_textures_on_export")

        box = layout.box()
        box.label(text="Ground & Viewport Lighting", icon="LIGHT_SUN")
        box.operator("beamng.snap_to_ground", icon="TRIA_DOWN_BAR")
        box.operator("beamng.toggle_ground_plane", icon="MESH_PLANE")
        box.operator("beamng.setup_lighting", icon="WORLD")

        box = layout.box()
        box.label(text="Light & Ground Glow Helpers", icon="LIGHT_SPOT")
        box.operator("beamng.add_light_helper", icon="ADD")
        act = context.active_object
        if act is not None and act.beamng_light.is_beamng_light:
            lp = act.beamng_light
            sub = box.box()
            sub.label(text=f"Selected: {act.name}", icon="LIGHT")
            sub.prop(lp, "light_function")
            sub.prop(lp, "emit_spotlight")
            sub.prop(lp, "light_type")
            sub.prop(lp, "light_color")
            if lp.light_function in ("brake_signal_L", "brake_signal_R", "running_signal_L", "running_signal_R"):
                sub.prop(lp, "signal_color")
                sub.prop(lp, "preview_signal_state")
            row = sub.row(align=True)
            row.prop(lp, "intensity")
            row.prop(lp, "light_range")
            if lp.light_type == "SPOTLIGHT":
                row2 = sub.row(align=True)
                row2.prop(lp, "inner_angle")
                row2.prop(lp, "outer_angle")
            sub.operator("beamng.sync_light_preview", icon="FILE_REFRESH")

        box = layout.box()
        box.label(text="Quick Part Renamer", icon="OUTLINER_OB_MESH")
        grid = box.grid_flow(columns=2, align=True)
        for label, sfx in (
            ("Body", "_body"),
            ("Chassis", "_chassis"),
            ("Door L", "_door_L"),
            ("Door R", "_door_R"),
            ("Hood", "_hood"),
            ("Trunk", "_trunk"),
            ("Bumper F", "_bumper_F"),
            ("Bumper R", "_bumper_R"),
            ("Fender L", "_fender_L"),
            ("Fender R", "_fender_R"),
            ("Headlight L", "_headlight_L"),
            ("Headlight R", "_headlight_R"),
            ("Taillight L", "_taillight_L"),
            ("Taillight R", "_taillight_R"),
            ("Windshield", "_windshield"),
            ("Steer Wheel", "_steer"),
        ):
            op = grid.operator("beamng.rename_part", text=label)
            op.suffix = sfx

        box = layout.box()
        box.label(text="Transform & Export", icon="EXPORT")
        row = box.row(align=True)
        row.operator("beamng.prep_flexbody", icon="OBJECT_ORIGIN")
        row.operator("beamng.prep_prop_pivot", icon="EMPTY_AXIS")
        row2 = box.row(align=True)
        row2.operator("beamng.generate_colmesh", icon="MOD_SOLIDIFY")
        row2.operator("beamng.validate_vehicle", icon="CHECKMARK")
        box.operator("export_scene.beamng_collada", text="Export .dae Only", icon="EXPORT")
        box.operator("beamng.export_full_mod", text="Export Full BeamNG Mod", icon="PACKAGE")


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def menu_func_import(self, context):
    self.layout.operator(IMPORT_OT_beamng_collada.bl_idname, text="BeamNG Collada (.dae)")


def menu_func_export(self, context):
    self.layout.operator(EXPORT_OT_beamng_collada.bl_idname, text="BeamNG Collada (.dae)")


CLASSES = (
    BeamNGColladaPreferences,
    BeamNGSceneSettings,
    BeamNGLightHelperProps,
    IMPORT_OT_beamng_collada,
    EXPORT_OT_beamng_collada,
    BEAMNG_OT_toggle_ground_plane,
    BEAMNG_OT_snap_to_ground,
    BEAMNG_OT_setup_lighting,
    BEAMNG_OT_add_light_helper,
    BEAMNG_OT_sync_light_preview,
    BEAMNG_OT_rename_part,
    BEAMNG_OT_prep_flexbody,
    BEAMNG_OT_prep_prop_pivot,
    BEAMNG_OT_generate_colmesh,
    BEAMNG_OT_validate_vehicle,
    BEAMNG_OT_export_full_mod,
    BEAMNG_PT_sidebar_panel,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.beamng_settings = bpy.props.PointerProperty(type=BeamNGSceneSettings)
    bpy.types.Object.beamng_light = bpy.props.PointerProperty(type=BeamNGLightHelperProps)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)
    bpy.types.TOPBAR_MT_file_export.append(menu_func_export)


def unregister():
    bpy.types.TOPBAR_MT_file_export.remove(menu_func_export)
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    del bpy.types.Object.beamng_light
    del bpy.types.Scene.beamng_settings
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)