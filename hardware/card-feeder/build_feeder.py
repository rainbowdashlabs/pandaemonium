"""
Builds the card feeder's printable parts in Blender from parameters, in millimetres.

Coordinates follow the scan sheet: x to the right, y downward on the sheet (Blender's Y is -y),
z up from the table. The deck's top surface carries the markers and colour patches of the single
card template (read from sheet.json) at the height the cards lie, so the app finds the deck as
that template; `python -m cli feeder-sheet` in backend/src prints sheet.json anew. Run it
inside Blender (`blender -b -P build_feeder.py`, or exec through the MCP).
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

BASE_X = (2.0, 214.0)
BASE_Y = (36.0, 212.0)
OUTPUT_EDGE_X = 143.0
OUTPUT_Y = (74.0, 174.0)

WHEEL_DIAMETER = 24.0
WHEEL_RISE = 0.3
FEED_WHEEL_X = 66.0
FEED_WHEEL_Y = (100.0, 148.0)
FEED_WHEEL_WIDTH = 6.0
FIELD_WHEEL_X = 125.0
FIELD_WHEEL_Y = (81.5, 166.5)
FIELD_WHEEL_WIDTH = 3.5
WHEEL_SLOT_CLEARANCE = 0.5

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
    stays clear of the gate (its tyre is below the deck from x 68.7 on); the narrow field wheels run
    under the card's short edges, outside the part of the slot the app checks for being empty.
    """
    radius = WHEEL_DIAMETER / 2
    centre = DECK_TOP + WHEEL_RISE - radius
    below = DECK_TOP - DECK_PLATE - centre
    half_chord = math.sqrt(radius ** 2 - min(below, radius) ** 2) + WHEEL_SLOT_CLEARANCE
    rows = ((FEED_WHEEL_X, FEED_WHEEL_Y, FEED_WHEEL_WIDTH), (FIELD_WHEEL_X, FIELD_WHEEL_Y, FIELD_WHEEL_WIDTH))
    return [box((x - half_chord, x + half_chord), (y - width / 2 - WHEEL_SLOT_CLEARANCE, y + width / 2 + WHEEL_SLOT_CLEARANCE),
                (DECK_TOP - DECK_PLATE - 1, DECK_TOP + 1))
            for x, ys, width in rows for y in ys]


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
    keep_own_material(base)
    return [base, black, grey]


def render_phone_view(path: str, height: float = 180.0, card: tuple[float, float, float] | None = None) -> None:
    """
    Renders what a phone camera above the middle of the field would see (about 74° wide, 16:9),
    flat-shaded in the filament colours, optionally with a test card centred in the field (dark
    frame, light panel; `card` is its width, length and shift along x). The image lets the
    backend's sheet detection check the deck.
    """
    slot = SHEET["slot"]
    centre = (slot["x"] + slot["width"] / 2, slot["y"] + slot["height"] / 2)
    cards = []
    if card is not None:
        width, length, shift = card
        left, top = centre[0] - width / 2 + shift, centre[1] - length / 2
        cards.append(mesh_object("_test_card", box((left, left + width), (top, top + length), (DECK_TOP, DECK_TOP + 0.3)), "black"))
        cards.append(mesh_object("_test_panel", box((left + 5, left + width - 5), (top + 10, top + 45), (DECK_TOP, DECK_TOP + 0.6))))
    camera_data = bpy.data.cameras.new("_phone")
    camera_data.angle = math.radians(74)
    camera_data.clip_end = 2000
    camera = bpy.data.objects.new("_phone", camera_data)
    bpy.context.scene.collection.objects.link(camera)
    camera.location = (centre[0], -centre[1], DECK_TOP + height)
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
    return {"base": build_base()}


if __name__ == "__main__":
    build()
