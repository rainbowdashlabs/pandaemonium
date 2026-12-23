"""
Builds the card feeder's printable parts in Blender from parameters, in millimetres.

Coordinates follow the scan sheet: x to the right, y downward on the sheet (Blender's Y is -y),
z up from the table. The deck's top surface carries the markers and colour patches of the app's
feeder template (read from sheet.json) at the height the cards lie, all to the right of the
shaft so the stack never hides them; `python -m cli feeder-sheet` in backend/src prints
sheet.json anew. Run it inside Blender (`blender -b -P build_feeder.py`, or exec through the MCP);
run as a script it also writes the printable files to print/.
"""

import json
import math
import struct
import zipfile
from collections.abc import Callable
from pathlib import Path

import bmesh
import bpy
import mathutils

HERE = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
SHEET = json.loads((HERE / "sheet.json").read_text())

DECK_TOP = 25.0
DECK_PLATE = 2.5
WALL = 2.4
INLAY_DEPTH = 0.6
CELL_OVERLAP = 0.02
QUIET_ZONE_CELLS = 3

BASE_X = (-2.0, 214.0)
BASE_Y = (36.0, 212.0)
OUTPUT_EDGE_X = 143.0
OUTPUT_Y = (74.0, 174.0)

WHEEL_DIAMETER = 24.0
WHEEL_RISE = 0.3
FEED_WHEEL_X = 62.0
FEED_WHEEL_Y = (100.0, 148.0)
FEED_WHEEL_WIDTH = 6.0
FIELD_WHEEL_X = 116.0
FIELD_WHEEL_Y = (82.0, 166.0)
FIELD_WHEEL_WIDTH = 3.5

TRACK_CENTRE_Y = 124.0
SLEEVED_LANE = 92.0
UNSLEEVED_LANE = 89.0
SHAFT_X = (-2.0, 73.0)
SHAFT_WALL = 4.0
SHAFT_HEIGHT = 60.0
GRIP_WIDTH = 60.0
GRIP_BRIDGE = 6.0
GRIP_RECESS_REACH = 8.0
GATE_X = (68.0, 71.0)
GATE_THICKNESS = 2.2
GATE_GROOVE = 1.5
GATE_GAPS = {"unsleeved": 0.45, "sleeved": 0.85}
GATE_SPACER = {"unsleeved": 1.5, "sleeved": 0.0}
BACK_PLATE = 1.5
GUIDE_X = (SHAFT_X[1], OUTPUT_EDGE_X)
DROP_CHAMFER = 2.0
GUIDE_HEIGHT = 3.0
GUIDE_LEAD_IN = 8.0
PIN_DIAMETER = 3.0
PIN_HOLE_DIAMETER = 3.3
PIN_LENGTH = 2.2
SHAFT_PINS_X = (6.0, 52.0)
GUIDE_PINS_X = (90.0, 105.0)
DRAWER_X = (143.2, 218.0)
DRAWER_WALL = 2.4
GUIDE_RIB = (1.0, 10.0)
DRAWER_CLEARANCE = 0.3
DRAWER_SLOT = 34.0
DRAWER_LEDGE = (80.0, 6.0, 11.0)
FIT = 0.2

CAMERA_HEIGHT = 135.0
HOOD_X = (76.0, 182.0)
HOOD_Y = (30.0, 209.0)
HOOD_CLEARANCE = 40.0
HOOD_PLATE = 3.0
HOOD_WALL = 1.6
LIGHT_CHANNEL = 6.0
LIGHT_LIP = 1.0
LIGHT_LIP_HEIGHT = 14.0
LENS_OPENING = (46.0, 40.0)
POST_X = ((76.0, 88.0), (170.0, 182.0))
POST_Y = (24.0, 36.0)
POST_SCREWS_Z = (8.0, 18.0)
PHONE = {"name": "pixel7", "length": 155.6, "width": 73.2, "lens_from_top": 24.0, "lens_from_left_seen_from_back": 20.0,
         "bar_from_top": 13.0, "bar_length": 23.0, "bar_depth": 3.0, "lens_window": 16.0}
PHONE_CLEARANCE = 0.5
PHONE_RIM = 2.5
PHONE_RIM_HEIGHT = 4.0
PHONE_FLOOR = 4.5
DOWEL_DEPTH = 3.0
CHARGER_OPENING = 14.0
CLIP_DIAMETER = 4.6
CLIP_WALL = 1.6
CLIP_OPENING = 3.4
CLIP_HEIGHT = 8.0
CLIP_COLUMNS_X = (171.5, 180.5)
CLIP_HEIGHTS = ((140.0, 95.0, 45.0), (120.0, 70.0, 30.0))

SLEEVED_CARD_LENGTH = 66.0
AXLE_Z = DECK_TOP + WHEEL_RISE - WHEEL_DIAMETER / 2
STROKE = (SHEET["slot"]["x"] + SHEET["slot"]["width"] / 2) - ((GATE_X[0] + GATE_X[1]) / 2 - GATE_THICKNESS / 2
                                                             - SLEEVED_CARD_LENGTH / 2)
FEED_SECTOR_TEETH = 13
FEED_PINION_STOP = 269.5
FEED_LOCK_FROM = 87.0
LOCK_RADIUS = 28.3
FLANGE_RADIUS = 27.0
LOCK_CLEARANCE = 0.3
SADDLE_OFFSET = 1.5
GEAR_MODULE = 1.0
PINION_TEETH = 19
SECTOR_TEETH = 61
GEAR_BACKLASH = 0.15
SECTOR_MARGIN = 2
SECTOR_REACH = 40.0
LOCK_PLANE = (BASE_Y[1] + 5.0, BASE_Y[1] + 8.0)
PLANE_FEED = (BASE_Y[1] + 8.0, BASE_Y[1] + 12.0)
PLANE_FIELD = (BASE_Y[1] + 12.5, BASE_Y[1] + 16.5)
PLANE_ARM = (BASE_Y[1] + 17.0, BASE_Y[1] + 21.5)
LEVER_REST_ANGLE = 100.0
LEVER_LENGTH = 70.0
LEVER_ARM_WIDTH = 8.0
LEVER_HUB_RADIUS = 8.0
LEVER_HOOK_RADIUS = 20.0
BAND_ANCHOR = (125.0, 79.0)
BEAM_Z = (76.0, 82.0)
LEVER_CORE_RADIUS = 28.9
LEVER_ARM_CORE_RADIUS = 26.5
HOOK_LENGTH = 4.0
DRUM_RADIUS = 12.5
DRUM_LENGTH = 6.5
DRUM_FLOOR = 1.0
RATCHET_TEETH = 24
RATCHET_TIP_RADIUS = 9.6
RATCHET_VALLEY_RADIUS = 10.6
PAWLS = 3
PAWL_ROOT_RADIUS = 5.6
PAWL_TIP_RADIUS = 10.2
PAWL_THICKNESS = 1.0
PAWL_SWEEP = 80.0
NYLOCK_DEPTH = 4.2
BRAKE_DIAMETER = 14.0
BRAKE_NUT_THICKNESS = 4.0
BRAKE_THICKNESS = 1.5
SPACER_DIAMETER = 6.0
INNER_RACE_DIAMETER = 4.6
ROD_CLEARANCE = 3.4
NUT_POCKET = 5.7
NUT_DEPTH = 2.6
BEARING_DIAMETER = 10.15
BEARING_WIDTH = 4.0
HUB_FLANGE_DIAMETER = 22.0
HUB_FLANGE = 0.5
O_RING = {"inner": 18.0, "cord": 2.5}
O_RINGS_PER_WHEEL = {"feed": 2, "field": 1}
O_RING_STRETCH = (0.02, 0.07)
O_RING_PLAY = 0.2
HUB_BED_FLANGE_MIN = 0.39
FEED_BLOCK_Y = (87.0, 92.0)
FIELD_BLOCK_Y = (70.0, 75.0)
BLOCK_HALF_WIDTH = 8.0
BOSS_DEPTH = 6.0
RIB_Y = (60.0, 190.0)
RIB_HEIGHT = 5.0
BRACKET_X = (77.0, 101.0)
BRACKET_THICKNESS = 4.0
BRACKET_SCREWS = ((81.0, 7.0), (97.0, 7.0), (89.0, 19.0))
SCREW_HEAD = (5.8, 2.2)
STOP_RADII = (33.0, 42.0)
STOP_DEPTH = 6.0
WHEEL_SLOT_CLEARANCE = 0.5
FIELD_SLOT_CLEARANCE = 0.25

FILAMENTS = {
    "white": {"colour": (0.85, 0.85, 0.83, 1.0), "roughness": 0.55},
    "grey": {"colour": (0.18, 0.18, 0.18, 1.0), "roughness": 0.55},
    "black": {"colour": (0.015, 0.015, 0.015, 1.0), "roughness": 0.5},
    "translucent": {"colour": (0.95, 0.96, 0.97, 1.0), "roughness": 0.35, "transmission": 0.85},
    "tpu": {"colour": (0.03, 0.03, 0.035, 1.0), "roughness": 0.8},
    "nbr": {"colour": (0.02, 0.02, 0.02, 1.0), "roughness": 0.7},
}


def material(colour: str) -> bpy.types.Material:
    """
    The material of one of the filaments the feeder prints with (white, grey, black and
    translucent PETG or PLA, black TPU) or of its bought NBR O-rings, made once and kept at its FILAMENTS settings: matte
    plastic, the translucent one letting light through like frosted PETG.
    """
    settings = FILAMENTS[colour]
    made = bpy.data.materials.get(f"filament_{colour}") or bpy.data.materials.new(f"filament_{colour}")
    shader = next(node for node in made.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = settings["colour"]
    shader.inputs["Roughness"].default_value = settings["roughness"]
    shader.inputs["IOR"].default_value = 1.57
    shader.inputs["Transmission Weight"].default_value = settings.get("transmission", 0.0)
    made.diffuse_color = settings["colour"][:3] + ((0.5,) if settings.get("transmission") else (1.0,))
    made.surface_render_method = "BLENDED" if settings.get("transmission") else "DITHERED"
    return made


def mesh_object(name: str, mesh: bmesh.types.BMesh, colour: str = "white") -> bpy.types.Object:
    """Turns a bmesh into a scene object with the filament colour, replacing an object of the same name."""
    old = bpy.data.objects.get(name)
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)
    data = bpy.data.meshes.new(name)
    mesh.to_mesh(data)
    mesh.free()
    data.materials.append(material(colour))
    made = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(made)
    return made


def box(x: tuple[float, float], y: tuple[float, float], z: tuple[float, float]) -> bmesh.types.BMesh:
    """A cuboid spanning sheet x, sheet y and height z."""
    mesh = bmesh.new()
    bmesh.ops.create_cube(mesh, size=1.0)
    for vertex in mesh.verts:
        vertex.co.x = x[0] if vertex.co.x < 0 else x[1]
        vertex.co.y = -y[1] if vertex.co.y < 0 else -y[0]
        vertex.co.z = z[0] if vertex.co.z < 0 else z[1]
    return mesh


def cut(target: bpy.types.Object, tool: bpy.types.Object, keep_tool: bool = False) -> None:
    """Subtracts the tool from the target and applies it."""
    modifier = target.modifiers.new("cut", "BOOLEAN")
    modifier.operation = "DIFFERENCE"
    modifier.solver = "EXACT"
    modifier.object = tool
    with bpy.context.temp_override(object=target, active_object=target):
        bpy.ops.object.modifier_apply(modifier=modifier.name)
    if not keep_tool:
        bpy.data.objects.remove(tool, do_unlink=True)


def keep_own_material(target: bpy.types.Object) -> None:
    """Drops the material slots booleans carried over from their tools, so each part exports in one colour."""
    own = target.data.materials[0]
    target.data.materials.clear()
    target.data.materials.append(own)
    for polygon in target.data.polygons:
        polygon.material_index = 0


def cutter(name: str, mesh: bmesh.types.BMesh) -> bpy.types.Object:
    """A temporary object that only serves as a boolean tool."""
    return mesh_object(f"_cut_{name}", mesh)


def cells_solid(name: str, cells: list[tuple[float, ...]], top: float, depth: float,
                colour: str) -> bpy.types.Object:
    """
    Cells (sheet x, sheet y, width and, for a rectangle, height) as one solid from `top - depth` to
    `top`. Each cell is a hair (CELL_OVERLAP) larger and all are united, so cells meeting only at a
    corner join through a small overlap instead of a pinched edge, and the deck cut around them
    stays manifold too.
    """
    mesh = bmesh.new()
    for x, y, width, *rest in cells:
        height = rest[0] if rest else width
        cell = box((x - CELL_OVERLAP, x + width + CELL_OVERLAP), (y - CELL_OVERLAP, y + height + CELL_OVERLAP),
                   (top - depth, top))
        cell_mesh = bpy.data.meshes.new("_cell")
        cell.to_mesh(cell_mesh)
        cell.free()
        mesh.from_mesh(cell_mesh)
        bpy.data.meshes.remove(cell_mesh)
    solid = mesh_object(name, mesh, colour)
    union = solid.modifiers.new("union", "BOOLEAN")
    union.operation = "UNION"
    union.solver = "EXACT"
    union.operand_type = "COLLECTION"
    union.use_self = True
    with bpy.context.temp_override(object=solid, active_object=solid):
        bpy.ops.object.modifier_apply(modifier=union.name)
    return solid


def marker_cells() -> list[tuple[float, float, float]]:
    """The black cells of all four markers as squares on the sheet."""
    cells = []
    for marker in SHEET["markers"]:
        rect, rows = marker["rect"], marker["cells"]
        size = rect["width"] / len(rows)
        cells += [(rect["x"] + column * size, rect["y"] + row * size, size)
                  for row, values in enumerate(rows) for column, black in enumerate(values) if black]
    return cells


def marker_fields() -> list[tuple[float, float, float, float]]:
    """
    Each marker with a white quiet zone of QUIET_ZONE_CELLS cells around it, as rectangles on the
    sheet, cut off a millimetre inside the deck's edges. Against the grey deck the detector needs
    this wider white margin than on paper.
    """
    fields = []
    for marker in SHEET["markers"]:
        rect = marker["rect"]
        margin = QUIET_ZONE_CELLS * rect["width"] / len(marker["cells"])
        x0, x1 = max(rect["x"] - margin, BASE_X[0] + 1), min(rect["x"] + rect["width"] + margin, BASE_X[1] - 1)
        y0, y1 = max(rect["y"] - margin, BASE_Y[0] + 1), min(rect["y"] + rect["width"] + margin, BASE_Y[1] - 1)
        fields.append((x0, y0, x1 - x0, y1 - y0))
    return fields


def patch(name: str) -> tuple[float, float, float]:
    rect = SHEET[name]
    return rect["x"], rect["y"], rect["width"]


def wheel_slots() -> list[bmesh.types.BMesh]:
    """
    Openings in the deck where the wheels' O-rings reach through to the cards. The feed wheel
    stays clear of the gate (its O-rings are below the deck from x 64.7 on); the narrow field wheels run
    under the card's short edges, outside the part of the slot the app checks for being empty.
    """
    radius = WHEEL_DIAMETER / 2
    centre = DECK_TOP + WHEEL_RISE - radius
    below = DECK_TOP - DECK_PLATE - centre
    half_chord = math.sqrt(radius ** 2 - min(below, radius) ** 2) + WHEEL_SLOT_CLEARANCE
    rows = ((FEED_WHEEL_X, FEED_WHEEL_Y, FEED_WHEEL_WIDTH, WHEEL_SLOT_CLEARANCE),
            (FIELD_WHEEL_X, FIELD_WHEEL_Y, FIELD_WHEEL_WIDTH, FIELD_SLOT_CLEARANCE))
    return [box((x - half_chord, x + half_chord), (y - width / 2 - clearance, y + width / 2 + clearance),
                (DECK_TOP - DECK_PLATE - 1, DECK_TOP + 1))
            for x, ys, width, clearance in rows for y in ys]


def drop_chamfer() -> bmesh.types.BMesh:
    """A 45° bevel along the deck's edge to the drawer, so a card tipping over it slides down instead of hinging."""
    mesh = bmesh.new()
    corners = [(OUTPUT_EDGE_X - DROP_CHAMFER - 1, DECK_TOP + 1), (OUTPUT_EDGE_X + 1, DECK_TOP + 1),
               (OUTPUT_EDGE_X + 1, DECK_TOP - DROP_CHAMFER - 1)]
    side = []
    for y in (OUTPUT_Y[0], OUTPUT_Y[1]):
        side.append([mesh.verts.new((x, -y, z)) for x, z in corners])
    mesh.faces.new(side[0])
    mesh.faces.new(side[1][::-1])
    for index in range(3):
        following = (index + 1) % 3
        mesh.faces.new([side[0][index], side[0][following], side[1][following], side[1][index]])
    bmesh.ops.recalc_face_normals(mesh, faces=list(mesh.faces))
    return mesh


def build_base(bottom: float = 0.0,
               additions: tuple[Callable[[bpy.types.Object], None], ...] = ()) -> list[bpy.types.Object]:
    """
    The base: an open box whose top plate is the deck, printed upside down so the markers and
    patches lie on the build plate. The base is grey, so the deck itself is the grey patch; white
    inlays carry each marker with its quiet zone and form the white patch, black inlays the
    markers' cells and the black patch. The output bay is open to the right.

    Its walls reach down to `bottom`, the table under the lever feeder. `additions` add what the
    machine needs inside the box; `build()` passes the lever feeder's (FEEDER_BASE_ADDITIONS), the
    sorter its own.
    """
    base = mesh_object("base", box(BASE_X, BASE_Y, (bottom, DECK_TOP)), "grey")
    cut(base, cutter("cavity", box((BASE_X[0] + WALL, BASE_X[1] - WALL), (BASE_Y[0] + WALL, BASE_Y[1] - WALL),
                                   (bottom - 1.0, DECK_TOP - DECK_PLATE))))
    cut(base, cutter("output", box((OUTPUT_EDGE_X, BASE_X[1] + 1), OUTPUT_Y, (bottom - 1.0, DECK_TOP + 1))))
    for index, slot in enumerate(wheel_slots()):
        cut(base, cutter(f"wheel_slot_{index}", slot))
    white = cells_solid("base_white", marker_fields() + [patch("white")], DECK_TOP, INLAY_DEPTH, "white")
    black = cells_solid("base_black", marker_cells() + [patch("black")], DECK_TOP, INLAY_DEPTH, "black")
    cut(white, black, keep_tool=True)
    cut(base, white, keep_tool=True)
    cut(base, black, keep_tool=True)
    for addition in additions:
        addition(base)
    cut(base, cutter("drop_chamfer", drop_chamfer()))
    cut(base, cutter("grip_recess", grip_recess(bottom)))
    keep_own_material(base)
    keep_own_material(white)
    return [base, white, black]


def join(target: bpy.types.Object, tool: bpy.types.Object) -> None:
    """Unites the tool with the target, applies it and removes the tool."""
    modifier = target.modifiers.new("join", "BOOLEAN")
    modifier.operation = "UNION"
    modifier.solver = "EXACT"
    modifier.object = tool
    with bpy.context.temp_override(object=target, active_object=target):
        bpy.ops.object.modifier_apply(modifier=modifier.name)
    bpy.data.objects.remove(tool, do_unlink=True)


def cylinder(x: float, y: float, z: tuple[float, float], diameter: float, segments: int = 32) -> bmesh.types.BMesh:
    """An upright cylinder at sheet x, y spanning height z."""
    mesh = bmesh.new()
    bmesh.ops.create_cone(mesh, cap_ends=True, segments=segments, radius1=diameter / 2, radius2=diameter / 2,
                          depth=z[1] - z[0])
    bmesh.ops.translate(mesh, verts=list(mesh.verts), vec=(x, -y, (z[0] + z[1]) / 2))
    return mesh


def text_solid(name: str, text: str, size: float, depth: float) -> bpy.types.Object:
    """Text as a solid lying in the sheet plane, its top at z 0 and `depth` deep, centred on the origin."""
    curve = bpy.data.curves.new(f"_{name}", "FONT")
    curve.body = text
    curve.size = size
    curve.align_x = "CENTER"
    curve.align_y = "CENTER"
    curve.extrude = depth / 2
    holder = bpy.data.objects.new(f"_{name}", curve)
    bpy.context.scene.collection.objects.link(holder)
    holder.location.z = -depth / 2
    bpy.context.view_layer.update()
    data = bpy.data.meshes.new_from_object(holder.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    data.transform(holder.matrix_world)
    bpy.data.objects.remove(holder, do_unlink=True)
    bpy.data.curves.remove(curve)
    mesh = bmesh.new()
    mesh.from_mesh(data)
    bpy.data.meshes.remove(data)
    bmesh.ops.remove_doubles(mesh, verts=list(mesh.verts), dist=1e-4)
    return mesh_object(name, mesh)


def lane(mode: str) -> tuple[float, float]:
    """The track's inner edges in sheet y for unsleeved or sleeved cards."""
    half = (UNSLEEVED_LANE if mode == "unsleeved" else SLEEVED_LANE) / 2
    return TRACK_CENTRE_Y - half, TRACK_CENTRE_Y + half


def wall_ys() -> tuple[tuple[float, float], tuple[float, float]]:
    """The shaft's side walls in sheet y, outside the sleeved lane."""
    low, high = lane("sleeved")
    return (low - SHAFT_WALL, low), (high, high + SHAFT_WALL)


def pin_positions() -> list[tuple[float, float]]:
    """Where the shaft and the guides are pinned into the deck: in the middle of the shaft walls."""
    ys = [(wall[0] + wall[1]) / 2 for wall in wall_ys()]
    return [(x, y) for x in SHAFT_PINS_X + GUIDE_PINS_X for y in ys]


def prism(corners: list[tuple[float, float]], z: tuple[float, float]) -> bmesh.types.BMesh:
    """An upright prism over a simple (not self-intersecting) outline of sheet points, spanning height z."""
    mesh = bmesh.new()
    bottom = [mesh.verts.new((x, -y, z[0])) for x, y in corners]
    top = [mesh.verts.new((x, -y, z[1])) for x, y in corners]
    mesh.faces.new(bottom)
    mesh.faces.new(top[::-1])
    for index in range(len(corners)):
        following = (index + 1) % len(corners)
        mesh.faces.new([bottom[index], bottom[following], top[following], top[index]])
    bmesh.ops.recalc_face_normals(mesh, faces=list(mesh.faces))
    return mesh


def add_pins(target: bpy.types.Object, positions: list[tuple[float, float]]) -> None:
    """Joins pins to a part's underside, reaching into the deck's pin holes."""
    for index, (x, y) in enumerate(positions):
        join(target, mesh_object(f"_pin_{index}", cylinder(x, y, (DECK_TOP - PIN_LENGTH, DECK_TOP + 0.5), PIN_DIAMETER)))


def build_shaft() -> list[bpy.types.Object]:
    """
    The input shaft: back wall and side walls standing on the deck, open at the top for loading
    and at the bottom where the cards lie on the deck and the feed wheel. Grooves at its front take
    the gate insert, which is the shaft's front wall. The back wall has a window GRIP_WIDTH wide
    from the deck up to a bridge of GRIP_BRIDGE at the top, over a recess in the base (`grip_window`),
    so the stack can be taken out again, down to its bottom card.
    """
    (low_wall, high_wall) = wall_ys()
    top = DECK_TOP + SHAFT_HEIGHT
    shaft = mesh_object("shaft", box(SHAFT_X, (low_wall[0], high_wall[1]), (DECK_TOP, top)))
    cut(shaft, cutter("shaft_inside", box((SHAFT_X[0] + SHAFT_WALL, SHAFT_X[1] + 1), (low_wall[1], high_wall[0]),
                                          (DECK_TOP - 1, top + 1))))
    centre = (GATE_X[0] + GATE_X[1]) / 2
    groove_x = (centre - GATE_THICKNESS / 2 - FIT, centre + GATE_THICKNESS / 2 + FIT)
    cut(shaft, cutter("gate_groove", box(groove_x, (low_wall[1] - GATE_GROOVE - FIT, high_wall[0] + GATE_GROOVE + FIT),
                                         (DECK_TOP - 1, top + 1))))
    cut(shaft, cutter("grip", grip_window((SHAFT_X[0] - 1, SHAFT_X[0] + SHAFT_WALL + 1), DECK_TOP - 1)))
    add_pins(shaft, [position for position in pin_positions() if position[0] in SHAFT_PINS_X])
    return [shaft]


def grip_window(x: tuple[float, float], bottom: float) -> bmesh.types.BMesh:
    """
    The opening at the shaft's outer long side: GRIP_WIDTH wide around the track's middle, from
    `bottom` up to GRIP_BRIDGE below the shaft's top, through x.
    """
    y = (TRACK_CENTRE_Y - GRIP_WIDTH / 2, TRACK_CENTRE_Y + GRIP_WIDTH / 2)
    return box(x, y, (bottom, DECK_TOP + SHAFT_HEIGHT - GRIP_BRIDGE))


def grip_recess(bottom: float = 0.0) -> bmesh.types.BMesh:
    """
    The recess in the base under the grip window: GRIP_RECESS_REACH into the deck from its outer
    edge, through the deck plate and the outer wall down to the table, so the fingers get under the
    bottom card and the upside-down print has no long bridge there.
    """
    y = (TRACK_CENTRE_Y - GRIP_WIDTH / 2, TRACK_CENTRE_Y + GRIP_WIDTH / 2)
    return box((BASE_X[0] - 1, BASE_X[0] + GRIP_RECESS_REACH), y, (bottom - 1.0, DECK_TOP + 1))


def build_gate(mode: str) -> list[bpy.types.Object]:
    """
    The gate insert: the shaft's front wall, standing on the deck in the shaft's grooves, with a gap
    above the deck across the lane that lets one card through but not two. The cards behind it rest
    against its back face, so the unsleeved insert is GATE_SPACER thicker inside the lane: both card
    sizes then rest with the same centre and end centred in the field after the same stroke.
    Printed lying flat, so the gap is drawn in the plane and keeps its size; the gap is engraved on
    its front.
    """
    gap = GATE_GAPS[mode]
    centre = (GATE_X[0] + GATE_X[1]) / 2
    front = centre + GATE_THICKNESS / 2
    back = centre - GATE_THICKNESS / 2 - GATE_SPACER[mode]
    (low_wall, high_wall) = wall_ys()
    gate = mesh_object(f"gate_{mode}", box((centre - GATE_THICKNESS / 2, front),
                                           (low_wall[1] - GATE_GROOVE, high_wall[0] + GATE_GROOVE),
                                           (DECK_TOP, DECK_TOP + SHAFT_HEIGHT + 5)))
    if GATE_SPACER[mode]:
        join(gate, mesh_object("_gate_spacer", box((back, front), (low_wall[1] + FIT, high_wall[0] - FIT),
                                                   (DECK_TOP, DECK_TOP + SHAFT_HEIGHT))))
    cut(gate, cutter("gate_gap", box((back - 1, front + 1), lane("sleeved"), (DECK_TOP - 1, DECK_TOP + gap))))
    label = text_solid("_gate_label", f"{gap:.2f}", 8.0, 0.4)
    label.rotation_euler = (math.radians(90), 0.0, math.radians(90))
    label.location = (centre + GATE_THICKNESS / 2, -TRACK_CENTRE_Y, DECK_TOP + SHAFT_HEIGHT - 6)
    bpy.context.view_layer.update()
    label.data.transform(label.matrix_world)
    label.matrix_world.identity()
    cut(gate, label)
    return [gate]


def build_back_plate() -> list[bpy.types.Object]:
    """
    The unsleeved cards' back plate: it hangs over the shaft's back wall and moves the stack
    BACK_PLATE forward, so the unsleeved stack has as little play against the gate's spacer as the
    sleeved stack has against its gate, and the first card rests where the following ones do. It
    has the shaft's grip window too.
    """
    low, high = lane("sleeved")
    inner = SHAFT_X[0] + SHAFT_WALL
    top = DECK_TOP + SHAFT_HEIGHT
    plate = mesh_object("back_plate_unsleeved", box((inner, inner + BACK_PLATE), (low + FIT, high - FIT), (DECK_TOP + 0.2, top + 2)))
    join(plate, mesh_object("_back_plate_hook", box((SHAFT_X[0] - 1.6 - FIT, inner), (low + FIT, high - FIT), (top + FIT, top + 2))))
    join(plate, mesh_object("_back_plate_lip", box((SHAFT_X[0] - 1.6 - FIT, SHAFT_X[0] - FIT), (low + FIT, high - FIT),
                                                    (top - 8, top + 2))))
    cut(plate, cutter("grip", grip_window((SHAFT_X[0] - 3, inner + BACK_PLATE + 1), DECK_TOP - 1)))
    return [plate]


def build_guides(mode: str) -> list[bpy.types.Object]:
    """
    The side guides along the field for one card size, pinned into the deck; their inner faces
    widen towards the gate, so a card from the wider shaft is led into the lane.
    """
    low, high = lane(mode)
    (low_wall, high_wall) = wall_ys()
    parts = []
    for side, (outer, inner) in (("low", (low_wall[0], low)), ("high", (high_wall[1], high))):
        y = (min(outer, inner), max(outer, inner))
        guide = mesh_object(f"guide_{mode}_{side}", box(GUIDE_X, y, (DECK_TOP, DECK_TOP + GUIDE_HEIGHT)))
        edge = (low_wall[1] if side == "low" else high_wall[0])
        if abs(edge - inner) > 1e-6:
            corners = [(GUIDE_X[0] - 1, edge), (GUIDE_X[0], edge), (GUIDE_X[0] + GUIDE_LEAD_IN, inner),
                       (GUIDE_X[0] - 1, inner)]
            cut(guide, cutter(f"lead_{side}", prism(corners, (DECK_TOP - 1, DECK_TOP + GUIDE_HEIGHT + 1))))
        add_pins(guide, [(x, pin_y) for x, pin_y in pin_positions() if x in GUIDE_PINS_X and y[0] < pin_y < y[1]])
        parts.append(guide)
    return parts


def build_drawer() -> list[bpy.types.Object]:
    """
    The output drawer under the deck's edge: cards tip over the edge into it. Its back wall ends
    below the foot of the deck's bevel, so a card slides off the bevel without catching on it. A
    V-groove along each side runs on the rib of the base's rail. Its front has a slot down to the
    floor to reach the cards, and on either side of it a pull ledge whose underside slopes at 45°
    so it prints without support.
    """
    y = (OUTPUT_Y[0] + DRAWER_CLEARANCE, OUTPUT_Y[1] - DRAWER_CLEARANCE)
    top = DECK_TOP - 0.5
    drawer = mesh_object("drawer", box(DRAWER_X, y, (0.0, top)))
    cut(drawer, cutter("drawer_inside", box((DRAWER_X[0] + DRAWER_WALL, DRAWER_X[1] - DRAWER_WALL),
                                            (y[0] + DRAWER_WALL, y[1] - DRAWER_WALL), (DRAWER_WALL, top + 1))))
    cut(drawer, cutter("drawer_back_top", box((DRAWER_X[0] - 1, DRAWER_X[0] + DRAWER_WALL + 0.5), (y[0] - 1, y[1] + 1),
                                              (DECK_TOP - DROP_CHAMFER - 0.5, top + 1))))
    width, reach, ledge_top = DRAWER_LEDGE
    front = DRAWER_X[1] - 0.1
    ledge = [(front, ledge_top - reach - 2), (front + reach, ledge_top - 2), (front + reach, ledge_top), (front, ledge_top)]
    join(drawer, mesh_object("_drawer_ledge", extrude_xz(ledge, (TRACK_CENTRE_Y - width / 2, TRACK_CENTRE_Y + width / 2))))
    cut(drawer, cutter("drawer_slot", box((DRAWER_X[1] - DRAWER_WALL - 1, DRAWER_X[1] + reach + 1),
                                          (TRACK_CENTRE_Y - DRAWER_SLOT / 2, TRACK_CENTRE_Y + DRAWER_SLOT / 2),
                                          (DRAWER_WALL, top + 1))))
    for side, face in (("low", y[0]), ("high", y[1])):
        cut(drawer, cutter(f"drawer_groove_{side}", extrude_yz(guide_profile(face, 1 if side == "low" else -1, 0.3),
                                                               (DRAWER_X[0] - 1, DRAWER_X[1] + reach + 1))))
    return [drawer]


def guide_profile(face: float, inward: int, clearance: float) -> list[tuple[float, float]]:
    """
    The drawer guide's 45° V profile in (sheet y, z) at a side face, reaching GUIDE_RIB[0] (plus
    `clearance`) in the direction `inward` around the height GUIDE_RIB[1]: the rib on the base's
    rail, or with clearance the groove in the drawer.
    """
    depth, middle = GUIDE_RIB[0] + clearance, GUIDE_RIB[1]
    back = face - inward * 0.1
    return [(back, middle - depth - 0.1), (face + inward * depth, middle), (back, middle + depth + 0.1)]


def extrude_yz(outline: list[tuple[float, float]], x: tuple[float, float]) -> bmesh.types.BMesh:
    """A solid from an outline of (sheet y, z) points, spanning x."""
    mesh = bmesh.new()
    face = mesh.faces.new([mesh.verts.new((x[0], -y, z)) for y, z in outline])
    extruded = bmesh.ops.extrude_face_region(mesh, geom=[face])
    for vertex in (element for element in extruded["geom"] if isinstance(element, bmesh.types.BMVert)):
        vertex.co.x = x[1]
    bmesh.ops.recalc_face_normals(mesh, faces=list(mesh.faces))
    return mesh


def pin_holes(base: bpy.types.Object) -> None:
    """Pin holes in the deck for the shaft and the guides."""
    for index, (x, y) in enumerate(pin_positions()):
        cut(base, cutter(f"pin_hole_{index}", cylinder(x, y, (DECK_TOP - DECK_PLATE - 1, DECK_TOP + 1), PIN_HOLE_DIAMETER)))


def drawer_rails(base: bpy.types.Object) -> None:
    """The drawer's side rails with their guide ribs and end stops."""
    rail_x = (OUTPUT_EDGE_X - 1.6, BASE_X[1] - WALL)
    for side, rail_y in (("low", (OUTPUT_Y[0] - DRAWER_WALL, OUTPUT_Y[0])), ("high", (OUTPUT_Y[1], OUTPUT_Y[1] + DRAWER_WALL))):
        join(base, mesh_object(f"_drawer_rail_{side}", box(rail_x, rail_y, (0.0, DECK_TOP - DECK_PLATE + 0.1))))
        face, inward = (OUTPUT_Y[0], 1) if side == "low" else (OUTPUT_Y[1], -1)
        join(base, mesh_object(f"_drawer_rib_{side}", extrude_yz(guide_profile(face, inward, 0.0), rail_x)))
        stop_y = (OUTPUT_Y[0] - 0.1, OUTPUT_Y[0] + 2) if side == "low" else (OUTPUT_Y[1] - 2, OUTPUT_Y[1] + 0.1)
        join(base, mesh_object(f"_drawer_stop_{side}", box((OUTPUT_EDGE_X - 1.6, OUTPUT_EDGE_X), stop_y,
                                                            (0.0, DECK_TOP - DECK_PLATE + 0.1))))


def rotated(point: tuple[float, float], centre: tuple[float, float], degrees: float) -> tuple[float, float]:
    """A point in the xz plane turned about a centre, counterclockwise seen with x right and z up."""
    angle = math.radians(degrees)
    dx, dz = point[0] - centre[0], point[1] - centre[1]
    return (centre[0] + dx * math.cos(angle) - dz * math.sin(angle),
            centre[1] + dx * math.sin(angle) + dz * math.cos(angle))


def polar(centre: tuple[float, float], radius: float, degrees: float) -> tuple[float, float]:
    angle = math.radians(degrees)
    return centre[0] + radius * math.cos(angle), centre[1] + radius * math.sin(angle)


def circle_outline(centre: tuple[float, float], radius: float, segments: int = 48) -> list[tuple[float, float]]:
    return [polar(centre, radius, 360 * index / segments) for index in range(segments)]


def teardrop_outline(centre: tuple[float, float], radius: float, segments: int = 48) -> list[tuple[float, float]]:
    """
    A round hole with a 45° point downward: the base is printed upside down, so the point faces up
    in the printer and the hole's top needs no support.
    """
    points = [point for point in circle_outline(centre, radius, segments)
              if not -135 < math.degrees(math.atan2(point[1] - centre[1], point[0] - centre[0])) < -45]
    points.append((centre[0], centre[1] - radius * math.sqrt(2)))
    return sorted(points, key=lambda point: math.atan2(point[1] - centre[1], point[0] - centre[0]))


def extrude_xz(outline: list[tuple[float, float]], y: tuple[float, float]) -> bmesh.types.BMesh:
    """A solid from an outline in the xz plane (counterclockwise, any shape), spanning sheet y."""
    mesh = bmesh.new()
    front = [mesh.verts.new((x, -y[0], z)) for x, z in outline]
    face = mesh.faces.new(front)
    extruded = bmesh.ops.extrude_face_region(mesh, geom=[face])
    for vertex in (element for element in extruded["geom"] if isinstance(element, bmesh.types.BMVert)):
        vertex.co.y = -y[1]
    bmesh.ops.recalc_face_normals(mesh, faces=list(mesh.faces))
    return mesh


def involute_half_angle(radius: float, teeth: int, module: float) -> float:
    """Half the angular thickness of a 20° involute tooth at a radius, less half of GEAR_BACKLASH."""
    pitch = module * teeth / 2
    base = pitch * math.cos(math.radians(20))
    alpha = math.acos(min(1.0, base / max(radius, base)))
    return math.pi / (2 * teeth) - GEAR_BACKLASH / (2 * pitch) + involute(math.radians(20)) - involute(alpha)


def involute(alpha: float) -> float:
    return math.tan(alpha) - alpha


def gear_outline(centre: tuple[float, float], teeth: int, module: float, first_tooth: float) -> list[tuple[float, float]]:
    """
    A spur gear's outline in the xz plane, counterclockwise, with a tooth centred at
    `first_tooth` degrees; below the base circle the flanks run radially down to the root.
    """
    pitch = module * teeth / 2
    base = pitch * math.cos(math.radians(20))
    tip, root = pitch + module, pitch - 1.25 * module
    start = max(root, base)
    flank = ([root] if root < base else []) + [start + (tip - start) * step / 6 for step in range(7)]
    points = []
    for tooth in range(teeth):
        middle = math.radians(first_tooth) + 2 * math.pi * tooth / teeth
        rising = [(radius, middle - involute_half_angle(radius, teeth, module)) for radius in flank]
        falling = [(radius, middle + involute_half_angle(radius, teeth, module)) for radius in reversed(flank)]
        points += [(centre[0] + radius * math.cos(angle), centre[1] + radius * math.sin(angle))
                   for radius, angle in rising + falling]
    return points


def ratchet_outline(centre: tuple[float, float]) -> list[tuple[float, float]]:
    """
    The inside of a freewheel drum: RATCHET_TEETH saw teeth whose ramps rise counterclockwise and
    whose steep faces face clockwise, so a drum turning clockwise (feeding) catches the pawls.
    """
    points = []
    pitch = 360 / RATCHET_TEETH
    for tooth in range(RATCHET_TEETH):
        start = tooth * pitch
        points += [polar(centre, RATCHET_TIP_RADIUS + (RATCHET_VALLEY_RADIUS - RATCHET_TIP_RADIUS) * step / 5,
                         start + pitch * step / 5 - (0.01 if step == 5 else 0)) for step in range(6)]
    return points


def hex_outline(centre: tuple[float, float], across_flats: float) -> list[tuple[float, float]]:
    return [polar(centre, across_flats / math.sqrt(3), 30 + 60 * index) for index in range(6)]


def pawl_outline(centre: tuple[float, float], root_angle: float) -> list[tuple[float, float]]:
    """
    One flexible pawl of a freewheel hub: a strip spiralling counterclockwise from the hub ring to
    a tip that reaches into the drum's teeth; pushed clockwise at its tip it is loaded in
    compression and drives the hub, pushed the other way it bends inward over the ramps.
    """
    steps = 10
    inner, outer = [], []
    for step in range(steps + 1):
        share = step / steps
        radius = PAWL_ROOT_RADIUS + (PAWL_TIP_RADIUS - PAWL_ROOT_RADIUS) * share
        angle = root_angle + PAWL_SWEEP * share
        inner.append(polar(centre, radius - PAWL_THICKNESS / 2, angle))
        outer.append(polar(centre, radius + PAWL_THICKNESS / 2, angle))
    return inner + list(reversed(outer))


def pawl_roots() -> list[float]:
    """
    Where the pawls start: a third of a tooth apart beyond even spacing, so one of them catches
    every RATCHET_STEP degrees instead of all together once per tooth.
    """
    pitch = 360 / RATCHET_TEETH
    return [index * (360 / PAWLS + pitch / PAWLS) for index in range(PAWLS)]


def axle_hole(name: str, centre: tuple[float, float], y: tuple[float, float], diameter: float) -> bpy.types.Object:
    return cutter(name, extrude_xz(circle_outline(centre, diameter / 2, 32), y))


def axle(kind: str) -> tuple[float, float]:
    """The axle centre of the feed wheel W1 or the field wheel W2 in the xz plane."""
    return (FEED_WHEEL_X if kind == "feed" else FIELD_WHEEL_X), AXLE_Z


def pivot() -> tuple[float, float]:
    """The lever's pivot: as far from both axles as the gears need, above the deck between them."""
    distance = GEAR_MODULE * (SECTOR_TEETH + PINION_TEETH) / 2
    half = (FIELD_WHEEL_X - FEED_WHEEL_X) / 2
    return FEED_WHEEL_X + half, AXLE_Z + math.sqrt(distance ** 2 - half ** 2)


def direction(origin: tuple[float, float], target: tuple[float, float]) -> float:
    return math.degrees(math.atan2(target[1] - origin[1], target[0] - origin[0]))


def wheel_turn(travel: float) -> float:
    """Degrees a wheel turns to move a card by `travel` millimetres."""
    return math.degrees(travel / (WHEEL_DIAMETER / 2))


def wheel_travel(degrees: float) -> float:
    """Millimetres a card moves while a wheel turns by `degrees`."""
    return math.radians(degrees) * WHEEL_DIAMETER / 2


def ratchet_step() -> float:
    """The angle after which the next pawl catches: a tooth's pitch shared among the staggered pawls."""
    return 360 / (RATCHET_TEETH * PAWLS)


def backlash_degrees() -> float:
    """The gear backlash of a sector and its pinion, as an angle of the pinion."""
    return math.degrees(2 * GEAR_BACKLASH / (GEAR_MODULE * PINION_TEETH / 2))


def delivered_turn(pinion_turn: float) -> float:
    """
    How far a wheel turns per press once presses repeat: the pinion turns back by its turn less the
    backlash, and the next press only drives the wheel from the next ratchet step on.
    """
    return ratchet_step() * math.floor((pinion_turn - backlash_degrees()) / ratchet_step())


def field_lever_turn() -> float:
    """
    The lever's full turn: the field pinion turns so far that, after backlash and the ratchet
    steps, the field wheel moves the card by the ratchet step nearest to STROKE, with half a step
    to spare either side.
    """
    step = ratchet_step()
    wanted = round(wheel_turn(STROKE) / step) * step
    return (wanted + step / 2 + backlash_degrees()) * PINION_TEETH / SECTOR_TEETH


def o_ring_seat() -> tuple[float, float, float]:
    """
    The groove floor diameter that lets a stretched O_RING reach exactly WHEEL_DIAMETER, with the
    ring's cord after stretching and the stretch itself. A stretched ring keeps its volume, so its
    cord gets thinner as its middle diameter grows; the floor is found by fixed-point iteration.
    Refuses a ring whose stretch on that floor lies outside O_RING_STRETCH: too loose and it slips
    on the hub, too tight and it wears and pulls the hub's flanges.
    """
    inner, cord = O_RING["inner"], O_RING["cord"]
    volume = cord ** 2 * (inner + cord)
    stretched = cord
    for _ in range(50):
        floor = WHEEL_DIAMETER - 2 * stretched
        stretched = math.sqrt(volume / (floor + stretched))
    stretch = floor / inner - 1
    if not O_RING_STRETCH[0] <= stretch <= O_RING_STRETCH[1]:
        raise ValueError(f"O-ring {inner} x {cord} stretches {stretch:.1%} on a {floor:.2f} mm groove floor")
    return floor, stretched, stretch


def torus(centre: tuple[float, float], y: float, major: float, minor: float, segments: int = 96,
          sides: int = 16) -> bmesh.types.BMesh:
    """A ring around an axle along sheet y, its cord centred at sheet y `y`, as an O-ring on its hub."""
    mesh = bmesh.new()
    rings = []
    for around in range(segments):
        u = 2 * math.pi * around / segments
        ring = []
        for side in range(sides):
            v = 2 * math.pi * side / sides
            radius = major + minor * math.cos(v)
            ring.append(mesh.verts.new((centre[0] + radius * math.cos(u), -(y + minor * math.sin(v)),
                                        centre[1] + radius * math.sin(u))))
        rings.append(ring)
    for around in range(segments):
        this, following = rings[around], rings[(around + 1) % segments]
        for side in range(sides):
            mesh.faces.new((this[side], this[(side + 1) % sides], following[(side + 1) % sides], following[side]))
    bmesh.ops.recalc_face_normals(mesh, faces=list(mesh.faces))
    return mesh


def revolve(centre: tuple[float, float], profile: list[tuple[float, float]], segments: int = 64) -> bmesh.types.BMesh:
    """A solid of revolution around an axle along sheet y, from a closed profile of (radius, sheet y) points, all off the axis."""
    mesh = bmesh.new()
    rings = [[mesh.verts.new((centre[0] + radius * math.cos(2 * math.pi * around / segments), -y,
                              centre[1] + radius * math.sin(2 * math.pi * around / segments)))
              for radius, y in profile] for around in range(segments)]
    for around in range(segments):
        this, following = rings[around], rings[(around + 1) % segments]
        for point in range(len(profile)):
            after = (point + 1) % len(profile)
            mesh.faces.new((this[point], this[after], following[after], following[point]))
    bmesh.ops.recalc_face_normals(mesh, faces=list(mesh.faces))
    return mesh


def hub_profile(y: float, width: float, count: int, floor: float, cord: float) -> list[tuple[float, float]]:
    """
    The hub's cross-section as (radius, sheet y), from the bore out. The hub prints lying with its
    high-y face on the bed: there a flat flange holds the rings; on the other side, which faces up in
    the printer, the groove's wall rises at 45° tangent to the nearest ring, so it needs no support and
    still covers the ring's inner half. O_RING_PLAY leaves room for a ring at the top of its tolerance.
    """
    nominal = O_RING["cord"]
    flange = HUB_FLANGE_DIAMETER / 2
    first = y - (count - 1) * nominal / 2
    bed_face = y + (count - 1) * nominal / 2 + nominal / 2 + O_RING_PLAY / 2
    centre_radius = (floor + cord) / 2
    tangent = first + centre_radius - (nominal / 2 + O_RING_PLAY / 2) * math.sqrt(2)
    top, bed = y - width / 2, y + width / 2
    if not top < tangent - floor / 2 < bed_face <= bed - HUB_BED_FLANGE_MIN:
        raise ValueError(f"{count} O-rings of {nominal} mm do not fit a {width} mm hub")
    rim = min(flange, tangent - top)
    profile = [(ROD_CLEARANCE / 2, top), (ROD_CLEARANCE / 2, bed), (flange, bed), (flange, bed_face),
               (floor / 2, bed_face), (floor / 2, tangent - floor / 2)]
    if rim < flange:
        return profile + [(rim, top)]
    return profile + [(flange, tangent - flange), (flange, top)]


def build_wheels() -> list[bpy.types.Object]:
    """
    The wheels' hubs (PLA) with their O-rings: a hub carries an M3 nut in a hex pocket, so a nut on
    either side locks it on the threaded rod where its slot is; its groove holds O_RINGS_PER_WHEEL
    bought O-rings side by side, whose outside makes the wheel's diameter (see `hub_profile`). The
    rings are shown in the scene but not exported.
    """
    floor, cord, _ = o_ring_seat()
    parts = []
    for kind, ys, width in (("feed", FEED_WHEEL_Y, FEED_WHEEL_WIDTH), ("field", FIELD_WHEEL_Y, FIELD_WHEEL_WIDTH)):
        centre = axle(kind)
        count = O_RINGS_PER_WHEEL[kind]
        for index, y in enumerate(ys):
            hub = mesh_object(f"hub_{kind}_{index}", revolve(centre, hub_profile(y, width, count, floor, cord)))
            top = y - width / 2
            cut(hub, cutter("hub_nut", extrude_xz(hex_outline(centre, NUT_POCKET), (top - 1, top + NUT_DEPTH))))
            parts.append(hub)
            for ring in range(count):
                ring_y = y + (ring - (count - 1) / 2) * O_RING["cord"]
                parts.append(mesh_object(f"o_ring_{kind}_{index}_{ring}", torus(centre, ring_y, (floor + cord) / 2, cord / 2), "nbr"))
    return parts


def bearing_seat(name: str, centre: tuple[float, float], y: tuple[float, float]) -> bpy.types.Object:
    return cutter(name, extrude_xz(teardrop_outline(centre, BEARING_DIAMETER / 2), y))


def drive_base_additions(base: bpy.types.Object) -> None:
    """
    What the drive needs in the base: bearing blocks under the deck for the axles' inner ends,
    bosses in the front wall for their outer bearings, ribs from wall to wall that stiffen the
    deck, and bosses with nut slots, open to the bottom, for the bracket's screws.
    """
    front = BASE_Y[1]
    plate_bottom = DECK_TOP - DECK_PLATE
    for kind, block_y in (("feed", FEED_BLOCK_Y), ("field", FIELD_BLOCK_Y)):
        centre = axle(kind)
        block_x = (centre[0] - BLOCK_HALF_WIDTH, centre[0] + BLOCK_HALF_WIDTH)
        bottom = centre[1] - BEARING_DIAMETER / 2 - 3
        join(base, mesh_object(f"_block_{kind}", box(block_x, block_y, (bottom, plate_bottom + 0.1))))
        join(base, mesh_object(f"_boss_{kind}", box(block_x, (front - BOSS_DEPTH, front - 0.1), (bottom, plate_bottom + 0.1))))
        cut(base, bearing_seat(f"seat_block_{kind}", centre, (block_y[0] + 1, block_y[1] + 1)))
        cut(base, bearing_seat(f"seat_boss_{kind}", centre, (front - BEARING_WIDTH, front + 1)))
        cut(base, axle_hole(f"rod_block_{kind}", centre, (block_y[0] - 1, block_y[1]), ROD_CLEARANCE))
        cut(base, axle_hole(f"rod_boss_{kind}", centre, (front - BOSS_DEPTH - 1, front), ROD_CLEARANCE))
    for index, y in enumerate(RIB_Y):
        join(base, mesh_object(f"_rib_{index}", box((BASE_X[0] + WALL - 0.1, BASE_X[1] - WALL + 0.1), (y - 1, y + 1),
                                                   (plate_bottom - RIB_HEIGHT, plate_bottom + 0.1))))
    screw_bosses(base, BRACKET_SCREWS, front, -1)


def screw_bosses(base: bpy.types.Object, screws: tuple[tuple[float, float], ...], face: float, inward: int) -> None:
    """
    Bosses inside a wall of the base for horizontal M3 screws at (x, z): each with a through hole
    and a nut pocket whose slot is open to the base's bottom, so the nut drops in from below.
    `face` is the wall's outer face in sheet y, `inward` the direction into the base (+1 or -1).
    Where screws share an x, the upper nut has to go in before the lower one.
    """
    plate_bottom = DECK_TOP - DECK_PLATE

    def span(near: float, far: float) -> tuple[float, float]:
        """The sheet y range from `near` to `far` millimetres into the wall from its outer face."""
        return min(face + inward * near, face + inward * far), max(face + inward * near, face + inward * far)

    for x in sorted({x for x, _ in screws}):
        top = max(z for sx, z in screws if sx == x)
        join(base, mesh_object("_screw_boss", box((x - 5, x + 5), span(0.1, 8), (0.0, min(top + 5, plate_bottom + 0.1)))))
    for index, (x, z) in enumerate(screws):
        cut(base, axle_hole(f"screw_{index}", (x, z), span(-1, 9), ROD_CLEARANCE))
        nut = hex_outline((x, z), NUT_POCKET)
        slot = [(x - NUT_POCKET / 2, -1.0), (x + NUT_POCKET / 2, -1.0), (x + NUT_POCKET / 2, z), (x - NUT_POCKET / 2, z)]
        for part, outline in (("nut", nut), ("slot", slot)):
            cut(base, cutter(f"screw_{part}_{index}", extrude_xz(outline, span(6 - NUT_DEPTH, 6))))


def intersect(target: bpy.types.Object, tool: bpy.types.Object) -> None:
    """Keeps only what the target shares with the tool, and removes the tool."""
    modifier = target.modifiers.new("keep", "BOOLEAN")
    modifier.operation = "INTERSECT"
    modifier.solver = "EXACT"
    modifier.object = tool
    with bpy.context.temp_override(object=target, active_object=target):
        bpy.ops.object.modifier_apply(modifier=modifier.name)
    bpy.data.objects.remove(tool, do_unlink=True)


def arc_wedge(centre: tuple[float, float], radius: float, first: float, last: float) -> list[tuple[float, float]]:
    return [centre] + [polar(centre, radius, first + (last - first) * step / 24) for step in range(25)]


def sector(name: str, kind: str, plane: tuple[float, float]) -> bpy.types.Object:
    """
    One toothed sector of the lever, meshing with the pinion of the W1 or W2 axle: a disc kept
    clear of that pinion, with teeth only along the arc that passes the pinion, ending in tooth
    gaps. The field sector's arc covers the whole turn plus SECTOR_MARGIN teeth either side. The
    feed sector has FEED_SECTOR_TEETH teeth beyond the one meshing at rest, so its pinion stops at
    FEED_PINION_STOP (see `lock_arc` for what holds it there).
    """
    centre = pivot()
    towards = direction(centre, axle(kind))
    pitch_angle = 360 / SECTOR_TEETH
    last = towards + (SECTOR_MARGIN + 0.5) * pitch_angle
    if kind == "feed":
        first = towards - (FEED_SECTOR_TEETH + 0.5) * pitch_angle
    else:
        first = towards - (math.ceil(field_lever_turn() / pitch_angle) + SECTOR_MARGIN + 0.5) * pitch_angle
    teeth = mesh_object(name, extrude_xz(gear_outline(centre, SECTOR_TEETH, GEAR_MODULE, towards), plane))
    intersect(teeth, mesh_object("_wedge", extrude_xz(arc_wedge(centre, SECTOR_REACH, first, last),
                                                      (plane[0] - 1, plane[1] + 1))))
    root = GEAR_MODULE * SECTOR_TEETH / 2 - 1.25 * GEAR_MODULE
    join(teeth, mesh_object("_sector_disc", extrude_xz(circle_outline(centre, root - 0.3, 96), plane)))
    return teeth


def lock_arc() -> list[tuple[float, float]]:
    """
    The locking arc under the lever: from FEED_LOCK_FROM, just after the feed sector's last
    contact, to the end of the press, a band out to LOCK_RADIUS passes the feed pinion's drum and
    sits in its saddle, so the pinion keeps its angle until the teeth mesh again on the way back
    (the principle of a Geneva drive). Elsewhere the lever's flange stays at FLANGE_RADIUS, clear
    of the drum.
    """
    centre = pivot()
    towards = direction(centre, axle("feed"))
    first, last = towards - field_lever_turn() - 6, towards - FEED_LOCK_FROM
    outer = [polar(centre, LOCK_RADIUS, first + (last - first) * step / 24) for step in range(25)]
    inner = [polar(centre, FLANGE_RADIUS - 2, last - (last - first) * step / 24) for step in range(25)]
    return outer + inner


def build_lever() -> list[bpy.types.Object]:
    """
    The lever: a hub on two 623ZZ bearings (a spacer tube between their inner races) around the
    pivot screw, the two toothed sectors on a solid core, and an arm with a foot at its tip.
    Pressed until the foot meets the table, the lever has turned by `field_lever_turn()`. A rubber
    band from the arm's hook to the bracket's anchor pulls it back against the bracket's stop.
    Printed with the flange on the bed: the flange reaches out under the feed sector's teeth except
    where the feed drum passes (there it stays at FLANGE_RADIUS); the arm beyond the core needs
    support.
    """
    centre = pivot()
    hub_y = (LOCK_PLANE[0], PLANE_ARM[1])
    flange_y = (LOCK_PLANE[0], PLANE_FEED[0] + 0.2)
    lever = mesh_object("lever", extrude_xz(circle_outline(centre, LEVER_CORE_RADIUS, 96), flange_y))
    towards = direction(centre, axle("feed"))
    half_width = math.degrees(math.asin((DRUM_RADIUS + 1) / (GEAR_MODULE * (SECTOR_TEETH + PINION_TEETH) / 2)))
    sweep = (towards - field_lever_turn() - half_width, towards + half_width)
    clear = [polar(centre, SECTOR_REACH, sweep[0] + (sweep[1] - sweep[0]) * step / 24) for step in range(25)]
    clear += [polar(centre, FLANGE_RADIUS, sweep[1] - (sweep[1] - sweep[0]) * step / 24) for step in range(25)]
    cut(lever, cutter("flange_clearance", extrude_xz(clear, (flange_y[0] - 1, flange_y[1] - 0.2))))
    if FEED_LOCK_FROM < field_lever_turn():
        join(lever, mesh_object("_lock", extrude_xz(lock_arc(), (LOCK_PLANE[0], PLANE_FEED[0] + 0.2))))
    join(lever, mesh_object("_core", extrude_xz(circle_outline(centre, LEVER_CORE_RADIUS, 96),
                                                (PLANE_FEED[0] + 0.2, PLANE_FIELD[1] - 0.2))))
    join(lever, mesh_object("_arm_core", extrude_xz(circle_outline(centre, LEVER_ARM_CORE_RADIUS, 96),
                                                    (PLANE_FIELD[1] - 0.2, PLANE_ARM[1] - 0.2))))
    join(lever, sector("_sector_field", "field", PLANE_FIELD))
    join(lever, sector("_sector_feed", "feed", PLANE_FEED))
    rest = LEVER_REST_ANGLE
    half = LEVER_ARM_WIDTH / 2
    root, tip = polar(centre, LEVER_HUB_RADIUS - 1, rest), polar(centre, LEVER_LENGTH, rest)
    arm = [polar(root, half, rest - 90), polar(tip, half, rest - 90), polar(tip, half, rest + 90), polar(root, half, rest + 90)]
    join(lever, mesh_object("_arm", extrude_xz(arm, PLANE_ARM)))
    pressed = field_lever_turn()
    end = rotated(polar(centre, LEVER_LENGTH - half, rest), centre, pressed)
    foot = [(end[0] - half, 0.0), (end[0] + half, 0.0), (end[0] + half, end[1] + 1), (end[0] - half, end[1] + 1)]
    join(lever, mesh_object("_foot", extrude_xz([rotated(point, centre, -pressed) for point in foot], PLANE_ARM)))
    add_hook(lever, polar(centre, LEVER_HOOK_RADIUS, rest), PLANE_ARM[1])
    cut(lever, axle_hole("pivot_bore", centre, (hub_y[0] - 1, hub_y[1] + 1), INNER_RACE_DIAMETER + 0.6))
    for side, span in (("in", (hub_y[0] - 1, hub_y[0] + BEARING_WIDTH)), ("out", (hub_y[1] - BEARING_WIDTH, hub_y[1] + 1))):
        cut(lever, cutter(f"bearing_{side}", extrude_xz(circle_outline(centre, BEARING_DIAMETER / 2, 48), span)))
    return [lever]


def add_hook(target: bpy.types.Object, at: tuple[float, float], face: float) -> None:
    """A rubber band hook: a peg with a head, standing out of the part's face at sheet y `face`."""
    join(target, mesh_object("_hook", extrude_xz(circle_outline(at, 1.5, 24), (face - 0.5, face + HOOK_LENGTH))))
    join(target, mesh_object("_hook_head", extrude_xz(circle_outline(at, 2.5, 24), (face + HOOK_LENGTH - 1, face + HOOK_LENGTH))))


def build_pinions() -> list[bpy.types.Object]:
    """
    The pinions with their freewheels: each pinion turns freely on its rod and carries a drum with
    saw teeth inside and a floor of DRUM_FLOOR that joins it to the gear; a hub locked on the rod by
    a nylon insert nut in its blind hex pocket carries
    the staggered pawls. The feed pinion's drum opens towards the base, the field pinion's outward.
    The feed pinion's drum has a saddle where the lever's locking arc holds it after its teeth ran out;
    the saddle sits SADDLE_OFFSET further on, because the teeth find their way back in from that side.
    """
    parts = []
    front = BASE_Y[1]
    for kind, plane, drum_y in (("feed", PLANE_FEED, (front + 0.4, PLANE_FEED[0] - 0.5)),
                                ("field", PLANE_FIELD, (PLANE_FIELD[1] + 0.5, PLANE_FIELD[1] + 0.5 + DRUM_LENGTH))):
        centre = axle(kind)
        facing = direction(centre, pivot())
        pinion = mesh_object(f"pinion_{kind}", extrude_xz(
            gear_outline(centre, PINION_TEETH, GEAR_MODULE, facing + 180 / PINION_TEETH), plane))
        bridge = (drum_y[1] - 0.01, plane[0] + 0.01) if kind == "feed" else (plane[1] - 0.01, drum_y[0] + 0.01)
        join(pinion, mesh_object("_bridge", extrude_xz(circle_outline(centre, 8.0, 48), bridge)))
        join(pinion, mesh_object("_drum", extrude_xz(circle_outline(centre, DRUM_RADIUS, 96), drum_y)))
        cut(pinion, axle_hole("pinion_bore", centre, (drum_y[0] - 1, plane[1] + 1) if kind == "feed"
                              else (plane[0] - 1, drum_y[1] + 1), ROD_CLEARANCE + 0.2))
        inside = (drum_y[0] - 1, drum_y[1] - DRUM_FLOOR) if kind == "feed" else (drum_y[0] + DRUM_FLOOR, drum_y[1] + 1)
        cut(pinion, cutter("drum_inside", extrude_xz(ratchet_outline(centre), inside)))
        if kind == "feed":
            saddle = polar(centre, GEAR_MODULE * (SECTOR_TEETH + PINION_TEETH) / 2,
                           facing + FEED_PINION_STOP + SADDLE_OFFSET)
            cut(pinion, cutter("saddle", extrude_xz(circle_outline(saddle, LOCK_RADIUS + LOCK_CLEARANCE, 192),
                                                    (LOCK_PLANE[0] - 0.3, drum_y[1] + 0.01))))
        hub_y = (inside[0] + 1.2, inside[1] - 0.2) if kind == "feed" else (inside[0] + 0.2, inside[1] - 1.2)
        hub = mesh_object(f"freewheel_{kind}", extrude_xz(circle_outline(centre, PAWL_ROOT_RADIUS + 0.4, 48), hub_y))
        for root_angle in pawl_roots():
            join(hub, mesh_object("_pawl", extrude_xz(pawl_outline(centre, root_angle), hub_y)))
        cut(hub, axle_hole("freewheel_bore", centre, (hub_y[0] - 1, hub_y[1] + 1), ROD_CLEARANCE))
        pocket = (hub_y[0] - 1, hub_y[0] + NYLOCK_DEPTH) if kind == "feed" else (hub_y[1] - NYLOCK_DEPTH, hub_y[1] + 1)
        cut(hub, cutter("freewheel_nut", extrude_xz(hex_outline(centre, NUT_POCKET), pocket)))
        parts += [pinion, hub]
    return parts


def build_axle_parts() -> list[bpy.types.Object]:
    """
    What locates the parts along the rods and holds the field wheel still on the return:
    - a TPU brake washer on the field rod, pressed against the front boss around the bearing seat
      by a nylon insert nut (DIN 985) right behind it, whose prevailing torque keeps the turning rod
      from unscrewing it; its drag does not pass through the freewheeling pinion and
      is larger than the pawls' drag on the return; the feed wheel needs none, because the stack
      presses the bottom card onto it;
    - the field rod's spacer tube from the brake nut to the field pinion, which sits between it and
      the freewheel hub with a little play;
    - the pivot's spacer tube between the lever's two inner bearing races.
    """
    front = BASE_Y[1]
    centre = axle("field")
    washer = mesh_object("brake_field", extrude_xz(circle_outline(centre, BRAKE_DIAMETER / 2, 64),
                                                   (front, front + BRAKE_THICKNESS)), "tpu")
    cut(washer, axle_hole("brake_bore", centre, (front - 1, front + BRAKE_THICKNESS + 1), 2.9))
    parts = [washer]
    tube = mesh_object("spacer_field", extrude_xz(circle_outline(centre, SPACER_DIAMETER / 2, 48),
                                                  (front + BRAKE_THICKNESS + BRAKE_NUT_THICKNESS + 0.2,
                                                   PLANE_FIELD[0] - 0.3)))
    cut(tube, axle_hole("spacer_bore", centre, (front, PLANE_FIELD[0]), ROD_CLEARANCE))
    centre = pivot()
    pivot_tube = mesh_object("spacer_pivot", extrude_xz(circle_outline(centre, INNER_RACE_DIAMETER / 2, 48),
                                                        (LOCK_PLANE[0] + BEARING_WIDTH, PLANE_ARM[1] - BEARING_WIDTH)))
    cut(pivot_tube, axle_hole("pivot_spacer_bore", centre, (LOCK_PLANE[0], PLANE_ARM[1]), ROD_CLEARANCE))
    return parts + [tube, pivot_tube]


def build_bracket() -> list[bpy.types.Object]:
    """
    The bracket in front of the base, screwed to the front wall with three M3 screws whose heads
    sink into it: it holds the pivot screw's nut, a ring that bears only on the lever's inner
    bearing race, the bar whose face is the lever's rest stop, and a beam over the sectors to the
    rubber band's anchor. Printed with its back on the bed.
    """
    centre = pivot()
    front = BASE_Y[1]
    plate_y = (front, front + BRACKET_THICKNESS)
    rest = LEVER_REST_ANGLE
    half = LEVER_ARM_WIDTH / 2
    near = polar(polar(centre, STOP_RADII[0], rest), half, rest - 90)
    far = polar(polar(centre, STOP_RADII[1], rest), half, rest - 90)
    stop = [near, polar(near, STOP_DEPTH, rest - 90), polar(far, STOP_DEPTH, rest - 90), far]
    top = max(point[1] for point in stop)
    bracket = mesh_object("bracket", extrude_xz([(BRACKET_X[0], 0.0), (BRACKET_X[1], 0.0), (BRACKET_X[1], top),
                                                 (BRACKET_X[0], top)], plate_y))
    join(bracket, mesh_object("_stop", extrude_xz(stop, (plate_y[1] - 0.1, PLANE_ARM[1]))))
    beam_start = min(stop[1][0], stop[2][0])
    beam = [(beam_start, BEAM_Z[0]), (BAND_ANCHOR[0] + 3, BEAM_Z[0]), (BAND_ANCHOR[0] + 3, BEAM_Z[1]), (beam_start, BEAM_Z[1])]
    join(bracket, mesh_object("_beam", extrude_xz(beam, (plate_y[0], PLANE_ARM[1]))))
    add_hook(bracket, BAND_ANCHOR, PLANE_ARM[1])
    join(bracket, mesh_object("_race_ring", extrude_xz(circle_outline(centre, INNER_RACE_DIAMETER / 2, 32),
                                                       (plate_y[1] - 0.1, LOCK_PLANE[0]))))
    cut(bracket, axle_hole("pivot_screw", centre, (plate_y[0] - 1, LOCK_PLANE[0] + 1), ROD_CLEARANCE))
    cut(bracket, cutter("pivot_nut", extrude_xz(hex_outline(centre, NUT_POCKET), (plate_y[0] - 1, plate_y[0] + NUT_DEPTH))))
    for index, (x, z) in enumerate(BRACKET_SCREWS):
        cut(bracket, axle_hole(f"bracket_screw_{index}", (x, z), (plate_y[0] - 1, plate_y[1] + 1), ROD_CLEARANCE))
        cut(bracket, axle_hole(f"bracket_head_{index}", (x, z), (plate_y[1] - SCREW_HEAD[1], plate_y[1] + 1), SCREW_HEAD[0]))
    return [bracket]


def pose_drive(press: float) -> None:
    """
    Shows the drive with the lever pressed by `press` degrees: the lever turns, the field pinion
    turns with its sector all the way and the feed pinion only up to FEED_PINION_STOP. The first
    call moves each turning part's mesh so its origin lies on its axis; after that only the
    objects' rotations change. Wheels, freewheels and nuts are not shown turning.
    """
    centre = pivot()
    ratio = SECTOR_TEETH / PINION_TEETH
    turns = {"lever": (centre, press), "pinion_field": (axle("field"), -press * ratio),
             "pinion_feed": (axle("feed"), -min(press * ratio, FEED_PINION_STOP))}
    for name, (origin, degrees) in turns.items():
        part = bpy.data.objects.get(name)
        if part is None:
            continue
        if tuple(part.location) == (0.0, 0.0, 0.0):
            part.data.transform(mathutils.Matrix.Translation((-origin[0], 0.0, -origin[1])))
            part.location = (origin[0], 0.0, origin[1])
        part.rotation_euler = (0.0, -math.radians(degrees), 0.0)


def feed_contact(path: str = "") -> tuple[float, float]:
    """
    Measures the feed sector against its pinion by stepping the lever 0.5° at a time and pushing
    the pinion on while the two overlap: returns how far the pinion turned and the lever angle of
    the last contact, the figures FEED_PINION_STOP and FEED_LOCK_FROM are set from. Slow (minutes).
    """
    lever, pinion = bpy.data.objects["lever"], bpy.data.objects["pinion_feed"]
    angle, last = 0.0, 0.0
    for step in range(int(field_lever_turn() * 2) + 1):
        pose_drive(step / 2)
        pinion.rotation_euler = (0.0, math.radians(angle), 0.0)
        bpy.context.view_layer.update()
        while overlap_volume(lever, pinion) > 0.005 and angle < 400:
            angle += 0.5
            pinion.rotation_euler = (0.0, math.radians(angle), 0.0)
            bpy.context.view_layer.update()
            last = step / 2
    return angle, last


def overlap_volume(first: bpy.types.Object, second: bpy.types.Object) -> float:
    """The volume two posed parts share, for clearance checks."""
    probe = first.copy()
    probe.data = first.data.copy()
    bpy.context.scene.collection.objects.link(probe)
    modifier = probe.modifiers.new("probe", "BOOLEAN")
    modifier.operation = "INTERSECT"
    modifier.solver = "EXACT"
    modifier.object = second
    bpy.context.view_layer.update()
    with bpy.context.temp_override(object=probe, active_object=probe):
        bpy.ops.object.modifier_apply(modifier=modifier.name)
    mesh = bmesh.new()
    mesh.from_mesh(probe.data)
    volume = mesh.calc_volume()
    mesh.free()
    data = probe.data
    bpy.data.objects.remove(probe, do_unlink=True)
    bpy.data.meshes.remove(data)
    return volume


def camera_point() -> tuple[float, float]:
    """Where the phone's lens looks down from: above the middle of the field and the markers together."""
    slot = SHEET["slot"]
    xs = [slot["x"], slot["x"] + slot["width"]] + [marker["rect"]["x"] + offset for marker in SHEET["markers"]
                                                    for offset in (0, marker["rect"]["width"])]
    return (min(xs) + max(xs)) / 2, slot["y"] + slot["height"] / 2


def hood_top() -> float:
    """
    The height of the hood's top face: the insert's floor lies on it, the phone's camera bar sinks
    into the floor's recess, and the lens at the bar's face ends up CAMERA_HEIGHT above the deck.
    """
    return DECK_TOP + CAMERA_HEIGHT - PHONE_FLOOR + PHONE["bar_depth"]


def hood_base_additions(base: bpy.types.Object) -> None:
    """Bosses inside the base's back wall for the hood posts' screws."""
    screw_bosses(base, tuple(((x[0] + x[1]) / 2, z) for x in POST_X for z in POST_SCREWS_Z), BASE_Y[0], 1)


def build_hood() -> list[bpy.types.Object]:
    """
    The light hood with the phone's stand, printed in one piece with the top plate on the bed: the
    body in white PETG, which keeps the light in, and the lips in translucent PETG (`hood_lips`, a
    second part of the same print). Its top plate carries the phone at CAMERA_HEIGHT above the deck,
    with an opening under the lens; two posts behind the base hold it and are screwed to the base's
    back wall (where they reach into the hood, they stop below the light channel). The walls end
    HOOD_CLEARANCE above the deck, outside the camera's view of the markers and the field. Inside
    along the top runs the light channel: the COB strip is glued to the walls' inner faces with its
    LEDs facing inward, behind the translucent lip, so its light spreads through the hood from all
    four sides and never shines straight onto a card. The strip's cable leaves through a notch next
    to the right post, and clips on that post's back face lead it and the phone's charging cable
    down to the table.
    """
    top = hood_top()
    plate = (top - HOOD_PLATE, top)
    bottom = DECK_TOP + HOOD_CLEARANCE
    hood = mesh_object("hood", box(HOOD_X, HOOD_Y, plate))
    walls = [((HOOD_X[0], HOOD_X[0] + HOOD_WALL), HOOD_Y), ((HOOD_X[1] - HOOD_WALL, HOOD_X[1]), HOOD_Y),
             (HOOD_X, (HOOD_Y[0], HOOD_Y[0] + HOOD_WALL)), (HOOD_X, (HOOD_Y[1] - HOOD_WALL, HOOD_Y[1]))]
    for index, (x, y) in enumerate(walls):
        join(hood, mesh_object(f"_wall_{index}", box(x, y, (bottom, plate[0] + 0.1))))
    inset = HOOD_WALL + LIGHT_CHANNEL
    lip = (plate[0] - LIGHT_LIP_HEIGHT, plate[0])
    lips = [((HOOD_X[0] + inset, HOOD_X[0] + inset + LIGHT_LIP), (HOOD_Y[0] + inset, HOOD_Y[1] - inset)),
            ((HOOD_X[1] - inset - LIGHT_LIP, HOOD_X[1] - inset), (HOOD_Y[0] + inset, HOOD_Y[1] - inset)),
            ((HOOD_X[0] + inset, HOOD_X[1] - inset), (HOOD_Y[0] + inset, HOOD_Y[0] + inset + LIGHT_LIP)),
            ((HOOD_X[0] + inset, HOOD_X[1] - inset), (HOOD_Y[1] - inset - LIGHT_LIP, HOOD_Y[1] - inset))]
    lips_part = mesh_object("hood_lips", box(*lips[0], lip), "translucent")
    for index, (x, y) in enumerate(lips[1:]):
        join(lips_part, mesh_object(f"_lip_{index}", box(x, y, lip)))
    for index, x in enumerate(POST_X):
        join(hood, mesh_object(f"_post_{index}", box(x, POST_Y, (0.0, plate[1]))))
        inside = (max(x[0], HOOD_X[0] + HOOD_WALL), min(x[1], HOOD_X[1] - HOOD_WALL))
        cut(hood, cutter(f"post_channel_{index}", box(inside, (HOOD_Y[0] + HOOD_WALL, POST_Y[1] + 1),
                                                      (lip[0] - 1, plate[0]))))
        for z in POST_SCREWS_Z:
            centre = ((x[0] + x[1]) / 2, z)
            cut(hood, axle_hole(f"post_screw_{index}", centre, (POST_Y[0] - 1, POST_Y[1] + 1), ROD_CLEARANCE))
            cut(hood, axle_hole(f"post_head_{index}", centre, (POST_Y[0] - 1, POST_Y[0] + SCREW_HEAD[1]), SCREW_HEAD[0]))
    lens = camera_point()
    cut(hood, cutter("lens_opening", box((lens[0] - LENS_OPENING[0] / 2, lens[0] + LENS_OPENING[0] / 2),
                                          (lens[1] - LENS_OPENING[1] / 2, lens[1] + LENS_OPENING[1] / 2),
                                          (plate[0] - 1, plate[1] + 1))))
    cable = (POST_X[1][0] - 10, POST_X[1][0] - 2)
    cut(hood, cutter("cable", box(cable, (HOOD_Y[0] - 1, HOOD_Y[0] + HOOD_WALL + 1),
                                  (plate[0] - LIGHT_LIP_HEIGHT, plate[0] - LIGHT_LIP_HEIGHT + 5))))
    for index, (x, y) in enumerate(insert_pins()):
        cut(hood, cutter(f"insert_dowel_{index}", cylinder(x, y, (plate[0] - 1, plate[1] + 1), PIN_HOLE_DIAMETER)))
    for column, x in enumerate(CLIP_COLUMNS_X):
        for z in CLIP_HEIGHTS[column]:
            clear_of_screws(x, z)
            cable_clip(hood, (x, POST_Y[0]), z)
    return [hood, lips_part]


def clear_of_screws(x: float, z: float) -> None:
    """Refuses a cable clip at (x, z) that would cover the head of a hood post's screw, which has to stay reachable."""
    half = (CLIP_DIAMETER + 2 * CLIP_WALL) / 2
    head = SCREW_HEAD[0] / 2 + 1
    for post in POST_X:
        screw_x = (post[0] + post[1]) / 2
        for screw_z in POST_SCREWS_Z:
            if abs(x - screw_x) < half + head and z - CLIP_HEIGHT / 2 < screw_z + head:
                raise ValueError(f"the cable clip at {(x, z)} covers the post screw at {(screw_x, screw_z)}")


def cable_clip(hood: bpy.types.Object, at: tuple[float, float], z: float) -> None:
    """
    Adds a cable clip to the back face of a hood post (sheet x, the face's y) at height z: a block
    CLIP_HEIGHT tall with a 45° ramp on top back to the post, which carries it in the upside-down
    print, and through both an upright bore of CLIP_DIAMETER with a straight slot CLIP_OPENING
    wide, open away from the post, that a cable presses in through.
    """
    depth = CLIP_DIAMETER + 2 * CLIP_WALL
    face, half = at[1], depth / 2
    x = (at[0] - half, at[0] + half)
    bottom, top = z - CLIP_HEIGHT / 2, z + CLIP_HEIGHT / 2
    join(hood, mesh_object("_clip", box(x, (face - depth, face + 0.5), (bottom, top))))
    ramp = [(face + 0.5, top - 0.1), (face - depth, top - 0.1), (face + 0.5, top + depth + 0.5)]
    join(hood, mesh_object("_clip_ramp", extrude_yz(ramp, x)))
    centre = (at[0], face - CLIP_WALL - CLIP_DIAMETER / 2)
    cut(hood, cutter("clip_bore", cylinder(centre[0], centre[1], (bottom - 1, top + depth + 1), CLIP_DIAMETER)))
    cut(hood, cutter("clip_slot", box((centre[0] - CLIP_OPENING / 2, centre[0] + CLIP_OPENING / 2),
                                      (face - depth - 1, centre[1]), (bottom - 1, top + depth + 1))))


def phone_footprint() -> tuple[tuple[float, float], tuple[float, float]]:
    """
    Where the phone lies, in sheet x and y: screen up, long side along y with its camera end
    towards the front, the lens over `camera_point()`. PHONE's lens offsets are measured on the
    phone's back with its camera end up: from that end, and from the left edge, which faces -x
    once the phone lies screen up with its camera end towards the front.
    """
    lens = camera_point()
    x = (lens[0] - PHONE["lens_from_left_seen_from_back"], lens[0] - PHONE["lens_from_left_seen_from_back"] + PHONE["width"])
    y = (lens[1] + PHONE["lens_from_top"] - PHONE["length"], lens[1] + PHONE["lens_from_top"])
    return x, y


def insert_pins() -> list[tuple[float, float]]:
    """
    Where two loose 3 mm dowels locate the phone insert in the hood's top plate: near the insert's
    back corners, inside both the insert and the hood's plate, clear of the lens opening and the
    light lips. Fails for a phone whose insert cannot place them so.
    """
    (x, y) = phone_footprint()
    lens = camera_point()
    inner_x = (HOOD_X[0] + HOOD_WALL + LIGHT_CHANNEL + LIGHT_LIP + 3, HOOD_X[1] - HOOD_WALL - LIGHT_CHANNEL - LIGHT_LIP - 3)
    inner_y = (HOOD_Y[0] + HOOD_WALL + LIGHT_CHANNEL + LIGHT_LIP + 3, HOOD_Y[1] - HOOD_WALL - LIGHT_CHANNEL - LIGHT_LIP - 3)
    back = max(y[0] + 6, inner_y[0])
    pins = [(max(x[0] + 6, inner_x[0]), back), (min(x[1] - 6, inner_x[1]), back)]
    for px, py in pins:
        inside = x[0] + 3 < px < x[1] - 3 and y[0] + 3 < py < lens[1] - LENS_OPENING[1] / 2 - 3
        if not inside or not (inner_x[0] <= px <= inner_x[1] and inner_y[0] <= py <= inner_y[1]):
            raise ValueError(f"no room for the insert's dowel at {(px, py)}")
    return pins


def build_phone_insert() -> list[bpy.types.Object]:
    """
    The phone insert for PHONE (a Pixel 7 as set up): a tray the phone lies in screen up, with a
    recess for its camera bar so it lies flat, a window under the lens, an opening in the rim at the
    phone's far end for the charging cable's plug, and blind holes for the two
    dowels into the hood. Printed with its bottom on the bed. Another phone needs only its own
    PHONE figures (`insert_pins` refuses ones it cannot locate).
    """
    top = hood_top()
    (x, y) = phone_footprint()
    clearance, rim = PHONE_CLEARANCE, PHONE_RIM
    outer_x, outer_y = (x[0] - clearance - rim, x[1] + clearance + rim), (y[0] - clearance - rim, y[1] + clearance + rim)
    floor = (top, top + PHONE_FLOOR)
    insert = mesh_object(f"insert_{PHONE['name']}", box(outer_x, outer_y, (top, floor[1] + PHONE_RIM_HEIGHT)))
    cut(insert, cutter("phone_pocket", box((x[0] - clearance, x[1] + clearance), (y[0] - clearance, y[1] + clearance),
                                           (floor[1], floor[1] + PHONE_RIM_HEIGHT + 1))))
    bar = (y[1] - PHONE["bar_from_top"] - PHONE["bar_length"], y[1] - PHONE["bar_from_top"])
    cut(insert, cutter("camera_bar", box((x[0] - clearance, x[1] + clearance), (bar[0] - 0.5, bar[1] + 0.5),
                                         (floor[1] - PHONE["bar_depth"] - 0.3, floor[1] + 1))))
    lens = camera_point()
    cut(insert, cutter("lens_window", cylinder(lens[0], lens[1], (top - 1, floor[1] + 1), PHONE["lens_window"])))
    middle = (x[0] + x[1]) / 2
    cut(insert, cutter("charging_port", box((middle - CHARGER_OPENING / 2, middle + CHARGER_OPENING / 2),
                                            (outer_y[0] - 1, y[0] + 1), (floor[1], floor[1] + PHONE_RIM_HEIGHT + 1))))
    for index, (px, py) in enumerate(insert_pins()):
        cut(insert, cutter(f"insert_dowel_{index}", cylinder(px, py, (top - 1, top + DOWEL_DEPTH), PIN_HOLE_DIAMETER)))
    return [insert]


def render_phone_view(path: str, height: float = CAMERA_HEIGHT, card: tuple[float, float, float] | None = None,
                      stack: bool = False) -> None:
    """
    Renders what a phone camera would see from above the middle of the field and the markers
    (about 74° wide, 16:9), flat-shaded in the filament colours, optionally with a test card
    centred in the field (dark frame, light panel; `card` is its width, length and shift along x)
    and with the shaft filled to the top (`stack`). The image lets the backend's sheet detection
    check the deck.
    """
    slot = SHEET["slot"]
    centre = (slot["x"] + slot["width"] / 2, slot["y"] + slot["height"] / 2)
    lens = camera_point()
    cards = []
    if card is not None:
        width, length, shift = card
        left, top = centre[0] - width / 2 + shift, centre[1] - length / 2
        cards.append(mesh_object("_test_card", box((left, left + width), (top, top + length), (DECK_TOP, DECK_TOP + 0.3)), "black"))
        cards.append(mesh_object("_test_panel", box((left + 5, left + width - 5), (top + 10, top + 45), (DECK_TOP, DECK_TOP + 0.6))))
    if stack:
        low, high = lane("sleeved")
        cards.append(mesh_object("_test_stack", box((SHAFT_X[0] + SHAFT_WALL, GATE_X[0]), (low, high),
                                                    (DECK_TOP, DECK_TOP + SHAFT_HEIGHT))))
    camera_data = bpy.data.cameras.new("_phone")
    camera_data.angle = math.radians(74)
    camera_data.clip_end = 2000
    camera = bpy.data.objects.new("_phone", camera_data)
    bpy.context.scene.collection.objects.link(camera)
    camera.location = (lens[0], -lens[1], DECK_TOP + height)
    camera.rotation_euler = (0.0, 0.0, math.radians(90))
    scene = bpy.context.scene
    shading = scene.display.shading
    previous = (scene.camera, scene.render.engine, scene.render.resolution_x, scene.render.resolution_y,
                scene.render.filepath, shading.light, shading.color_type)
    scene.camera = camera
    scene.render.engine = "BLENDER_WORKBENCH"
    shading.light, shading.color_type = "FLAT", "MATERIAL"
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    (scene.camera, scene.render.engine, scene.render.resolution_x, scene.render.resolution_y, scene.render.filepath,
     shading.light, shading.color_type) = previous
    bpy.data.objects.remove(camera, do_unlink=True)
    bpy.data.cameras.remove(camera_data)
    for card in cards:
        bpy.data.objects.remove(card, do_unlink=True)


PRINT_GROUPS = {
    "base": (("base", "base_white", "base_black"), (180.0, 0.0, 0.0)),
    "hood": (("hood", "hood_lips"), (180.0, 0.0, 0.0)),
}
PRINT_TURNS = {
    "shaft": (180.0, 0.0, 0.0), "guide_unsleeved_low": (180.0, 0.0, 0.0), "guide_unsleeved_high": (180.0, 0.0, 0.0),
    "guide_sleeved_low": (180.0, 0.0, 0.0), "guide_sleeved_high": (180.0, 0.0, 0.0),
    "gate_unsleeved": (0.0, 90.0, 0.0), "gate_sleeved": (0.0, 90.0, 0.0), "back_plate_unsleeved": (180.0, 0.0, 0.0),
    "lever": (-90.0, 0.0, 0.0), "bracket": (-90.0, 0.0, 0.0), "pinion_feed": (90.0, 0.0, 0.0),
    "pinion_field": (-90.0, 0.0, 0.0), "freewheel_feed": (90.0, 0.0, 0.0), "freewheel_field": (-90.0, 0.0, 0.0),
    "spacer_field": (90.0, 0.0, 0.0), "spacer_pivot": (90.0, 0.0, 0.0), "brake_field": (90.0, 0.0, 0.0),
}
PRINT_DUPLICATES = ("hub_feed_1", "hub_field_1")
NOT_PRINTED = ("o_ring",)


def printable_mesh(part: bpy.types.Object, turn: tuple[float, float, float]) -> bpy.types.Mesh:
    """A copy of the part's mesh in world space, turned (degrees about x, y, z) into its printing position."""
    data = part.data.copy()
    data.transform(part.matrix_world)
    data.transform(mathutils.Euler([math.radians(angle) for angle in turn]).to_matrix().to_4x4())
    return data


def settle(meshes: list[bpy.types.Mesh]) -> None:
    """Moves meshes together so they stand on z 0, centred on the origin, as a slicer expects them."""
    points = [vertex.co for data in meshes for vertex in data.vertices]
    low = mathutils.Vector((min(p.x for p in points), min(p.y for p in points), min(p.z for p in points)))
    high = mathutils.Vector((max(p.x for p in points), max(p.y for p in points), max(p.z for p in points)))
    shift = mathutils.Matrix.Translation((-(low.x + high.x) / 2, -(low.y + high.y) / 2, -low.z))
    for data in meshes:
        data.transform(shift)


def triangles(data: bpy.types.Mesh) -> list[tuple[tuple[float, float, float], ...]]:
    """
    The mesh's triangles as rounded corner points, in a fixed order (each starting at its smallest
    corner, keeping the winding, then sorted), so the same geometry always writes the same file.
    Slivers whose corners round onto each other are left out, so the written mesh stays closed.
    """
    mesh = bmesh.new()
    mesh.from_mesh(data)
    bmesh.ops.triangulate(mesh, faces=list(mesh.faces))
    result = []
    for face in mesh.faces:
        corners = [tuple(round(value, 4) + 0.0 for value in vertex.co) for vertex in face.verts]
        if len(set(corners)) < 3:
            continue
        start = corners.index(min(corners))
        result.append(tuple(corners[start:] + corners[:start]))
    mesh.free()
    return sorted(result)


def write_stl(path: Path, data: bpy.types.Mesh) -> None:
    """Writes a mesh as binary STL in millimetres."""
    faces = triangles(data)
    with path.open("wb") as file:
        file.write(b"pandaemonium card feeder".ljust(80, b" "))
        file.write(struct.pack("<I", len(faces)))
        for a, b, c in faces:
            normal = (mathutils.Vector(b) - mathutils.Vector(a)).cross(mathutils.Vector(c) - mathutils.Vector(a)).normalized()
            file.write(struct.pack("<3f", *normal))
            for corner in (a, b, c):
                file.write(struct.pack("<3f", *corner))
            file.write(b"\0\0")


def write_3mf(path: Path, parts: list[tuple[str, bpy.types.Mesh, str]]) -> None:
    """
    Writes one 3MF object made of several parts, each with its filament colour, so a slicer loads
    them as one multi-colour print and only the filaments have to be assigned.
    """
    colours = sorted({colour for _, _, colour in parts})

    def hex_colour(colour: str) -> str:
        """The filament's display colour as sRGB hex, as slicers show it."""
        return "#" + "".join(f"{round(channel ** (1 / 2.2) * 255):02X}" for channel in FILAMENTS[colour]["colour"][:3])

    resources = ['<basematerials id="1">'] + [f'<base name="{colour}" displaycolor="{hex_colour(colour)}"/>' for colour in colours]
    resources.append("</basematerials>")
    components = []
    for index, (name, data, colour) in enumerate(parts, start=2):
        faces = triangles(data)
        points = sorted({corner for face in faces for corner in face})
        number = {point: position for position, point in enumerate(points)}
        vertices = "".join(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in points)
        triangle_list = "".join(f'<triangle v1="{number[a]}" v2="{number[b]}" v3="{number[c]}"/>' for a, b, c in faces)
        resources.append(f'<object id="{index}" name="{name}" type="model" pid="1" pindex="{colours.index(colour)}">'
                         f"<mesh><vertices>{vertices}</vertices><triangles>{triangle_list}</triangles></mesh></object>")
        components.append(f'<component objectid="{index}"/>')
    assembly = len(parts) + 2
    resources.append(f'<object id="{assembly}" name="{path.stem}" type="model"><components>{"".join(components)}</components></object>')
    model = ('<?xml version="1.0" encoding="UTF-8"?>'
             '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
             f'<resources>{"".join(resources)}</resources><build><item objectid="{assembly}"/></build></model>')
    content_types = ('<?xml version="1.0" encoding="UTF-8"?>'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
    relations = ('<?xml version="1.0" encoding="UTF-8"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
                 'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in (("[Content_Types].xml", content_types), ("_rels/.rels", relations), ("3D/3dmodel.model", model)):
            archive.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), text, zipfile.ZIP_DEFLATED)


def export_parts(folder: Path, turns: dict[str, tuple[float, float, float]] | None = None,
                 not_printed: tuple[str, ...] = NOT_PRINTED, duplicates: tuple[str, ...] = PRINT_DUPLICATES) -> list[Path]:
    """
    Writes every printed part in its printing position: the multi-colour base and hood as 3MF,
    everything else as binary STL (one file for each kind of part; the README lists how many).
    `turns` adds printing positions to PRINT_TURNS; parts whose names start with an entry of
    `not_printed` (bought parts shown in the scene) and the further copies named in `duplicates`
    are left out.
    """
    turns = {**PRINT_TURNS, **(turns or {})}
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    grouped = {name for names, _ in PRINT_GROUPS.values() for name in names}
    for group, (names, turn) in PRINT_GROUPS.items():
        meshes = [printable_mesh(bpy.data.objects[name], turn) for name in names]
        settle(meshes)
        path = folder / f"{group}.3mf"
        write_3mf(path, [(name, data, bpy.data.objects[name].data.materials[0].name.removeprefix("filament_"))
                         for name, data in zip(names, meshes)])
        written.append(path)
        for data in meshes:
            bpy.data.meshes.remove(data)
    for part in bpy.data.objects:
        if (part.type != "MESH" or part.name in grouped or part.name in duplicates
                or part.name.startswith(("_", *not_printed))):
            continue
        lying = part.name.startswith("hub")
        data = printable_mesh(part, turns.get(part.name, (90.0, 0.0, 0.0) if lying else (0.0, 0.0, 0.0)))
        settle([data])
        path = folder / f"{part.name.removesuffix('_0')}.stl"
        write_stl(path, data)
        bpy.data.meshes.remove(data)
        written.append(path)
    return written


def clear_scene() -> None:
    for item in list(bpy.data.objects):
        bpy.data.objects.remove(item, do_unlink=True)
    for blocks in (bpy.data.meshes, bpy.data.cameras):
        for block in [block for block in blocks if block.users == 0]:
            blocks.remove(block)


def setup_units() -> None:
    settings = bpy.context.scene.unit_settings
    settings.system = "METRIC"
    settings.scale_length = 0.001
    settings.length_unit = "MILLIMETERS"


FEEDER_BASE_ADDITIONS = (pin_holes, drawer_rails, drive_base_additions, hood_base_additions)


def build_shared() -> dict[str, list[bpy.types.Object]]:
    """
    The parts the lever feeder and the sorter share, at the lever feeder's deck height: everything
    on the deck (shaft, back plate, gates, guides), the wheels, the hood and the phone insert.
    """
    parts = {"shaft": build_shaft(), "back_plate": build_back_plate()}
    for mode in GATE_GAPS:
        parts[f"gate_{mode}"] = build_gate(mode)
        parts[f"guides_{mode}"] = build_guides(mode)
    parts.update({"wheels": build_wheels(), "hood": build_hood(), "insert": build_phone_insert()})
    return parts


def lift(parts: list[bpy.types.Object], height: float) -> None:
    """
    Moves parts up by `height` millimetres, baked into their meshes so exports and booleans see it.
    Everything that works in feeder coordinates (DECK_TOP, `axle`, `hood_top`, `camera_point`,
    `render_phone_view`, the clearance checks) does not follow, so it runs on the parts before they
    are lifted, and lifting comes last.
    """
    shift = mathutils.Matrix.Translation((0.0, 0.0, height))
    for part in parts:
        part.data.transform(shift)
        part.data.update()


def build() -> dict[str, list[bpy.types.Object]]:
    """Builds every part of the lever feeder into a fresh scene and returns them by part."""
    clear_scene()
    setup_units()
    parts = {"base": build_base(additions=FEEDER_BASE_ADDITIONS), "drawer": build_drawer(), **build_shared()}
    parts.update({"pinions": build_pinions(), "lever": build_lever(), "bracket": build_bracket(),
                  "axle_parts": build_axle_parts()})
    return parts


if __name__ == "__main__":
    build()
    export_parts(HERE / "print")
