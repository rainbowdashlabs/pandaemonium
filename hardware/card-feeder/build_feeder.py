"""
Builds the card feeder's printable parts in Blender from parameters, in millimetres.

Coordinates follow the scan sheet: x to the right, y downward on the sheet (Blender's Y is -y),
z up from the table. The deck's top surface carries the markers and colour patches of the app's
feeder template (read from sheet.json) at the height the cards lie, all to the right of the
shaft so the stack never hides them; `python -m cli feeder-sheet` in backend/src prints
sheet.json anew. Run it inside Blender (`blender -b -P build_feeder.py`, or exec through the MCP).
"""

import json
import math
from pathlib import Path

import bmesh
import bpy

HERE = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
SHEET = json.loads((HERE / "sheet.json").read_text())

DECK_TOP = 25.0
DECK_PLATE = 2.5
WALL = 2.4
INLAY_DEPTH = 0.6
CELL_OVERLAP = 0.02

BASE_X = (-2.0, 214.0)
BASE_Y = (36.0, 212.0)
OUTPUT_EDGE_X = 143.0
OUTPUT_Y = (74.0, 174.0)

WHEEL_DIAMETER = 24.0
WHEEL_RISE = 0.3
FEED_WHEEL_X = 62.0
FEED_WHEEL_Y = (100.0, 148.0)
FEED_WHEEL_WIDTH = 6.0
FIELD_WHEEL_X = 122.0
FIELD_WHEEL_Y = (82.0, 166.0)
FIELD_WHEEL_WIDTH = 3.5

TRACK_CENTRE_Y = 124.0
SLEEVED_LANE = 92.0
UNSLEEVED_LANE = 89.0
SHAFT_X = (-2.0, 73.0)
SHAFT_WALL = 4.0
SHAFT_HEIGHT = 60.0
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
GUIDE_PINS_X = (90.0, 110.0)
DRAWER_X = (143.2, 218.0)
DRAWER_WALL = 1.6
DRAWER_CLEARANCE = 0.3
FIT = 0.2
WHEEL_SLOT_CLEARANCE = 0.5
FIELD_SLOT_CLEARANCE = 0.25

COLOURS = {"white": (0.92, 0.92, 0.9, 1.0), "black": (0.02, 0.02, 0.02, 1.0), "grey": (0.18, 0.18, 0.18, 1.0)}


def material(colour: str) -> bpy.types.Material:
    """The flat material of one filament colour, made once and kept at the current colour."""
    made = bpy.data.materials.get(f"filament_{colour}") or bpy.data.materials.new(f"filament_{colour}")
    shader = next(node for node in made.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = COLOURS[colour]
    shader.inputs["Roughness"].default_value = 0.9
    made.diffuse_color = COLOURS[colour]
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


def cells_solid(name: str, cells: list[tuple[float, float, float]], top: float, depth: float,
                colour: str) -> bpy.types.Object:
    """
    Square cells (sheet x, sheet y, size) as one solid from `top - depth` to `top`. Each cell is a
    hair (CELL_OVERLAP) larger and all are united, so cells meeting only at a corner join through a
    small overlap instead of a pinched edge, and the deck cut around them stays manifold too.
    """
    mesh = bmesh.new()
    for x, y, size in cells:
        cell = box((x - CELL_OVERLAP, x + size + CELL_OVERLAP), (y - CELL_OVERLAP, y + size + CELL_OVERLAP),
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


def patch(name: str) -> tuple[float, float, float]:
    rect = SHEET[name]
    return rect["x"], rect["y"], rect["width"]


def wheel_slots() -> list[bmesh.types.BMesh]:
    """
    Openings in the deck where the wheels' tyres reach through to the cards. The feed wheel
    stays clear of the gate (its tyre is below the deck from x 64.7 on); the narrow field wheels run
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


def build_base() -> list[bpy.types.Object]:
    """
    The base: an open box whose top plate is the deck, printed upside down so the markers and
    patches lie on the build plate. The output bay is open to the right for the drawer.
    """
    base = mesh_object("base", box(BASE_X, BASE_Y, (0.0, DECK_TOP)))
    cut(base, cutter("cavity", box((BASE_X[0] + WALL, BASE_X[1] - WALL), (BASE_Y[0] + WALL, BASE_Y[1] - WALL),
                                   (-1.0, DECK_TOP - DECK_PLATE))))
    cut(base, cutter("output", box((OUTPUT_EDGE_X, BASE_X[1] + 1), OUTPUT_Y, (-1.0, DECK_TOP + 1))))
    for index, slot in enumerate(wheel_slots()):
        cut(base, cutter(f"wheel_slot_{index}", slot))
    black = cells_solid("base_black", marker_cells() + [patch("black")], DECK_TOP, INLAY_DEPTH, "black")
    grey = cells_solid("base_grey", [patch("grey")], DECK_TOP, INLAY_DEPTH, "grey")
    cut(base, black, keep_tool=True)
    cut(base, grey, keep_tool=True)
    base_additions(base)
    cut(base, cutter("drop_chamfer", drop_chamfer()))
    keep_own_material(base)
    return [base, black, grey]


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
    """An upright prism over a convex outline of sheet points, spanning height z."""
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
    the gate insert, which is the shaft's front wall.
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
    add_pins(shaft, [position for position in pin_positions() if position[0] in SHAFT_PINS_X])
    return [shaft]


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
    sleeved stack has against its gate, and the first card rests where the following ones do.
    """
    low, high = lane("sleeved")
    inner = SHAFT_X[0] + SHAFT_WALL
    top = DECK_TOP + SHAFT_HEIGHT
    plate = mesh_object("back_plate_unsleeved", box((inner, inner + BACK_PLATE), (low + FIT, high - FIT), (DECK_TOP + 0.2, top + 2)))
    join(plate, mesh_object("_back_plate_hook", box((SHAFT_X[0] - 1.6 - FIT, inner), (low + FIT, high - FIT), (top + FIT, top + 2))))
    join(plate, mesh_object("_back_plate_lip", box((SHAFT_X[0] - 1.6 - FIT, SHAFT_X[0] - FIT), (low + FIT, high - FIT),
                                                    (top - 8, top + 2))))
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
    below the foot of the deck's bevel, so a card slides off the bevel without catching on it, and
    a handle at the right pulls it out.
    """
    y = (OUTPUT_Y[0] + DRAWER_CLEARANCE, OUTPUT_Y[1] - DRAWER_CLEARANCE)
    top = DECK_TOP - 0.5
    drawer = mesh_object("drawer", box(DRAWER_X, y, (0.0, top)))
    cut(drawer, cutter("drawer_inside", box((DRAWER_X[0] + DRAWER_WALL, DRAWER_X[1] - DRAWER_WALL),
                                            (y[0] + DRAWER_WALL, y[1] - DRAWER_WALL), (DRAWER_WALL, top + 1))))
    cut(drawer, cutter("drawer_back_top", box((DRAWER_X[0] - 1, DRAWER_X[0] + DRAWER_WALL + 0.5), (y[0] - 1, y[1] + 1),
                                              (DECK_TOP - DROP_CHAMFER - 0.5, top + 1))))
    join(drawer, mesh_object("_drawer_handle", box((DRAWER_X[1], DRAWER_X[1] + 4), (TRACK_CENTRE_Y - 12, TRACK_CENTRE_Y + 12),
                                                    (top - 8, top - 2))))
    return [drawer]


def base_additions(base: bpy.types.Object) -> None:
    """Pin holes for the shaft and the guides, and the drawer's side rails with their end stops."""
    for index, (x, y) in enumerate(pin_positions()):
        cut(base, cutter(f"pin_hole_{index}", cylinder(x, y, (DECK_TOP - DECK_PLATE - 1, DECK_TOP + 1), PIN_HOLE_DIAMETER)))
    rail_x = (OUTPUT_EDGE_X - 1.6, BASE_X[1] - WALL)
    for side, rail_y in (("low", (OUTPUT_Y[0] - DRAWER_WALL, OUTPUT_Y[0])), ("high", (OUTPUT_Y[1], OUTPUT_Y[1] + DRAWER_WALL))):
        join(base, mesh_object(f"_drawer_rail_{side}", box(rail_x, rail_y, (0.0, DECK_TOP - DECK_PLATE + 0.1))))
        stop_y = (OUTPUT_Y[0] - 0.1, OUTPUT_Y[0] + 2) if side == "low" else (OUTPUT_Y[1] - 2, OUTPUT_Y[1] + 0.1)
        join(base, mesh_object(f"_drawer_stop_{side}", box((OUTPUT_EDGE_X - 1.6, OUTPUT_EDGE_X), stop_y,
                                                            (0.0, DECK_TOP - DECK_PLATE + 0.1))))


def render_phone_view(path: str, height: float = 135.0, card: tuple[float, float, float] | None = None,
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
    xs = [slot["x"], slot["x"] + slot["width"]] + [marker["rect"]["x"] + offset for marker in SHEET["markers"]
                                                    for offset in (0, marker["rect"]["width"])]
    camera_x = (min(xs) + max(xs)) / 2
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
    camera.location = (camera_x, -centre[1], DECK_TOP + height)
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


def build() -> dict[str, list[bpy.types.Object]]:
    """Builds every part into a fresh scene and returns them by part."""
    clear_scene()
    setup_units()
    parts = {"base": build_base(), "shaft": build_shaft(), "back_plate": build_back_plate(), "drawer": build_drawer()}
    for mode in GATE_GAPS:
        parts[f"gate_{mode}"] = build_gate(mode)
        parts[f"guides_{mode}"] = build_guides(mode)
    return parts


if __name__ == "__main__":
    build()
