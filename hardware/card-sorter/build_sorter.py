"""
Builds the card sorter's parts in Blender from parameters, in millimetres.

The sorter is the lever feeder's deck, shaft, wheels and hood on a frame of 2020 aluminium
profiles, with a stepper motor on each wheel axle in place of the lever drive. Everything is built
in the lever feeder's coordinates (see build_feeder.py: x to the right and y downward on the scan
sheet, z up), with the table LIFT below the feeder's table, and lifted onto the table last, so the
feeder's helpers for renders and clearances apply before the lift. Run it inside Blender
(`blender -b -P build_sorter.py`, or exec through the MCP); run as a script it also writes the
printable files to print/.
"""

import importlib.util
import math
import re
import sys
from pathlib import Path

import bmesh
import bpy
import mathutils

HERE = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()


def load_feeder():
    """The lever feeder's build script as a module, without running its export."""
    spec = importlib.util.spec_from_file_location("build_feeder", HERE.parent / "card-feeder" / "build_feeder.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["build_feeder"] = module
    spec.loader.exec_module(module)
    return module


feeder = load_feeder()

PROFILE = 20.0
PROFILE_SECTION = {"radius": 2.0, "opening": 5.0, "lip": 1.8, "cavity": 10.2, "depth": 6.1, "floor": 5.6, "bore": 4.3}
SCREW_M5 = {"head_diameter": 9.5, "head_height": 2.75, "sunk_diameter": 10.0, "diameter": 4.9, "lengths": (8.0, 10.0, 14.0, 16.0, 20.0, 25.0, 30.0)}
T_NUT = {"length": 10.0, "width": 9.8, "bottom_width": 6.0, "thickness": 3.5, "gap": 0.05}
FASTENERS: list[tuple[mathutils.Matrix, float, float, bool]] = []
SCREW_KINDS = {
    "m3_cyl": {"head": 5.5, "height": 3.0, "shank": 2.9},
    "m3_low": {"head": 5.5, "height": 2.0, "shank": 2.9},
    "m3_csk": {"head": 6.0, "height": 1.7, "shank": 2.9, "sunk": True},
    "m25_pan": {"head": 5.0, "height": 1.7, "shank": 2.4},
    "m2_pan": {"head": 4.0, "height": 1.6, "shank": 1.9},
}
NUT_M3 = {"across_flats": 5.5, "thickness": 2.4}
SCREW_LENGTHS = (6.0, 8.0, 10.0, 12.0, 16.0, 20.0, 25.0)
SCREWS: list[tuple[mathutils.Matrix, str, float, float | None]] = []
FRAME_X = (-40.0, 390.0)
FRAME_Y = (-8.0, 256.0)
BEAMS_X = ((-2.0, 18.0), (218.3, 238.3))
BEAM_Z = (-PROFILE, 0.0)
RAIL_Z = (-2 * PROFILE, -PROFILE)

CRADLE_WALL = 4.0
CRADLE_CLEARANCE = 0.3
CRADLE_TOP = 10.0
CRADLE_SCREW = 5.5
CRADLE_PLATE = 4.0
CRADLE_TAB = 9.3

MOTOR = {
    "size": 42.3,
    "pattern": 31.0,
    "boss": 22.0,
    "boss_height": 2.0,
    "shaft": 5.0,
    "screw": 3.4,
}
WHEEL_MOTOR = {"length": 23.5, "shaft_length": 21.0}
SLED_MOTOR = {"length": 38.0}
COUPLER = {"diameter": 19.0, "length": 25.0}
MOUNT_PLATE = 5.0
MOUNT_ARM = 4.0
MOUNT_GAP = 2.0
MOUNT_MARGIN = 3.0
COUPLER_Y = feeder.BASE_Y[1] + MOUNT_PLATE + MOUNT_GAP + COUPLER["length"] / 2
MOTOR_FACE_Y = COUPLER_Y + WHEEL_MOTOR["shaft_length"]
ROD_INNER_END = {"feed": feeder.FEED_BLOCK_Y[0] - 6.0, "field": feeder.FIELD_BLOCK_Y[0] - 6.0}

TILT_PIVOT = (124.0, -8.0)
TILT_ANGLE = 30.0
TILT_X = (144.0, 211.0)
TILT_HALF = 48.0
TILT_PLATE = 3.0
TILT_HUB = 8.0
TILT_FLANGE = 22.0
TILT_FLANGE_THICKNESS = 3.0
TILT_HUB_X = (feeder.OUTPUT_EDGE_X - 0.5 - TILT_FLANGE_THICKNESS, 211.0)
HORN = {"length": 21.5, "arm_width": 4.5, "hub": 8.0, "thickness": 2.0, "screw_radius": 8.4}
STOP = {"x": (209.5, TILT_X[1]), "height": 8.0, "seat": 0.8}
GROOVES = {"depth": 0.6, "width": 1.2, "pitch": 8.0}
FINS = {"gap": 0.5, "x": (feeder.OUTPUT_EDGE_X + 0.5, 209.0), "bottom": 0.5, "root": 5.0}
SERVO = {
    "length": 22.8,
    "width": 12.2,
    "height": 22.5,
    "output": 5.8,
    "shaft_tip": 10.2,
    "tab_span": 32.5,
    "tab_height": 2.5,
    "tab_from_top": 4.5,
    "shaft_from_end": 6.0,
}
SHAFT_POCKET = {"diameter": 6.0, "margin": 0.6}
PIN = {"diameter": 3.0, "bore": 2.5, "depth": 8.0}
PIVOT_POST_X = (TILT_X[1] + 0.5, 214.0)
SPINE_Y = (118.0, 130.0)
SPINE_Z = (-24.0, -20.0)
BRACKET_FOOT_Y = (104.0, 144.0)
BRACKET_PLATE = 4.0
BRACKET_SCREW = 5.5
HOLDER_HALF_WIDTH = 8.0
SLED_MOUNT_FOOT = 5.0
HOLDER_TAB = {"length": 11.0, "thickness": 5.0}
ROD_END_WALL = 3.0
ROD_PLAY = 1.0
ROD_HOLDERS = {(0, "left"): "rod_holder_switch", (1, "left"): "rod_holder_left", (0, "right"): "rod_holder_through", (1, "right"): "rod_holder_right"}

CARD_LENGTH_SLEEVED = 91.0
DROP_MARGIN = 3.0
BIN_FILL = 55.0
BIN_PITCH = 74.0
BIN_COLUMNS = 3
BIN_ROWS_Y = ((14.0, 122.0), (126.0, 234.0))
BIN_GAP = 1.0
BIN_WALL = 1.6
BIN_FLOOR = 1.2
BIN_SIDE_INSET = 1.5
BIN_TOP = RAIL_Z[0] - 4.0
BIN_GRIP_WIDTH = 30.0
SLED_POCKET = 2.0
SLED_POCKET_CLEARANCE = 0.3
CLAMP_SIDE = 6.0
CLAMP_SCREW_OFFSET = 11.5
CLAMP_END_WALL = 2.0
BELT_GROOVE = {"width": 6.4, "depth": 1.1}
BELT_STRIP = 3.5
COUNTERSINK = {"diameter": 6.3, "depth": 1.7}
SLED_MARGIN = 1.0
SLED_X_LENGTH = BIN_COLUMNS * BIN_PITCH + 2 * SLED_MARGIN

ROD_DIAMETER = 8.0
ROD_Y = (30.0, 218.0)
LINEAR_BEARING = {"diameter": 15.0, "length": 24.0, "bore": 8.1}
BEARING_623 = {"diameter": 10.0, "bore": 3.1, "width": 4.0}
BEARING_WALL = 2.5
SLED_PLATE = 5.0
ROD_ABOVE_FOOT = 11.0
BELT_THICKNESS = 1.4
PULLEY = {"diameter": 12.7, "width": 10.0, "flange": 16.0}
BELT_Y = (121.0, 127.0)
IDLER_X = FRAME_X[0] + 10.0
SWITCH = {"x": 20.0, "y": 6.5, "z": 10.0}
HOME_X = FRAME_X[0] + PROFILE + 1.0


def tilted_edge() -> tuple[float, float]:
    """Where the tilt board's back edge (sheet y, z) is at TILT_ANGLE, the edge a card slides off into the back row."""
    y, z = TILT_PIVOT
    top = z + TILT_HUB / 2
    angle = math.radians(TILT_ANGLE)
    dy, dz = -TILT_HALF, top - z
    return y + dy * math.cos(angle) - dz * math.sin(angle), z + dy * math.sin(angle) + dz * math.cos(angle)


def bin_far_wall() -> float:
    """The inner face of the back row's outer wall, in sheet y: the wall a sliding card's nose runs into."""
    return BIN_ROWS_Y[0][0] + BIN_GAP / 2 + BIN_SIDE_INSET + BIN_WALL


def full_stack_top() -> float:
    """
    The highest a bin's stack may reach so a sleeved card still falls clear of the board's edge
    while the board is tipped: from the edge to the far wall at the stack's top must be longer than
    the card, by DROP_MARGIN. Otherwise the card wedges between the edge and the wall.
    """
    edge_y, edge_z = tilted_edge()
    reach = CARD_LENGTH_SLEEVED + DROP_MARGIN
    return edge_z - math.sqrt(reach**2 - (edge_y - bin_far_wall()) ** 2)


BIN_BOTTOM = full_stack_top() - BIN_FILL - BIN_FLOOR
SLED_TOP = BIN_BOTTOM + SLED_POCKET
ROD_Z = SLED_TOP - SLED_PLATE - LINEAR_BEARING["diameter"] / 2 - BEARING_WALL
POST_LENGTH = math.ceil(RAIL_Z[1] - (ROD_Z - ROD_ABOVE_FOOT))
FOOT_Z = (RAIL_Z[1] - POST_LENGTH - PROFILE, RAIL_Z[1] - POST_LENGTH)
LIFT = -FOOT_Z[0]
SLED_MOTOR_X = FRAME_X[1] + 4.5 + 42.3 / 2

BRACKET = {"leg": 20.0, "width": 18.0, "thickness": 5.0, "hole": 5.5, "gusset": 3.0, "flat_hole": 14.0}
JOINT_PLATE = {"thickness": 4.0, "hole": 5.5}
BOX_Y = (14.0, 100.0)
BOX_DEPTH = 45.0
BOX_HEIGHT = 130.0
BOX_WALL = 2.4
BOX_LID = 2.4
BOARD = {"width": 70.0, "height": 100.0, "standoff": 6.0, "hole": 2.1, "inset": 3.5, "lift": 20.0}
ESP32 = {"width": 26.0, "length": 69.0, "usb_inset": 2.0}
BOX_OPENINGS = {"dc_jack": 8.0, "usb": (13.0, 10.0), "cable_notch": (16.0, 12.0)}
CLIP = {"length": 10.0, "neck": 4.0, "lip": 1.9, "barb": 6.6, "barb_height": 1.9, "slit": 1.8, "cable": 6.0, "wall": 1.6}
TONGUE_HALF_LENGTH = CLIP["length"] / 2
CLIP_PLACES = (
    *(((x, FRAME_Y[0], (RAIL_Z[0] + RAIL_Z[1]) / 2), "-y", "+x") for x in (40.0, 130.0, 230.0, 330.0)),
    *(((BEAMS_X[1][1], y, (BEAM_Z[0] + BEAM_Z[1]) / 2), "+x", "+y") for y in (50.0, 130.0, 210.0)),
    *(((x, FRAME_Y[1], (RAIL_Z[0] + RAIL_Z[1]) / 2), "+y", "+x") for x in (60.0, 130.0, 200.0)),
    *(((FRAME_X[1] - PROFILE / 2, FRAME_Y[0], z), "-y", "+z") for z in (-50.0, -65.0)),
    *(((FRAME_X[0] + PROFILE / 2, FRAME_Y[0], z), "-y", "+z") for z in (-150.0, -105.0, -60.0)),
)

GLOSS_LED = {"diameter": 5.0, "hole": 6.0, "stop": 5.2, "stop_length": 1.0, "boss": 9.0, "length": 10.0}

BOUGHT_MATERIALS = {
    "aluminium": {"colour": (0.6, 0.62, 0.65, 1.0), "roughness": 0.35},
    "steel": {"colour": (0.25, 0.25, 0.27, 1.0), "roughness": 0.3},
}
NOT_PRINTED = (
    "o_ring",
    "profile",
    "tnut_",
    "nut_",
    "bearing_",
    "nema",
    "coupler",
    "rod_feed",
    "rod_field",
    "rod_sled",
    "led_",
    "servo_",
    "screw_",
    "pulley_",
    "idler_sled",
    "belt_",
    "switch_",
    "pcb_",
)
PRINT_TURNS = {
    "cradle_left": (0.0, -90.0, 0.0),
    "cradle_right": (90.0, 0.0, 0.0),
    "motor_mount": (180.0, 0.0, 0.0),
    "tilt_board": (180.0, 0.0, 0.0),
    "tilt_stop": (0.0, 90.0, 0.0),
    "sled_belt_clamp": (180.0, 0.0, 0.0),
    "sled_belt_strip": (0.0, 0.0, 0.0),
    "sled_clamp_0": (180.0, 0.0, 0.0),
    "electronics_box": (0.0, -90.0, 0.0),
    "electronics_box_lid": (0.0, 90.0, 0.0),
    "corner_bracket_0": (90.0, 0.0, 0.0),
    "rail_plate_0": (90.0, 0.0, 0.0),
    "joint_plate_0": (0.0, 90.0, 0.0),
    "cable_clip_0": (0.0, 90.0, 0.0),
    "idler_holder_back": (180.0, 0.0, 0.0),
    "idler_holder_front": (180.0, 0.0, 0.0),
}
PRINT_DUPLICATES = (
    *(f"corner_bracket_{index}" for index in range(1, 4)),
    *(f"rail_plate_{index}" for index in range(1, 4)),
    *(f"joint_plate_{index}" for index in range(1, 4)),
    *(f"cable_clip_{index}" for index in range(1, len(CLIP_PLACES))),
    *(f"bin_{index}" for index in range(1, 6)),
    "sled_clamp_1",
    "sled_clamp_2",
    "sled_clamp_3",
)
feeder.FILAMENTS.update(BOUGHT_MATERIALS)


def bought(name: str, mesh, colour: str) -> bpy.types.Object:
    """A bought part shown in the scene, in one of BOUGHT_MATERIALS, left out of the export."""
    return feeder.mesh_object(name, mesh, colour)


def weld(part: bpy.types.Object) -> None:
    """Merges the hair-thin slivers several overlapping booleans can leave, so the part is closed again."""
    mesh = bmesh.new()
    mesh.from_mesh(part.data)
    bmesh.ops.remove_doubles(mesh, verts=list(mesh.verts), dist=0.001)
    mesh.to_mesh(part.data)
    mesh.free()


def profile_outline() -> list[tuple[float, float]]:
    """The 20 mm square of the profile's section with its corners rounded, around the origin."""
    half, radius = PROFILE / 2, PROFILE_SECTION["radius"]
    points = []
    for corner_x, corner_y, start in ((1, 1, 0), (-1, 1, 90), (-1, -1, 180), (1, -1, 270)):
        for step in range(7):
            angle = math.radians(start + 15 * step)
            points.append((corner_x * (half - radius) + radius * math.cos(angle), corner_y * (half - radius) + radius * math.sin(angle)))
    return points


def profile_slot_outline(turns: int) -> list[tuple[float, float]]:
    """
    One T-slot of the profile's section, opening to the top face and turned by `turns` quarter
    turns: the narrow opening through the lips, the wide cavity behind them and the floor that
    narrows to it.
    """
    half, lip, depth = PROFILE / 2, PROFILE_SECTION["lip"], PROFILE_SECTION["depth"]
    opening, cavity, floor = PROFILE_SECTION["opening"] / 2, PROFILE_SECTION["cavity"] / 2, PROFILE_SECTION["floor"] / 2
    slot = [
        (-opening, half + 1.0),
        (-opening, half - lip),
        (-cavity, half - lip),
        (-floor, half - depth),
        (floor, half - depth),
        (cavity, half - lip),
        (opening, half - lip),
        (opening, half + 1.0),
    ]
    for _ in range(turns):
        slot = [(-v, u) for u, v in slot]
    return slot


def profile(name: str, x: tuple[float, float], y: tuple[float, float], z: tuple[float, float]) -> bpy.types.Object:
    """
    A 2020 aluminium profile with a 5 mm slot, cut to length: the rounded square with a T-slot on
    each face and the bore in the middle, running along the longest of the three spans. The opening,
    the bore and the corner radius come from the shop's drawing; lip, cavity width, depth and floor are
    assumed and are to be measured on a piece of the profile.
    """
    spans = {"x": x, "y": y, "z": z}
    axis = max(spans, key=lambda key: spans[key][1] - spans[key][0])
    assert spans[axis][1] - spans[axis][0] > PROFILE, f"profile {name} is not longer than its section"
    centre = {key: (span[0] + span[1]) / 2 for key, span in spans.items()}
    start, end = spans[axis]
    across = {"x": ("y", "z"), "y": ("x", "z"), "z": ("x", "y")}[axis]

    def solid(section: list[tuple[float, float]], reach: float):
        placed = [(centre[across[0]] + u, centre[across[1]] + v) for u, v in section]
        span = (start - reach, end + reach)
        if axis == "x":
            return feeder.extrude_yz(placed, span)
        if axis == "y":
            return feeder.extrude_xz(placed, span)
        return feeder.prism(placed, span)

    part = bought(f"profile_{name}", solid(profile_outline(), 0.0), "aluminium")
    for turns in range(4):
        feeder.cut(part, feeder.cutter("profile_slot", solid(profile_slot_outline(turns), 1.0)))
    bore = feeder.circle_outline((0.0, 0.0), PROFILE_SECTION["bore"] / 2, 24)
    feeder.cut(part, feeder.cutter("profile_bore", solid(bore, 1.0)))
    feeder.keep_own_material(part)
    return part


def build_frame() -> list[bpy.types.Object]:
    """
    The aluminium frame: a foot across the machine at each end on the table, a post on each foot's
    two ends, a rail along the back and one along the front from post to post at the top, and two
    beams across the rails. The base's left wall stands on the left beam; the right beam runs
    outside the base, so nothing crosses the strip below the output bay where cards drop, and the
    right cradle carries that side. Between the end posts the sides are open below the rails, so in
    every sled position each bin comes out as a drawer to the front or the back, and below the beams
    the bin sled runs under the whole deck.
    """
    back, front = (FRAME_Y[0], FRAME_Y[0] + PROFILE), (FRAME_Y[1] - PROFILE, FRAME_Y[1])
    ends = ((FRAME_X[0], FRAME_X[0] + PROFILE), (FRAME_X[1] - PROFILE, FRAME_X[1]))
    parts = []
    for index, x in enumerate(ends):
        parts.append(profile(f"foot_{index}", x, FRAME_Y, FOOT_Z))
        for side, y in (("back", back), ("front", front)):
            parts.append(profile(f"post_{index}_{side}", x, y, (FOOT_Z[1], RAIL_Z[1])))
    for side, y in (("back", back), ("front", front)):
        parts.append(profile(f"rail_{side}", (ends[0][1], ends[1][0]), y, RAIL_Z))
    for index, x in enumerate(BEAMS_X):
        parts.append(profile(f"beam_{index}", x, FRAME_Y, BEAM_Z))
    return parts


def build_cradles() -> list[bpy.types.Object]:
    """
    The two cradles that hold the base on the frame, each with a hook around both of the base's
    corners on its side, so the base can slide neither sideways nor along y:
    - the left one, a wall along the base's left wall, screwed with two M5 screws and T-nuts into the
      left beam's outer slot, on whose top the base's left wall stands;
    - the right one, a plate screwed into the right beam's top slot, with a wall down along the
      base's right wall and two tabs under that wall in front of and behind the output bay, on which
      the base stands, so the strip under the bay stays free.
    Both print lying: the left one on its outer face, the right one standing on its high-y end, the
    other tab rising from its wall at 45°.
    """
    low_y, high_y = feeder.BASE_Y[0] - CRADLE_CLEARANCE, feeder.BASE_Y[1] + CRADLE_CLEARANCE
    ends = (low_y - CRADLE_WALL, high_y + CRADLE_WALL)
    left_x = (feeder.BASE_X[0] - CRADLE_CLEARANCE - CRADLE_WALL, feeder.BASE_X[0] - CRADLE_CLEARANCE)
    left = feeder.mesh_object("cradle_left", feeder.box(left_x, ends, (BEAM_Z[0], CRADLE_TOP)))
    corner_hooks(left, (left_x[1] - 0.1, feeder.BASE_X[0] + 8.0), low_y, high_y)
    for y in (80.0, 168.0):
        register_fastener(face_matrix((BEAMS_X[0][0], y, (BEAM_Z[0] + BEAM_Z[1]) / 2), "-x", "+y"), BEAMS_X[0][0] - left_x[0])
        feeder.cut(
            left,
            feeder.mesh_object(
                "_cut_cradle_screw",
                feeder.extrude_yz(
                    feeder.circle_outline((y, (BEAM_Z[0] + BEAM_Z[1]) / 2), CRADLE_SCREW / 2, 32), (left_x[0] - 1, left_x[1] + 1)
                ),
            ),
        )
    wall_x = (feeder.BASE_X[1] + CRADLE_CLEARANCE, feeder.BASE_X[1] + CRADLE_CLEARANCE + CRADLE_WALL)
    right = feeder.mesh_object("cradle_right", feeder.box(wall_x, ends, (-CRADLE_PLATE, CRADLE_TOP)))
    feeder.join(
        right,
        feeder.mesh_object(
            "_cradle_plate", feeder.box((wall_x[1] - 0.1, BEAMS_X[1][1]), ends, (BEAM_Z[1], BEAM_Z[1] + CRADLE_PLATE))
        ),
    )
    corner_hooks(right, (feeder.BASE_X[1] - 8.0, wall_x[0] + 0.1), low_y, high_y)
    tab_x = (feeder.BASE_X[1] - CRADLE_TAB, wall_x[0] + 0.1)
    bay = feeder.OUTPUT_Y
    for name, corners in (
        ("low", [(tab_x[0], ends[0]), (tab_x[1], ends[0]), (tab_x[1], bay[0]), (tab_x[0], bay[0] - CRADLE_TAB)]),
        ("high", [(tab_x[0], bay[1]), (tab_x[1], bay[1]), (tab_x[1], ends[1]), (tab_x[0], ends[1])]),
    ):
        feeder.join(right, feeder.mesh_object(f"_tab_{name}", feeder.prism(corners, (-CRADLE_PLATE, BEAM_Z[1]))))
    beam_middle = (BEAMS_X[1][0] + BEAMS_X[1][1]) / 2
    for y in (60.0, 188.0):
        register_fastener(face_matrix((beam_middle, y, BEAM_Z[1]), "+z", "+y"), CRADLE_PLATE)
        feeder.cut(right, feeder.cutter("cradle_screw", feeder.cylinder(beam_middle, y, (-1.0, CRADLE_PLATE + 1), CRADLE_SCREW)))
    return [left, right]


def corner_hooks(cradle: bpy.types.Object, x: tuple[float, float], low_y: float, high_y: float) -> None:
    """Hooks at both ends of a cradle that reach around the base's corners, from the deck's underside to CRADLE_TOP."""
    for end, y in (("low", (low_y - CRADLE_WALL, low_y)), ("high", (high_y, high_y + CRADLE_WALL))):
        feeder.join(cradle, feeder.mesh_object(f"_hook_{end}", feeder.box(x, y, (0.0, CRADLE_TOP))))


def motor_holes(centre: tuple[float, float]) -> list[tuple[float, float]]:
    """The four M3 holes of a NEMA 17 face around its shaft at (x, z)."""
    half = MOTOR["pattern"] / 2
    return [(centre[0] + dx, centre[1] + dz) for dx in (-half, half) for dz in (-half, half)]


def mount_box() -> tuple[tuple[float, float], tuple[float, float]]:
    """The motor mount's extent in x and z: both motors' faces with MOUNT_MARGIN around them."""
    half = MOTOR["size"] / 2
    centres = [feeder.axle(kind) for kind in ("feed", "field")]
    x = (min(c[0] for c in centres) - half - MOUNT_MARGIN, max(c[0] for c in centres) + half + MOUNT_MARGIN)
    z = (min(c[1] for c in centres) - half - MOUNT_MARGIN, max(c[1] for c in centres) + half + MOUNT_MARGIN)
    return x, z


def build_motor_mount() -> list[bpy.types.Object]:
    """
    The mount for both feed motors in front of the base, printed upside down so its teardrops point up: a back plate
    screwed to the base's front wall with the three screws the lever feeder's bracket uses, a front
    plate the NEMA 17 motors bolt to from inside, and two side arms between them. The axles pass the
    back plate and meet the motor shafts in a flexible coupler between the plates. The front plate
    has holes in front of the back plate's screws, so they are reached before the motors go on.
    """
    x, z = mount_box()
    front = feeder.BASE_Y[1]
    back_plate = (front, front + MOUNT_PLATE)
    front_plate = (MOTOR_FACE_Y - MOUNT_PLATE, MOTOR_FACE_Y)
    mount = feeder.mesh_object("motor_mount", feeder.box(x, back_plate, z))
    feeder.join(mount, feeder.mesh_object("_front_plate", feeder.box(x, front_plate, z)))
    for index, arm_x in enumerate(((x[0], x[0] + MOUNT_ARM), (x[1] - MOUNT_ARM, x[1]))):
        feeder.join(mount, feeder.mesh_object(f"_arm_{index}", feeder.box(arm_x, (back_plate[1] - 0.1, front_plate[0] + 0.1), z)))
    for kind in ("feed", "field"):
        centre = feeder.axle(kind)
        feeder.cut(
            mount,
            feeder.cutter(
                f"rod_pass_{kind}",
                feeder.extrude_xz(
                    feeder.teardrop_outline(centre, (feeder.SPACER_DIAMETER + 1) / 2), (back_plate[0] - 1, back_plate[1] + 1)
                ),
            ),
        )
        feeder.cut(
            mount,
            feeder.cutter(
                f"boss_{kind}",
                feeder.extrude_xz(
                    feeder.teardrop_outline(centre, MOTOR["boss"] / 2 + 0.25), (front_plate[0] - 1, front_plate[1] + 1)
                ),
            ),
        )
        for hole, at in enumerate(motor_holes(centre)):
            register_screw(face_matrix((at[0], front_plate[0], at[1]), "-y", "+x"), "m3_cyl", 8.0)
            feeder.cut(
                mount,
                feeder.axle_hole(f"motor_screw_{kind}_{hole}", at, (front_plate[0] - 1, front_plate[1] + 1), MOTOR["screw"]),
            )
    for index, at in enumerate(feeder.BRACKET_SCREWS):
        register_screw(face_matrix((at[0], back_plate[1], at[1]), "+y", "+x"), "m3_low", 10.0, nut_depth=MOUNT_PLATE + 6.0 - feeder.NUT_DEPTH + 0.1)
        feeder.cut(
            mount, feeder.axle_hole(f"mount_screw_{index}", at, (back_plate[0] - 1, back_plate[1] + 1), feeder.ROD_CLEARANCE)
        )
        feeder.cut(mount, feeder.axle_hole(f"mount_access_{index}", at, (front_plate[0] - 1, front_plate[1] + 1), 6.5))
    weld(mount)
    return [mount]


def bearing(name: str, outer: bmesh.types.BMesh, bore: bmesh.types.BMesh) -> bpy.types.Object:
    """A bought ring bearing from its outer cylinder, with the bore cut through it."""
    made = bought(name, outer, "steel")
    feeder.cut(made, feeder.cutter("bearing_bore", bore))
    feeder.keep_own_material(made)
    return made


def build_wheel_bearings() -> list[bpy.types.Object]:
    """
    The 623ZZ bearings of the wheel axles in the base: per axle one in the block under the deck, against
    the bottom of its seat, and one in the front wall's boss, flush with the wall's outer face.
    """
    front = feeder.BASE_Y[1]
    width = BEARING_623["width"]
    parts = []
    for kind, block_y in (("feed", feeder.FEED_BLOCK_Y), ("field", feeder.FIELD_BLOCK_Y)):
        centre = feeder.axle(kind)
        for side, y in (("block", (block_y[0] + 1.0, block_y[0] + 1.0 + width)), ("boss", (front - width, front))):
            outer = feeder.extrude_xz(feeder.circle_outline(centre, BEARING_623["diameter"] / 2, 48), y)
            bore_circle = feeder.circle_outline(centre, BEARING_623["bore"] / 2, 32)
            bore = feeder.extrude_xz(bore_circle, (y[0] - 1.0, y[1] + 1.0))
            parts.append(bearing(f"bearing_623_{kind}_{side}", outer, bore))
    return parts


def build_motors() -> list[bpy.types.Object]:
    """The two NEMA 17 motors, their couplers and the threaded rods from the inner bearing to the coupler."""
    parts = []
    half = MOTOR["size"] / 2
    for kind in ("feed", "field"):
        centre = feeder.axle(kind)
        body = feeder.box(
            (centre[0] - half, centre[0] + half),
            (MOTOR_FACE_Y, MOTOR_FACE_Y + WHEEL_MOTOR["length"]),
            (centre[1] - half, centre[1] + half),
        )
        parts.append(bought(f"nema_{kind}", body, "steel"))
        parts.append(
            bought(
                f"coupler_{kind}",
                feeder.extrude_xz(
                    feeder.circle_outline(centre, COUPLER["diameter"] / 2, 48),
                    (COUPLER_Y - COUPLER["length"] / 2, COUPLER_Y + COUPLER["length"] / 2),
                ),
                "aluminium",
            )
        )
        parts.append(
            bought(
                f"rod_{kind}",
                feeder.extrude_xz(feeder.circle_outline(centre, 1.5, 24), (ROD_INNER_END[kind], COUPLER_Y)),
                "steel",
            )
        )
    return parts


def rod_length(kind: str) -> float:
    """The length of a wheel's M3 rod, from beyond its inner bearing block into the middle of the coupler."""
    return COUPLER_Y - ROD_INNER_END[kind]


def gloss_led_point() -> tuple[mathutils.Vector, mathutils.Vector]:
    """
    Where the gloss LED sits and the direction it points: on the mirror image of the line from the
    middle of the slot to the lens, so a flat card reflects it straight into the camera, just below
    the hood's top plate.
    """
    slot = feeder.SHEET["slot"]
    card = mathutils.Vector((slot["x"] + slot["width"] / 2, slot["y"] + slot["height"] / 2, feeder.DECK_TOP))
    lens_x, lens_y = feeder.camera_point()
    lens = mathutils.Vector((lens_x, lens_y, feeder.DECK_TOP + feeder.CAMERA_HEIGHT))
    mirrored = mathutils.Vector((card.x - (lens.x - card.x), card.y - (lens.y - card.y), lens.z))
    plate_bottom = feeder.hood_top() - feeder.HOOD_PLATE
    height = plate_bottom - GLOSS_LED["length"] - card.z
    led = card + (mirrored - card) * (height / (mirrored.z - card.z))
    return led, (card - led).normalized()


def add_gloss_led_holder(hood: bpy.types.Object) -> bpy.types.Object:
    """
    A boss under the hood's top plate that holds the gloss LED aimed at the middle of the slot, with
    a bore through the plate as wide as the LED's rim, so the LED goes in from above, leads out the
    top, and its rim rests on a step just above the boss's face. The boss is flattened where it
    would reach into the translucent lip next to it. Returns the LED itself, shown in the scene.
    """
    led, aim = gloss_led_point()
    placement = (
        mathutils.Matrix.Translation((led.x, -led.y, led.z))
        @ mathutils.Vector((aim.x, -aim.y, aim.z)).to_track_quat("-Z", "Y").to_matrix().to_4x4()
    )

    def tube(name: str, diameter: float, length: float, start: float) -> bpy.types.Object:
        """A cylinder along the LED's axis, from `start` to `start + length` millimetres behind the LED's tip."""
        mesh = feeder.cylinder(0.0, 0.0, (start, start + length), diameter, 32)
        made = feeder.mesh_object(name, mesh)
        made.data.transform(placement)
        return made

    boss = tube("_gloss_boss", GLOSS_LED["boss"], GLOSS_LED["length"] + feeder.HOOD_PLATE / 2, 0.0)
    lip_face = feeder.HOOD_X[0] + feeder.HOOD_WALL + feeder.LIGHT_CHANNEL + feeder.LIGHT_LIP + 0.1
    feeder.cut(
        boss,
        feeder.cutter(
            "gloss_lip_side", feeder.box((lip_face - 20, lip_face), feeder.HOOD_Y, (feeder.DECK_TOP, feeder.hood_top() + 1))
        ),
    )
    feeder.join(hood, boss)
    feeder.cut(
        hood, tube("_cut_gloss_bore", GLOSS_LED["hole"], GLOSS_LED["length"] + feeder.HOOD_PLATE + 2, GLOSS_LED["stop_length"])
    )
    feeder.cut(hood, tube("_cut_gloss_stop", GLOSS_LED["stop"], GLOSS_LED["stop_length"] + 1.1, -1.0))
    led_part = tube("led_gloss", GLOSS_LED["diameter"], 8.6, 0.0)
    led_part.data.materials[0] = feeder.material("translucent")
    return led_part


def x_cylinder(radius: float, x: tuple[float, float], centre: tuple[float, float], segments: int = 48):
    """A cylinder along x, spanning `x`, around (sheet y, z)."""
    return feeder.extrude_yz(
        [
            (
                centre[0] + radius * math.cos(2 * math.pi * index / segments),
                centre[1] + radius * math.sin(2 * math.pi * index / segments),
            )
            for index in range(segments)
        ],
        x,
    )


def tilt_board_outline() -> list[tuple[float, float]]:
    """The tilt board's cross-section in (sheet y, z) at rest: a plate on top of a hub around the pivot."""
    y, z = TILT_PIVOT
    top = z + TILT_HUB / 2
    return [(y - TILT_HALF, top - TILT_PLATE), (y - TILT_HALF, top), (y + TILT_HALF, top), (y + TILT_HALF, top - TILT_PLATE)]


def build_tilt_board() -> list[bpy.types.Object]:
    """
    The tilt board under the output bay, below the base: a card pushed over the drop edge lands
    on it lying flat; the servo then tips it TILT_ANGLE to the back or the front, and the card slides
    off its edge into the bin row on that side. The board is longer than a card in x, so a card
    never overhangs onto the bracket. A stop across its far end, a separate bar glued into a seat,
    keeps a card that comes over the edge with some speed from sliding beyond it; shallow grooves
    across the board in the tipping direction let the card glide sideways when the board tips and
    keep it from turning as it lands. The board prints with its face on the bed, so the stop is
    printed on its own. A hub along x around the pivot carries it: it reaches left
    under the deck, where its flange, no higher than the plate's top, is pocketed for the tip of the servo's
    shaft and screwed to its horn along the pivot line, so neither stands where a card lands; at the other
    end a bore takes the pin screw in the bracket's post.
    """
    y, z = TILT_PIVOT
    top = z + TILT_HUB / 2
    board = feeder.mesh_object("tilt_board", feeder.extrude_yz(tilt_board_outline(), TILT_X))
    feeder.join(board, feeder.mesh_object("_tilt_hub", x_cylinder(TILT_HUB / 2, TILT_HUB_X, (y, z))))
    flange = feeder.mesh_object(
        "_tilt_flange", x_cylinder(TILT_FLANGE / 2, (TILT_HUB_X[0], TILT_HUB_X[0] + TILT_FLANGE_THICKNESS), (y, z))
    )
    feeder.cut(
        flange,
        feeder.cutter(
            "flange_top",
            feeder.box(
                (TILT_HUB_X[0] - 1, TILT_HUB_X[0] + TILT_FLANGE_THICKNESS + 1),
                (y - TILT_FLANGE, y + TILT_FLANGE),
                (top, top + TILT_FLANGE),
            ),
        ),
    )
    feeder.join(board, flange)
    feeder.cut(
        board,
        feeder.cutter(
            "stop_seat",
            feeder.box(
                (STOP["x"][0] - 0.1, STOP["x"][1] + 0.1), (y - TILT_HALF - 1, y + TILT_HALF + 1), (top - STOP["seat"], top + 1.0)
            ),
        ),
    )
    groove = TILT_X[0] + GROOVES["pitch"] / 2
    while groove + GROOVES["width"] < STOP["x"][0] - 1.0:
        feeder.cut(
            board,
            feeder.cutter(
                "tilt_groove",
                feeder.box(
                    (groove, groove + GROOVES["width"]),
                    (y - TILT_HALF - 1, y + TILT_HALF + 1),
                    (top - GROOVES["depth"], top + 1.0),
                ),
            ),
        )
        groove += GROOVES["pitch"]
    feeder.cut(board, feeder.cutter("tilt_pin", x_cylinder(PIN["bore"] / 2, (TILT_X[1] - PIN["depth"], TILT_X[1] + 1.0), (y, z))))
    feeder.cut(
        board,
        feeder.cutter(
            "shaft_pocket",
            x_cylinder(SHAFT_POCKET["diameter"] / 2, (TILT_HUB_X[0] - 1.0, TILT_HUB_X[0] + shaft_pocket_depth()), (y, z)),
        ),
    )
    for index, (hole_y, hole_z) in enumerate(horn_screws()):
        register_screw(face_matrix((TILT_HUB_X[0] - HORN["thickness"], hole_y, hole_z), "-x", "+y"), "m2_pan", 6.0)
        feeder.cut(
            board,
            feeder.cutter(f"horn_screw_{index}", x_cylinder(1.0, (TILT_HUB_X[0] - 1.0, TILT_HUB_X[0] + 6.0), (hole_y, hole_z))),
        )
    stop = feeder.mesh_object(
        "tilt_stop", feeder.box(STOP["x"], (y - TILT_HALF, y + TILT_HALF), (top - STOP["seat"], top + STOP["height"]))
    )
    return [board, stop]


def horn_screws() -> list[tuple[float, float]]:
    """
    The horn's screw holes (sheet y, z) that join it to the board's flange: one on each arm of the
    double-armed horn, which lies along y on the pivot line, so none stands above the flange's top.
    """
    y, z = TILT_PIVOT
    return [(y - HORN["screw_radius"], z), (y + HORN["screw_radius"], z)]


def shaft_pocket_depth() -> float:
    """How deep the flange is pocketed for the servo shaft's tip, which stands out of the horn's far face."""
    return SERVO["shaft_tip"] - SERVO["output"] - HORN["thickness"] + SHAFT_POCKET["margin"]


def pose_tilt(board: bpy.types.Object, degrees: float) -> None:
    """Turns the tilt board about its pivot; positive tips its back edge (low sheet y) down."""
    y, z = TILT_PIVOT
    pivot = mathutils.Vector((0.0, -y, z))
    board.matrix_world = (
        mathutils.Matrix.Translation(pivot)
        @ mathutils.Matrix.Rotation(math.radians(-degrees), 4, "X")
        @ mathutils.Matrix.Translation(-pivot)
    )


def servo_box() -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
    """
    The servo's case (x, sheet y, z), lying with its shaft along x towards the board on the pivot
    line: its output and the horn on it fill the gap between the case and the board's flange.
    """
    y, z = TILT_PIVOT
    face = TILT_HUB_X[0] - HORN["thickness"] - SERVO["output"]
    middle = y + SERVO["length"] / 2 - SERVO["shaft_from_end"]
    return (
        (face - SERVO["height"], face),
        (middle - SERVO["length"] / 2, middle + SERVO["length"] / 2),
        (z - SERVO["width"] / 2, z + SERVO["width"] / 2),
    )


def build_tilt_bracket() -> list[bpy.types.Object]:
    """
    The bracket that carries the tilt board and its servo: a plate under the right beam, screwed
    with two M5 screws and T-nuts into its bottom slot, so nothing of it stands in the plane a card
    on the tipped board slides through; a spine along the pivot line below the board; a post right
    of the board's end with the pin screw, between the board and the right cradle; and at the near
    end a cradle with the servo's mounting tabs on two posts.
    """
    y, z = TILT_PIVOT
    beam = BEAMS_X[1]
    bracket = feeder.mesh_object("tilt_bracket", feeder.box(beam, BRACKET_FOOT_Y, (BEAM_Z[0] - BRACKET_PLATE, BEAM_Z[0])))
    servo_x, servo_y, servo_z = servo_box()
    feeder.join(bracket, feeder.mesh_object("_spine", feeder.box((servo_x[0] - 4.0, beam[0] + 0.1), SPINE_Y, SPINE_Z)))
    feeder.join(
        bracket, feeder.mesh_object("_pivot_post", feeder.box(PIVOT_POST_X, (y - 6.0, y + 6.0), (SPINE_Z[1] - 0.1, z + 3.0)))
    )
    feeder.cut(
        bracket,
        feeder.cutter("pivot_hole", x_cylinder(feeder.ROD_CLEARANCE / 2, (PIVOT_POST_X[0] - 1, PIVOT_POST_X[1] + 1), (y, z))),
    )
    middle = (servo_y[0] + servo_y[1]) / 2
    tab_y = (middle - SERVO["tab_span"] / 2, middle + SERVO["tab_span"] / 2)
    tab_x = (servo_x[1] - SERVO["tab_from_top"] - SERVO["tab_height"], servo_x[1] - SERVO["tab_from_top"])
    for index, tab in enumerate(((tab_y[0], servo_y[0]), (servo_y[1], tab_y[1]))):
        outer = (min(tab) - 1.0, max(tab)) if index == 0 else (min(tab), max(tab) + 1.0)
        feeder.join(
            bracket,
            feeder.mesh_object(
                f"_servo_post_{index}", feeder.box((tab_x[0] - 4.0, tab_x[0]), outer, (SPINE_Z[1] - 0.1, servo_z[1]))
            ),
        )
        screw_y = (tab[0] + tab[1]) / 2
        register_screw(face_matrix((tab_x[1], screw_y, z), "+x", "+y"), "m2_pan", 6.0)
        feeder.cut(
            bracket, feeder.cutter(f"servo_screw_{index}", x_cylinder(1.0, (tab_x[0] - 5.0, tab_x[0] + 1.0), (screw_y, z)))
        )
    beam_middle = (beam[0] + beam[1]) / 2
    for index, screw_y in enumerate((BRACKET_FOOT_Y[0] + 8.0, BRACKET_FOOT_Y[1] - 8.0)):
        register_fastener(face_matrix((beam_middle, screw_y, BEAM_Z[0]), "-z", "+y"), BRACKET_PLATE)
        feeder.cut(
            bracket,
            feeder.cutter(
                f"bracket_screw_{index}",
                feeder.cylinder(beam_middle, screw_y, (BEAM_Z[0] - BRACKET_PLATE - 1.0, BEAM_Z[0] + 1.0), BRACKET_SCREW),
            ),
        )
    weld(bracket)
    servo = bought("servo_tilt", feeder.box(servo_x, servo_y, servo_z), "steel")
    output = bought("servo_tilt_output", x_cylinder(2.5, (servo_x[1], servo_x[1] + SERVO["shaft_tip"]), (y, z)), "steel")
    horn_x = (TILT_HUB_X[0] - HORN["thickness"], TILT_HUB_X[0])
    horn = bought(
        "servo_tilt_horn",
        feeder.box(
            horn_x, (y - HORN["length"] / 2, y + HORN["length"] / 2), (z - HORN["arm_width"] / 2, z + HORN["arm_width"] / 2)
        ),
        "black",
    )
    feeder.join(horn, feeder.mesh_object("_horn_hub", x_cylinder(HORN["hub"] / 2, horn_x, (y, z))))
    pin = bought(
        "screw_tilt_pin",
        x_cylinder(PIN["diameter"] / 2 - 0.05, (TILT_X[1] - PIN["depth"] + 0.5, PIVOT_POST_X[1] + 2.0), (y, z)),
        "steel",
    )
    return [bracket, servo, output, horn, pin]


def sled_x(column: int) -> tuple[float, float]:
    """The sled's extent in x while bin column `column` (0 to BIN_COLUMNS − 1) stands under the tilt board."""
    board_middle = (TILT_X[0] + TILT_X[1]) / 2
    left = board_middle - (column + 0.5) * BIN_PITCH - SLED_MARGIN
    return left, left + SLED_X_LENGTH


def bin_x(column: int, sled: tuple[float, float]) -> tuple[float, float]:
    """A bin's outside in x on a sled at `sled`."""
    left = sled[0] + SLED_MARGIN + column * BIN_PITCH + BIN_GAP / 2
    return left, left + BIN_PITCH - BIN_GAP


def build_sled() -> list[bpy.types.Object]:
    """
    The bin sled, built at column 1 under the board: a plate with a pocket SLED_POCKET deep for each
    bin, out of which a bin is lifted a little to pull it out as a drawer; under it four clamps, each
    around a linear bearing between two end walls on one of the two rods, and in the middle a clamp
    with a groove open downward, a little shallower than the belt, in which a strip below presses the
    belt's two ends against the clamp, all held by countersunk screws from the pockets; and the six bins,
    open on top, each with a grip slot down to the floor in its outer wall. A bin holds BIN_FILL of
    cards: up to `full_stack_top`, above which a card would no longer fall clear of the tipped board.
    The plate prints flat as built, the clamps separately.
    """
    sled = sled_x(1)
    plate_z = (SLED_TOP - SLED_PLATE, SLED_TOP)
    plate_y = (BIN_ROWS_Y[0][0], BIN_ROWS_Y[1][1])
    plate = feeder.mesh_object("sled", feeder.box(sled, plate_y, plate_z))
    for row, row_y in enumerate(BIN_ROWS_Y):
        for column in range(BIN_COLUMNS):
            x, y = bin_footprint(row_y, column, sled)
            pocket = (
                (x[0] - SLED_POCKET_CLEARANCE, x[1] + SLED_POCKET_CLEARANCE),
                (y[0] - SLED_POCKET_CLEARANCE, y[1] + SLED_POCKET_CLEARANCE),
            )
            feeder.cut(plate, feeder.cutter(f"pocket_{row}_{column}", feeder.box(*pocket, (BIN_BOTTOM, SLED_TOP + 1.0))))
    radius = LINEAR_BEARING["diameter"] / 2
    linear = []
    half = radius + BEARING_WALL + CLAMP_SIDE
    parts = []
    for rod_y in ROD_Y:
        for x in (sled[0] + 4.0 + CLAMP_END_WALL, sled[1] - 4.0 - CLAMP_END_WALL - LINEAR_BEARING["length"]):
            span = (x, x + LINEAR_BEARING["length"])
            outer = (span[0] - CLAMP_END_WALL, span[1] + CLAMP_END_WALL)
            bottom = ROD_Z - 2.0
            clamp = feeder.mesh_object(
                f"sled_clamp_{len(parts)}", feeder.box(outer, (rod_y - half, rod_y + half), (bottom, plate_z[0]))
            )
            feeder.cut(clamp, feeder.cutter("bearing", x_cylinder(radius + 0.1, span, (rod_y, ROD_Z))))
            bore = feeder.circle_outline((rod_y, ROD_Z), LINEAR_BEARING["bore"] / 2, 32)
            linear.append(
                bearing(
                    f"bearing_lm8uu_{len(linear)}",
                    feeder.extrude_yz(feeder.circle_outline((rod_y, ROD_Z), radius, 48), span),
                    feeder.extrude_yz(bore, (span[0] - 1.0, span[1] + 1.0)),
                )
            )
            feeder.cut(
                clamp, feeder.cutter("rod_pass", x_cylinder(ROD_DIAMETER / 2 + 1.0, (outer[0] - 1, outer[1] + 1), (rod_y, ROD_Z)))
            )
            slot = (rod_y - radius + 1.5, rod_y + radius - 1.5)
            feeder.cut(
                clamp, feeder.cutter("bearing_slot", feeder.box((outer[0] - 1, outer[1] + 1), slot, (bottom - 1.0, ROD_Z)))
            )
            middle_x = (span[0] + span[1]) / 2
            for side in (-1, 1):
                screw_from_above(plate, [clamp], middle_x, rod_y + side * CLAMP_SCREW_OFFSET, bottom)
            parts.append(clamp)
    parts += linear
    middle = (sled[0] + sled[1]) / 2
    belt_bottom = belt_runs()[1] - BELT_THICKNESS / 2
    belt_y = (BELT_Y[0] + BELT_Y[1]) / 2
    clamp_x, clamp_y = (middle - 18, middle + 18), (belt_y - 11.0, belt_y + 11.0)
    belt_clamp = feeder.mesh_object("sled_belt_clamp", feeder.box(clamp_x, clamp_y, (belt_bottom, plate_z[0])))
    groove = (belt_y - BELT_GROOVE["width"] / 2, belt_y + BELT_GROOVE["width"] / 2)
    feeder.cut(
        belt_clamp,
        feeder.cutter(
            "belt_groove",
            feeder.box((clamp_x[0] - 1, clamp_x[1] + 1), groove, (belt_bottom - 1.0, belt_bottom + BELT_GROOVE["depth"])),
        ),
    )
    strip = feeder.mesh_object("sled_belt_strip", feeder.box(clamp_x, clamp_y, (belt_bottom - BELT_STRIP, belt_bottom)))
    for side in (-1, 1):
        screw_from_above(plate, [belt_clamp, strip], middle, belt_y + side * 7.5, belt_bottom - BELT_STRIP)
    parts += [belt_clamp, strip]
    weld(plate)
    parts.insert(0, plate)
    for row, row_y in enumerate(BIN_ROWS_Y):
        for column in range(BIN_COLUMNS):
            x, y = bin_footprint(row_y, column, sled)
            parts.append(build_bin(f"bin_{row * BIN_COLUMNS + column}", x, y, "back" if row == 0 else "front"))
    return parts


def screw_from_above(plate: bpy.types.Object, stack: list[bpy.types.Object], x: float, y: float, bottom: float) -> None:
    """
    An M3 countersunk screw (DIN 7991) from above through the sled plate and the parts stacked
    under it, down to `bottom`, with its head sunk flush into the pocket floor, so a bin stands flat
    on it, and a nut in a hex pocket in the lowest part's underside.
    """
    clearance = feeder.ROD_CLEARANCE
    feeder.cut(
        plate, feeder.cutter("plate_screw", feeder.cylinder(x, y, (SLED_TOP - SLED_PLATE - 1.0, SLED_TOP + 1.0), clearance))
    )
    head = bmesh.new()
    bmesh.ops.create_cone(
        head, cap_ends=True, segments=32, radius1=clearance / 2, radius2=COUNTERSINK["diameter"] / 2, depth=COUNTERSINK["depth"]
    )
    bmesh.ops.translate(head, verts=list(head.verts), vec=(x, -y, BIN_BOTTOM - COUNTERSINK["depth"] / 2))
    feeder.cut(plate, feeder.cutter("plate_countersink", head))
    feeder.cut(
        plate,
        feeder.cutter("plate_head", feeder.cylinder(x, y, (BIN_BOTTOM - 0.05, SLED_TOP + 1.0), COUNTERSINK["diameter"] + 0.1)),
    )
    for part in stack:
        feeder.cut(part, feeder.cutter("part_screw", feeder.cylinder(x, y, (bottom - 1.0, SLED_TOP), clearance)))
    corners = [
        (
            x + feeder.NUT_POCKET / math.sqrt(3) * math.cos(math.radians(60 * k + 30)),
            y + feeder.NUT_POCKET / math.sqrt(3) * math.sin(math.radians(60 * k + 30)),
        )
        for k in range(6)
    ]
    feeder.cut(stack[-1], feeder.cutter("part_nut", feeder.prism(corners, (bottom - 1.0, bottom + feeder.NUT_DEPTH))))
    needed = BIN_BOTTOM - bottom
    length = next((size for size in SCREW_LENGTHS if size >= needed), None)
    if length is None:
        raise ValueError(f"no standard screw spans {needed:.1f} mm under the stack at {bottom:.1f}")
    register_screw(
        face_matrix((x, y, BIN_BOTTOM), "+z", "+x"), "m3_csk", length, nut_depth=needed - NUT_M3["thickness"]
    )


def bin_footprint(
    row_y: tuple[float, float], column: int, sled: tuple[float, float]
) -> tuple[tuple[float, float], tuple[float, float]]:
    """A bin's outside in x and sheet y, in the row `row_y`, on a sled at `sled`."""
    return bin_x(column, sled), (row_y[0] + BIN_GAP / 2 + BIN_SIDE_INSET, row_y[1] - BIN_GAP / 2 - BIN_SIDE_INSET)


def build_bin(name: str, x: tuple[float, float], y: tuple[float, float], side: str) -> bpy.types.Object:
    """
    One bin, open on top, standing on the sled. The wall that faces outward has a grip slot
    BIN_GRIP_WIDTH wide from the rim down to the floor, so a finger reaches under the bottom card
    and the stack comes out without turning the bin over; the slot is narrower than a card, so
    none slips through it.
    """
    bottom = BIN_BOTTOM
    made = feeder.mesh_object(name, feeder.box(x, y, (bottom, BIN_TOP)))
    feeder.cut(
        made,
        feeder.cutter(
            "bin_inside",
            feeder.box((x[0] + BIN_WALL, x[1] - BIN_WALL), (y[0] + BIN_WALL, y[1] - BIN_WALL), (bottom + BIN_FLOOR, BIN_TOP + 1)),
        ),
    )
    middle = (x[0] + x[1]) / 2
    wall = (y[0] - 1, y[0] + BIN_WALL + 1) if side == "back" else (y[1] - BIN_WALL - 1, y[1] + 1)
    feeder.cut(
        made,
        feeder.cutter(
            "bin_grip",
            feeder.box((middle - BIN_GRIP_WIDTH / 2, middle + BIN_GRIP_WIDTH / 2), wall, (bottom + BIN_FLOOR, BIN_TOP + 1)),
        ),
    )
    return made


def belt_runs() -> tuple[float, float]:
    """The heights of the middle of the belt's lower and upper run, around pulleys on the rod height."""
    offset = PULLEY["diameter"] / 2 + BELT_THICKNESS / 2
    return ROD_Z - offset, ROD_Z + offset


def add_snap_tongue(holder: bpy.types.Object, foot: tuple[float, float], y: tuple[float, float]) -> None:
    """
    Joins to the bottom of a holder a tongue that snaps into the foot's top slot, running along the
    slot over `y` (sheet y): the cable clip's section with its barb under the slot's lips, split by
    a slit so it springs in. The holder is pressed on and needs no screw; the load on it is its own
    weight and the sled's, which the foot's top face carries, and the belt's pull across the slot,
    which the lips hold.
    """
    middle = (foot[0] + foot[1]) / 2
    section = [(middle + across, FOOT_Z[1] + depth) for across, depth in clip_outline()]
    feeder.join(holder, feeder.mesh_object("_snap_tongue", feeder.extrude_xz(section, y)))


def add_screw_tab(holder: bpy.types.Object, foot: tuple[float, float], edge: float, outward: int) -> None:
    """
    Joins a flat tab to the foot-level side of a holder, running from the holder's wall at `edge`
    (sheet y) away from it in `outward` (+1 or -1) along the foot, with a hole for the M5 screw that
    goes into the foot's top slot. The screw stands beside the holder instead of through it, so it
    reaches the T-nut through a tab as thick as a flat plate and clears the rod or axle above.
    """
    length, thickness = HOLDER_TAB["length"], HOLDER_TAB["thickness"]
    y = tuple(sorted((edge - outward * 0.1, edge + outward * length)))
    feeder.join(holder, feeder.mesh_object("_screw_tab", feeder.box(foot, y, (FOOT_Z[1], FOOT_Z[1] + thickness))))
    hole_y = edge + outward * length / 2
    middle = (foot[0] + foot[1]) / 2
    register_fastener(face_matrix((middle, hole_y, FOOT_Z[1]), "+z", "+y"), thickness)
    feeder.cut(
        holder,
        feeder.cutter(
            "holder_screw", feeder.cylinder(middle, hole_y, (FOOT_Z[1] - 1, FOOT_Z[1] + thickness + 1), BRACKET_SCREW)
        ),
    )


def build_sled_drive() -> list[bpy.types.Object]:
    """
    The sled's drive and the rods: the two 8 mm rods in printed holders on the feet. A holder is a block
    screwed to the foot's top slot through a flat tab beside it; with a blind seat open towards the
    machine and closed by a cap that stands out past the foot it holds a rod without any extra part, so
    the rod sits between two closed ends with ROD_PLAY on each side. The holder at the back of the right
    foot has a through seat instead: the electronics box's wall closes it. A NEMA 17 with a GT2 pulley
    on a mount screwed to the right foot's outer face, an L with a floor on the table and two gussets
    beyond the pulley, clear of the belt, shaft along y; an idler between two holders on the left foot;
    the belt between them, clamped to the sled; and the homing switch on the left rod holder, whose
    lever the sled plate's left edge presses at HOME_X, a little beyond its leftmost column position.
    """
    parts = []
    for index, y in enumerate(ROD_Y):
        parts.append(bought(f"rod_sled_{index}", x_cylinder(ROD_DIAMETER / 2, FRAME_X, (y, ROD_Z)), "steel"))
        for end, foot in (("left", (FRAME_X[0], FRAME_X[0] + PROFILE)), ("right", (FRAME_X[1] - PROFILE, FRAME_X[1]))):
            closed_by_box = (index, end) == (0, "right")
            cap = ROD_PLAY + ROD_END_WALL
            outer = foot[0] - cap if end == "left" else foot[1] + cap
            block = (outer, foot[1]) if end == "left" else (foot[0], outer)
            if closed_by_box:
                block = foot
            holder = feeder.mesh_object(
                ROD_HOLDERS[(index, end)],
                feeder.box(block, (y - HOLDER_HALF_WIDTH, y + HOLDER_HALF_WIDTH), (FOOT_Z[1], ROD_Z + 7.0)),
            )
            if closed_by_box:
                seat = (foot[0] - 1.0, foot[1] + 1.0)
            elif end == "left":
                seat = (foot[0] - ROD_PLAY, foot[1] + 1.0)
            else:
                seat = (foot[0] - 1.0, foot[1] + ROD_PLAY)
            feeder.cut(holder, feeder.cutter("rod_seat", x_cylinder(ROD_DIAMETER / 2 + 0.1, seat, (y, ROD_Z))))
            inward = 1 if index == 0 else -1
            add_screw_tab(holder, foot, y + inward * HOLDER_HALF_WIDTH, inward)
            parts.append(holder)
    half = MOTOR["size"] / 2
    belt_y = (BELT_Y[0] + BELT_Y[1]) / 2
    motor_x = (SLED_MOTOR_X - half, SLED_MOTOR_X + half)
    motor_y = (belt_y + PULLEY["width"] / 2 + 6.0, belt_y + PULLEY["width"] / 2 + 6.0 + SLED_MOTOR["length"])
    pulley_x = motor_x[0] + half
    parts.append(bought("nema_sled", feeder.box(motor_x, motor_y, (ROD_Z - half, ROD_Z + half)), "steel"))
    plate_y = (motor_y[0] - 5.0, motor_y[0])
    reach = (motor_y[0] - 30.0, motor_y[0])
    mount = feeder.mesh_object("sled_motor_mount", feeder.box((FRAME_X[1], motor_x[1]), plate_y, (FOOT_Z[0], ROD_Z + half)))
    feeder.join(mount, feeder.mesh_object("_mount_foot", feeder.box((FRAME_X[1], FRAME_X[1] + SLED_MOUNT_FOOT), reach, FOOT_Z)))
    feeder.join(
        mount, feeder.mesh_object("_mount_floor", feeder.box((FRAME_X[1], motor_x[1]), reach, (FOOT_Z[0], FOOT_Z[0] + 5.0)))
    )
    for index, x in enumerate(
        ((motor_x[1] - 4.0, motor_x[1]), (pulley_x + PULLEY["flange"] / 2 + 1.5, pulley_x + PULLEY["flange"] / 2 + 5.5))
    ):
        gusset = [(reach[0], FOOT_Z[0] + 4.9), (plate_y[0] + 0.1, FOOT_Z[0] + 4.9), (plate_y[0] + 0.1, ROD_Z + half - 4.0)]
        feeder.join(mount, feeder.mesh_object(f"_gusset_{index}", feeder.extrude_yz(gusset, x)))
    feeder.cut(
        mount,
        feeder.cutter(
            "sled_motor_boss",
            feeder.extrude_xz(
                feeder.circle_outline((pulley_x, ROD_Z), MOTOR["boss"] / 2 + 0.25, 48), (motor_y[0] - 6.0, motor_y[0] + 1.0)
            ),
        ),
    )
    for hole, at in enumerate(motor_holes((pulley_x, ROD_Z))):
        register_screw(face_matrix((at[0], plate_y[0], at[1]), "-y", "+x"), "m3_cyl", 8.0)
        feeder.cut(mount, feeder.axle_hole(f"sled_motor_screw_{hole}", at, (motor_y[0] - 6.0, motor_y[0] + 1.0), MOTOR["screw"]))
        feeder.cut(mount, feeder.axle_hole(f"sled_motor_head_{hole}", at, (reach[0] - 1.0, plate_y[0]), 7.0))
    for hole, y in enumerate((motor_y[0] - 25.0, motor_y[0] - 14.0)):
        register_fastener(face_matrix((FRAME_X[1], y, (FOOT_Z[0] + FOOT_Z[1]) / 2), "+x", "+y"), SLED_MOUNT_FOOT, sunk=True)
        feeder.cut(
            mount,
            feeder.cutter(
                f"sled_mount_countersink_{hole}",
                x_countersink((y, (FOOT_Z[0] + FOOT_Z[1]) / 2), FRAME_X[1] + SLED_MOUNT_FOOT, SCREW_M5["sunk_diameter"] + 0.4, SCREW_M5["head_height"]),
            ),
        )
        feeder.cut(
            mount,
            feeder.cutter(
                f"sled_mount_screw_{hole}",
                x_cylinder(BRACKET_SCREW / 2, (FRAME_X[1] - 1.0, FRAME_X[1] + 6.0), (y, (FOOT_Z[0] + FOOT_Z[1]) / 2)),
            ),
        )
    weld(mount)
    parts.append(mount)
    parts.append(
        bought(
            "pulley_sled",
            feeder.extrude_xz(
                feeder.circle_outline((pulley_x, ROD_Z), PULLEY["flange"] / 2, 32),
                (belt_y - PULLEY["width"] / 2, belt_y + PULLEY["width"] / 2),
            ),
            "aluminium",
        )
    )
    parts.append(
        bought(
            "idler_sled",
            feeder.extrude_xz(
                feeder.circle_outline((IDLER_X, ROD_Z), PULLEY["diameter"] / 2, 32),
                (belt_y - PULLEY["width"] / 2, belt_y + PULLEY["width"] / 2),
            ),
            "aluminium",
        )
    )
    for side, y in (("back", (BELT_Y[0] - 16.0, BELT_Y[0] - 3.5)), ("front", (BELT_Y[1] + 3.5, BELT_Y[1] + 16.0))):
        idler = feeder.mesh_object(
            f"idler_holder_{side}", feeder.box((IDLER_X - 10.0, IDLER_X + 10.0), y, (FOOT_Z[1], ROD_Z + 8.0))
        )
        feeder.cut(idler, feeder.axle_hole("idler_axle", (IDLER_X, ROD_Z), (y[0] - 1.0, y[1] + 1.0), feeder.ROD_CLEARANCE))
        middle = sum(y) / 2
        add_snap_tongue(idler, (IDLER_X - 10.0, IDLER_X + 10.0), (middle - TONGUE_HALF_LENGTH, middle + TONGUE_HALF_LENGTH))
        parts.append(idler)
    idler_span = (BELT_Y[1] + 16.0) - (BELT_Y[0] - 16.0)
    register_screw(face_matrix((IDLER_X, BELT_Y[0] - 16.0, ROD_Z), "-y", "+x"), "m3_cyl", 40.0, nut_depth=idler_span)
    low, high = belt_runs()
    for name, z in (("low", low), ("high", high)):
        parts.append(
            bought(
                f"belt_{name}", feeder.box((IDLER_X, pulley_x), BELT_Y, (z - BELT_THICKNESS / 2, z + BELT_THICKNESS / 2)), "steel"
            )
        )
    holder_top = ROD_Z + 7.0
    switch_x = (HOME_X - 1.0 - SWITCH["x"], HOME_X - 1.0)
    switch_y = (ROD_Y[0] - SWITCH["y"] / 2, ROD_Y[0] + SWITCH["y"] / 2)
    parts.append(bought("switch_home", feeder.box(switch_x, switch_y, (holder_top, holder_top + SWITCH["z"])), "black"))
    for hole, x in enumerate((switch_x[0] + 5.0, switch_x[0] + 14.5)):
        feeder.cut(
            bpy.data.objects["rod_holder_switch"],
            feeder.cutter(f"switch_screw_{hole}", feeder.cylinder(x, ROD_Y[0], (holder_top - 5.0, holder_top + 1.0), 1.8)),
        )
    return parts


def placed(name: str, mesh, matrix: mathutils.Matrix) -> bpy.types.Object:
    """A printed part built in its own frame and moved into place by `matrix` (Blender coordinates)."""
    made = feeder.mesh_object(name, mesh)
    made.data.transform(matrix)
    return made


def bracket_mesh() -> bmesh.types.BMesh:
    """
    A corner bracket for two 2020 profiles in its own frame: a leg along +x lying on z 0 and a leg
    up along +z standing on x 0, both BRACKET["width"] wide in y around 0, stiffened by a gusset
    along each edge; each leg has an M5 hole on the middle line, the one in the standing leg PROFILE / 2
    from the corner and the one in the flat leg BRACKET["flat_hole"] from it, so the two heads clear each
    other; each sits on the slot of a profile whose face starts at the corner.
    """
    leg, width, thick, rib = BRACKET["leg"], BRACKET["width"], BRACKET["thickness"], BRACKET["gusset"]
    solid = feeder.mesh_object("_bracket_solid", feeder.box((0.0, leg), (-width / 2, width / 2), (0.0, thick)))
    feeder.join(solid, feeder.mesh_object("_bracket_up", feeder.box((0.0, thick), (-width / 2, width / 2), (0.0, leg))))
    gusset = [(thick - 0.1, thick - 0.1), (leg, thick - 0.1), (thick - 0.1, leg)]
    for index, y in enumerate(((-width / 2, -width / 2 + rib), (width / 2 - rib, width / 2))):
        feeder.join(solid, feeder.mesh_object(f"_bracket_gusset_{index}", feeder.extrude_xz(gusset, y)))
    hole = PROFILE / 2
    flat_hole = BRACKET["flat_hole"]
    feeder.cut(solid, feeder.cutter("bracket_hole_flat", feeder.cylinder(flat_hole, 0.0, (-1.0, thick + 1.0), BRACKET["hole"])))
    feeder.cut(solid, feeder.cutter("bracket_hole_up", x_cylinder(BRACKET["hole"] / 2, (-1.0, thick + 1.0), (0.0, hole))))
    mesh = bmesh.new()
    mesh.from_mesh(solid.data)
    data = solid.data
    bpy.data.objects.remove(solid, do_unlink=True)
    bpy.data.meshes.remove(data)
    return mesh


def frame_matrix(corner: tuple[float, float, float], along: str, up: int) -> mathutils.Matrix:
    """
    Moves a part's own frame to `corner` (sheet x, sheet y, z) with its local x pointing along
    `along` (one of +x, -x, +y, -y in sheet axes) and its local z going up (`up` 1) or down (-1).
    """
    directions = {"+x": (1.0, 0.0), "-x": (-1.0, 0.0), "+y": (0.0, -1.0), "-y": (0.0, 1.0)}
    dx, dy = directions[along]
    x_axis = mathutils.Vector((dx, dy, 0.0))
    z_axis = mathutils.Vector((0.0, 0.0, float(up)))
    y_axis = z_axis.cross(x_axis)
    rotation = mathutils.Matrix((x_axis, y_axis, z_axis)).transposed().to_4x4()
    return mathutils.Matrix.Translation((corner[0], -corner[1], corner[2])) @ rotation


def face_matrix(point: tuple[float, float, float], normal: str, slot: str) -> mathutils.Matrix:
    """
    Moves a part's own frame onto a profile face: its origin to `point` (sheet x, sheet y, z), its
    local z out of the face along `normal` and its local x along the face's slot, `slot` (both one
    of +x, -x, +y, -y, +z, -z in sheet axes).
    """
    axes = {
        "+x": (1.0, 0.0, 0.0),
        "-x": (-1.0, 0.0, 0.0),
        "+y": (0.0, -1.0, 0.0),
        "-y": (0.0, 1.0, 0.0),
        "+z": (0.0, 0.0, 1.0),
        "-z": (0.0, 0.0, -1.0),
    }
    z_axis = mathutils.Vector(axes[normal])
    x_axis = mathutils.Vector(axes[slot])
    y_axis = z_axis.cross(x_axis)
    rotation = mathutils.Matrix((x_axis, y_axis, z_axis)).transposed().to_4x4()
    return mathutils.Matrix.Translation((point[0], -point[1], point[2])) @ rotation


def register_fastener(frame: mathutils.Matrix, plate: float, sunk: bool = False) -> None:
    """
    Records an M5 screw with its T-nut, `frame` being the profile face's frame at the hole (local z
    out of the face, local x along the slot, Blender coordinates) and `plate` the thickness of the
    printed part the screw head sits on. The screw is the longest standard length whose tip stays
    above the slot's floor; a `sunk` screw is countersunk, its head flush with the part. The hole of the
    part and the screw come from the same call.
    """
    reach = plate + PROFILE_SECTION["depth"] - 0.1
    FASTENERS.append((frame, plate, max(length for length in SCREW_M5["lengths"] if length <= reach + 1e-6), sunk))


def screw_mesh(plate: float, length: float, sunk: bool = False) -> bmesh.types.BMesh:
    """
    An M5 screw in the frame of its face, the shank running down into the slot: a pan head on
    `plate`, or a countersunk head sunk below it with its top flush (the length counted under the
    pan head, or overall for the countersunk one).
    """
    mesh = bmesh.new()
    height, shank = SCREW_M5["head_height"], SCREW_M5["diameter"] / 2
    if sunk:
        made = bmesh.ops.create_cone(
            mesh, cap_ends=True, segments=24, radius1=shank, radius2=SCREW_M5["sunk_diameter"] / 2, depth=height
        )
        bmesh.ops.translate(mesh, vec=(0.0, 0.0, plate - height / 2), verts=made["verts"])
        parts = ((shank, length - height, plate - height - (length - height) / 2),)
    else:
        made = bmesh.ops.create_cone(
            mesh, cap_ends=True, segments=24, radius1=SCREW_M5["head_diameter"] / 2, radius2=SCREW_M5["head_diameter"] / 2, depth=height
        )
        bmesh.ops.translate(mesh, vec=(0.0, 0.0, plate + height / 2), verts=made["verts"])
        parts = ((shank, length, plate - length / 2),)
    for radius, depth, middle in parts:
        made = bmesh.ops.create_cone(mesh, cap_ends=True, segments=24, radius1=radius, radius2=radius, depth=depth)
        bmesh.ops.translate(mesh, vec=(0.0, 0.0, middle), verts=made["verts"])
    return mesh


def x_countersink(centre: tuple[float, float], x_top: float, diameter: float, depth: float):
    """A countersink along x for an M5 screw: wide at `x_top`, narrowing to the shank `depth` further in (-x)."""
    mesh = bmesh.new()
    made = bmesh.ops.create_cone(
        mesh, cap_ends=True, segments=32, radius1=BRACKET_SCREW / 2, radius2=diameter / 2, depth=depth
    )
    bmesh.ops.rotate(mesh, cent=(0.0, 0.0, 0.0), matrix=mathutils.Matrix.Rotation(math.radians(90), 3, "Y"), verts=made["verts"])
    bmesh.ops.translate(mesh, vec=(x_top - depth / 2, -centre[0], centre[1]), verts=made["verts"])
    return mesh


def tnut_mesh() -> bmesh.types.BMesh:
    """
    A T-nut in the frame of its face: a block just behind the slot's lips, 0.05 mm clear of them, as
    wide as the cavity at its top and narrowing downwards along the cavity's slanting walls.
    """
    mesh = bmesh.new()
    top = -PROFILE_SECTION["lip"] - T_NUT["gap"]
    bottom = top - T_NUT["thickness"]
    corners = (
        (T_NUT["width"] / 2, top),
        (T_NUT["bottom_width"] / 2, bottom),
        (-T_NUT["bottom_width"] / 2, bottom),
        (-T_NUT["width"] / 2, top),
    )
    verts = [
        mesh.verts.new((along, across, height))
        for along in (-T_NUT["length"] / 2, T_NUT["length"] / 2)
        for across, height in corners
    ]
    bmesh.ops.convex_hull(mesh, input=verts)
    return mesh


def build_fasteners() -> list[bpy.types.Object]:
    """The screws and T-nuts recorded by `register_fastener`, bought parts left out of the export."""
    parts = []
    for index, (frame, plate, length, sunk) in enumerate(FASTENERS):
        suffix = "c" if sunk else ""
        screw = f"screw_m5{suffix}x{length:g}_{index}"
        for name, mesh in ((screw, screw_mesh(plate, length, sunk)), (f"tnut_{index}", tnut_mesh())):
            part = bought(name, mesh, "steel")
            part.data.transform(frame)
            parts.append(part)
    return parts


def register_screw(frame: mathutils.Matrix, kind: str, length: float, nut_depth: float | None = None) -> None:
    """
    Records a small screw of `SCREW_KINDS[kind]` with the given length under the head, `frame` being
    the frame of the surface its head seats on (local z out of that surface, Blender coordinates).
    `nut_depth`, when given, adds an M3 nut whose top is that far below the surface.
    """
    SCREWS.append((frame, kind, length, nut_depth))


def small_screw_mesh(kind: str, length: float) -> bmesh.types.BMesh:
    """A screw in the frame of its seat: a pan or cylinder head above it, a countersunk head sunk below it."""
    spec = SCREW_KINDS[kind]
    mesh = bmesh.new()
    shank, head, height = spec["shank"] / 2, spec["head"] / 2, spec["height"]
    if spec.get("sunk"):
        made = bmesh.ops.create_cone(mesh, cap_ends=True, segments=24, radius1=shank, radius2=head, depth=height)
        bmesh.ops.translate(mesh, vec=(0.0, 0.0, -height / 2), verts=made["verts"])
        parts = ((shank, length - height, -height - (length - height) / 2),)
    else:
        made = bmesh.ops.create_cone(mesh, cap_ends=True, segments=24, radius1=head, radius2=head, depth=height)
        bmesh.ops.translate(mesh, vec=(0.0, 0.0, height / 2), verts=made["verts"])
        parts = ((shank, length, -length / 2),)
    for radius, depth, middle in parts:
        made = bmesh.ops.create_cone(mesh, cap_ends=True, segments=24, radius1=radius, radius2=radius, depth=depth)
        bmesh.ops.translate(mesh, vec=(0.0, 0.0, middle), verts=made["verts"])
    return mesh


def nut_mesh(depth: float) -> bmesh.types.BMesh:
    """An M3 hex nut in the frame of a screw's seat, its top `depth` below the seat."""
    mesh = bmesh.new()
    made = bmesh.ops.create_cone(
        mesh, cap_ends=True, segments=6, radius1=NUT_M3["across_flats"] / math.sqrt(3), radius2=NUT_M3["across_flats"] / math.sqrt(3),
        depth=NUT_M3["thickness"],
    )
    bmesh.ops.translate(mesh, vec=(0.0, 0.0, -depth - NUT_M3["thickness"] / 2), verts=made["verts"])
    return mesh


def build_small_screws() -> list[bpy.types.Object]:
    """The small screws and nuts recorded by `register_screw`, bought parts left out of the export."""
    parts = []
    for index, (frame, kind, length, nut_depth) in enumerate(SCREWS):
        made = [(f"screw_{kind}x{length:g}_{index}", small_screw_mesh(kind, length))]
        if nut_depth is not None:
            made.append((f"nut_m3_{index}", nut_mesh(nut_depth)))
        for name, mesh in made:
            part = bought(name, mesh, "steel")
            part.data.transform(frame)
            parts.append(part)
    return parts


def bought_part_counts() -> dict[str, int]:
    """
    How many of each bought screw, nut and bearing the scene holds, keyed by the part's name without
    its running number (for bearings without the position), to compare with the README's list.
    """
    counts: dict[str, int] = {}
    for part in bpy.data.objects:
        screw_or_nut = re.match(r"^((?:screw|nut)_.*?)_\d+$|^(tnut)_\d+$", part.name)
        bearing_kind = re.match(r"^(bearing_[a-z0-9]+)_", part.name)
        match = screw_or_nut or bearing_kind
        if match:
            key = next(group for group in match.groups() if group)
            counts[key] = counts.get(key, 0) + 1
    return counts


def flat_plate(
    name: str,
    x: tuple[float, float],
    y: tuple[float, float],
    z: tuple[float, float],
    holes: list[tuple[float, float, float]],
    axis: str,
) -> bpy.types.Object:
    """A flat joint plate with M5 holes at `holes` (sheet points), drilled along `axis` ("x" or "y")."""
    plate = feeder.mesh_object(name, feeder.box(x, y, z))
    for index, (hx, hy, hz) in enumerate(holes):
        if axis == "x":
            tool = x_cylinder(JOINT_PLATE["hole"] / 2, (x[0] - 1, x[1] + 1), (hy, hz))
        else:
            tool = feeder.extrude_xz(feeder.circle_outline((hx, hz), JOINT_PLATE["hole"] / 2, 32), (y[0] - 1, y[1] + 1))
        feeder.cut(plate, feeder.cutter(f"plate_hole_{index}", tool))
    return plate


def build_frame_joints() -> list[bpy.types.Object]:
    """
    The printed joints of the frame, each held by M5 screws and T-nuts in the profiles' slots, all
    on outer faces so nothing reaches into the bins' drawer paths: on each beam's outer side a
    corner bracket down to the rail it stands on; on the outer face of each rail end a rail plate
    across it and its post; on each post's outer end face a joint plate down over its foot.
    """
    back, front = (FRAME_Y[0], FRAME_Y[0] + PROFILE), (FRAME_Y[1] - PROFILE, FRAME_Y[1])
    middle = {"back": (back[0] + back[1]) / 2, "front": (front[0] + front[1]) / 2}
    corners = []
    for side in ("back", "front"):
        corners.append(((BEAMS_X[0][0], middle[side], RAIL_Z[1]), "-x", 1))
        corners.append(((BEAMS_X[1][1], middle[side], RAIL_Z[1]), "+x", 1))
    parts = [placed(f"corner_bracket_{index}", bracket_mesh(), frame_matrix(*corner)) for index, corner in enumerate(corners)]
    up_leg = mathutils.Matrix(((0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))).transposed().to_4x4()
    for corner in corners:
        origin = frame_matrix(*corner)
        register_fastener(origin @ mathutils.Matrix.Translation((BRACKET["flat_hole"], 0.0, 0.0)), BRACKET["thickness"])
        register_fastener(origin @ mathutils.Matrix.Translation((0.0, 0.0, PROFILE / 2)) @ up_leg, BRACKET["thickness"])
    rail_middle = (RAIL_Z[0] + RAIL_Z[1]) / 2
    thick = JOINT_PLATE["thickness"]
    for index, (end, side) in enumerate((("left", "back"), ("left", "front"), ("right", "back"), ("right", "front"))):
        post = (FRAME_X[0], FRAME_X[0] + PROFILE) if end == "left" else (FRAME_X[1] - PROFILE, FRAME_X[1])
        inward = 1 if end == "left" else -1
        x = tuple(sorted((post[0] if end == "left" else post[1], (post[1] if end == "left" else post[0]) + inward * PROFILE)))
        y = (back[0] - thick, back[0]) if side == "back" else (front[1], front[1] + thick)
        holes = [((post[0] + post[1]) / 2, 0.0, rail_middle), ((post[0] + post[1]) / 2 + inward * PROFILE, 0.0, rail_middle)]
        face_y = back[0] if side == "back" else front[1]
        for (hole_x, _, hole_z), slot in zip(holes, ("+z", "+x")):
            register_fastener(face_matrix((hole_x, face_y, hole_z), "-y" if side == "back" else "+y", slot), thick)
        parts.append(flat_plate(f"rail_plate_{index}", x, y, RAIL_Z, holes, "y"))
    for index, (x_face, side) in enumerate(
        ((FRAME_X[0], "back"), (FRAME_X[0], "front"), (FRAME_X[1], "back"), (FRAME_X[1], "front"))
    ):
        outward = -1 if x_face == FRAME_X[0] else 1
        x = tuple(sorted((x_face, x_face + outward * thick)))
        y = back if side == "back" else front
        holes = [(0.0, (y[0] + y[1]) / 2, FOOT_Z[0] + PROFILE / 2), (0.0, (y[0] + y[1]) / 2, FOOT_Z[1] + PROFILE / 2)]
        for (_, hole_y, hole_z), slot in zip(holes, ("+y", "+z")):
            register_fastener(face_matrix((x_face, hole_y, hole_z), "-x" if x_face == FRAME_X[0] else "+x", slot), thick)
        parts.append(flat_plate(f"joint_plate_{index}", x, y, (FOOT_Z[0], FOOT_Z[0] + 2 * PROFILE), holes, "x"))
    return parts


def build_electronics_box() -> list[bpy.types.Object]:
    """
    The box for the electronics on the outer face of the right foot, behind the sled motor, standing
    on the table and screwed with two M5 screws and T-nuts into the foot's slot. Inside, the
    perfboard with the ESP32 and the three TMC2209 drivers stands upright on four standoffs from the
    back wall; the ESP32 lies along its top edge with its USB-C socket at the top, under an opening
    in the top wall. The wall towards the machine's back has the DC jack for 12 V below the board;
    the top wall has notches open towards the lid, into which the cables are laid from the clips
    before the lid goes on. The lid closes the open outer side with four M3 screws and has vent slots.
    """
    back_face = FRAME_X[1]
    outer = back_face + BOX_DEPTH
    z = (FOOT_Z[0], FOOT_Z[0] + BOX_HEIGHT)
    box = feeder.mesh_object("electronics_box", feeder.box((back_face, outer), BOX_Y, z))
    feeder.cut(
        box,
        feeder.cutter(
            "box_inside",
            feeder.box(
                (back_face + BOX_WALL, outer + 1.0),
                (BOX_Y[0] + BOX_WALL, BOX_Y[1] - BOX_WALL),
                (z[0] + BOX_WALL, z[1] - BOX_WALL),
            ),
        ),
    )
    foot_middle = (FOOT_Z[0] + FOOT_Z[1]) / 2
    for index, y in enumerate((BOX_Y[0] + 12.0, BOX_Y[1] - 12.0)):
        register_fastener(face_matrix((back_face, y, foot_middle), "+x", "+y"), BOX_WALL)
        feeder.cut(
            box,
            feeder.cutter(
                f"box_foot_screw_{index}",
                x_cylinder(CRADLE_SCREW / 2, (back_face - 1.0, back_face + BOX_WALL + 1.0), (y, foot_middle)),
            ),
        )
    board_y = ((BOX_Y[0] + BOX_Y[1]) / 2 - BOARD["width"] / 2, (BOX_Y[0] + BOX_Y[1]) / 2 + BOARD["width"] / 2)
    board_z = (z[0] + BOX_WALL + BOARD["lift"], z[0] + BOX_WALL + BOARD["lift"] + BOARD["height"])
    standoff_x = (back_face + BOX_WALL - 0.1, back_face + BOX_WALL + BOARD["standoff"])
    for index, (y, height) in enumerate(
        (y, height)
        for y in (board_y[0] + BOARD["inset"], board_y[1] - BOARD["inset"])
        for height in (board_z[0] + BOARD["inset"], board_z[1] - BOARD["inset"])
    ):
        feeder.join(box, feeder.mesh_object(f"_standoff_{index}", x_cylinder(3.5, standoff_x, (y, height))))
        register_screw(face_matrix((standoff_x[1] + 1.6, y, height), "+x", "+y"), "m25_pan", 6.0)
        feeder.cut(
            box,
            feeder.cutter(
                f"standoff_hole_{index}", x_cylinder(BOARD["hole"] / 2, (standoff_x[0] + 1.0, standoff_x[1] + 1.0), (y, height))
            ),
        )
    board_x = (standoff_x[1], standoff_x[1] + 1.6)
    esp_y = (board_y[0] + 4.0, board_y[0] + 4.0 + ESP32["width"])
    esp_z = (board_z[1] - ESP32["length"] + ESP32["usb_inset"], board_z[1] + ESP32["usb_inset"])
    usb_y, usb_x = BOX_OPENINGS["usb"]
    esp_middle = (esp_y[0] + esp_y[1]) / 2
    usb_centre_x = board_x[1] + usb_x / 2
    feeder.cut(
        box,
        feeder.cutter(
            "usb",
            feeder.box(
                (usb_centre_x - usb_x / 2, usb_centre_x + usb_x / 2),
                (esp_middle - usb_y / 2, esp_middle + usb_y / 2),
                (z[1] - BOX_WALL - 1.0, z[1] + 1.0),
            ),
        ),
    )
    jack = (BOX_Y[0] - 1.0, BOX_Y[0] + BOX_WALL + 1.0)
    feeder.cut(
        box,
        feeder.cutter(
            "dc_jack",
            feeder.extrude_xz(
                feeder.circle_outline(((back_face + outer) / 2 + 5.0, z[0] + BOX_WALL + 10.0), BOX_OPENINGS["dc_jack"] / 2, 32),
                jack,
            ),
        ),
    )
    notch_w, notch_d = BOX_OPENINGS["cable_notch"]
    for index, y in enumerate((board_y[1] - 10.0, (BOX_Y[0] + BOX_Y[1]) / 2 + 8.0)):
        feeder.cut(
            box,
            feeder.cutter(
                f"cable_notch_{index}",
                feeder.box(
                    (outer - notch_d, outer + 1.0), (y - notch_w / 2, y + notch_w / 2), (z[1] - BOX_WALL - 1.0, z[1] + 1.0)
                ),
            ),
        )
    lid_corners = [(y, height) for y in (BOX_Y[0] + 5.0, BOX_Y[1] - 5.0) for height in (z[0] + 5.0, z[1] - 5.0)]
    for index, (y, height) in enumerate(lid_corners):
        feeder.join(
            box,
            feeder.mesh_object(
                f"_lid_post_{index}",
                feeder.box((back_face + BOX_WALL - 0.1, outer), (y - 4.0, y + 4.0), (height - 4.0, height + 4.0)),
            ),
        )
        feeder.cut(box, feeder.cutter(f"lid_post_hole_{index}", x_cylinder(1.25, (outer - 10.0, outer + 1.0), (y, height))))
    weld(box)
    lid = feeder.mesh_object("electronics_box_lid", feeder.box((outer, outer + BOX_LID), BOX_Y, z))
    for index, (y, height) in enumerate(lid_corners):
        register_screw(face_matrix((outer + BOX_LID, y, height), "+x", "+y"), "m3_cyl", 8.0)
        feeder.cut(lid, feeder.cutter(f"lid_hole_{index}", x_cylinder(1.7, (outer - 1.0, outer + BOX_LID + 1.0), (y, height))))
    for index in range(8):
        height = z[0] + 30.0 + index * 9.0
        feeder.cut(
            lid,
            feeder.cutter(
                f"vent_{index}",
                feeder.box((outer - 1.0, outer + BOX_LID + 1.0), (BOX_Y[0] + 20.0, BOX_Y[1] - 20.0), (height, height + 3.0)),
            ),
        )
    perfboard = bought("pcb_main", feeder.box(board_x, board_y, board_z), "black")
    esp32 = bought("pcb_esp32", feeder.box((board_x[1], board_x[1] + 8.0), esp_y, esp_z), "steel")
    return [box, lid, perfboard, esp32]


def clip_outline() -> list[tuple[float, float]]:
    """
    A cable clip's cross-section in its own frame, as (local y, local z) with the profile's face at
    z 0: a barb below the slot's lips, split by a slit so it springs in, a neck through the slot's
    opening, and on the face a base for the ring.
    """
    neck, barb, lip, height, slit = CLIP["neck"] / 2, CLIP["barb"] / 2, CLIP["lip"], CLIP["barb_height"], CLIP["slit"] / 2
    bottom = -lip - height
    return [
        (slit, bottom),
        (neck + 0.5, bottom),
        (barb, -lip - 0.4),
        (barb, -lip),
        (neck, -lip),
        (neck, 0.5),
        (-neck, 0.5),
        (-neck, -lip),
        (-barb, -lip),
        (-barb, -lip - 0.4),
        (-neck - 0.5, bottom),
        (-slit, bottom),
        (-slit, -0.8),
        (slit, -0.8),
    ]


def build_cable_clips() -> list[bpy.types.Object]:
    """
    Clips that snap into the profiles' slots and lead the cables to the electronics box: along the
    back rail's outer face, the right beam's outer face and the front rail's outer face, and down
    the right back post to the box and the left back post from the home switch. Each holds a bundle
    of CLIP["cable"] in an open ring.
    """
    parts = []
    span = (-CLIP["length"] / 2, CLIP["length"] / 2)
    ring = (0.0, CLIP["wall"] + CLIP["cable"] / 2 - 0.5)
    for index, place in enumerate(CLIP_PLACES):
        clip = feeder.mesh_object(f"cable_clip_{index}", feeder.extrude_yz([(-y, z) for y, z in clip_outline()], span))
        feeder.join(clip, feeder.mesh_object("_clip_ring", x_cylinder(CLIP["cable"] / 2 + CLIP["wall"], span, ring)))
        feeder.cut(clip, feeder.cutter("clip_bore", x_cylinder(CLIP["cable"] / 2, (span[0] - 1, span[1] + 1), ring)))
        feeder.cut(
            clip,
            feeder.cutter(
                "clip_opening", feeder.box((span[0] - 1, span[1] + 1), (-1.8, 1.8), (ring[1], ring[1] + CLIP["cable"]))
            ),
        )
        clip.data.transform(face_matrix(*place))
        parts.append(clip)
    return parts


def drop_fins(base: bpy.types.Object) -> None:
    """
    Two guide fins in the output bay on both sides of the drop, from the deck's top down to
    FINS["bottom"] above the base's bottom: they keep a falling card straight and in line, just
    outside the tilt board's edges at rest, where the tipping board never reaches. Each reaches
    into the deck plate beside the bay and has a root under it, and stands on the bed when the base
    prints upside down.
    """
    y, _ = TILT_PIVOT
    plate_bottom = feeder.DECK_TOP - feeder.DECK_PLATE
    for side, edge in ((-1, feeder.OUTPUT_Y[0]), (1, feeder.OUTPUT_Y[1])):
        inner = y + side * (TILT_HALF + FINS["gap"])
        fin_y = tuple(sorted((inner, edge + side * 0.1)))
        root_y = tuple(sorted((inner, edge + side * FINS["root"])))
        feeder.join(
            base, feeder.mesh_object(f"_drop_fin_{side}", feeder.box(FINS["x"], fin_y, (FINS["bottom"], feeder.DECK_TOP)))
        )
        feeder.join(
            base,
            feeder.mesh_object(f"_drop_fin_root_{side}", feeder.box(FINS["x"], root_y, (plate_bottom - 2.0, plate_bottom + 0.1))),
        )


def sorter_base_additions() -> tuple:
    """
    What the sorter needs inside the base: the deck's pin holes, the drive's bearings and bosses,
    the hood's bosses and the drop's guide fins.
    """
    return feeder.pin_holes, feeder.drive_base_additions, feeder.hood_base_additions, drop_fins


def build_unlifted() -> dict[str, list[bpy.types.Object]]:
    """Builds every part in the lever feeder's coordinates, before the lift."""
    feeder.clear_scene()
    feeder.setup_units()
    FASTENERS.clear()
    SCREWS.clear()
    parts = {"base": feeder.build_base(additions=sorter_base_additions()), **feeder.build_shared()}
    hood = bpy.data.objects["hood"]
    parts["gloss_led"] = [add_gloss_led_holder(hood)]
    parts.update({"cradles": build_cradles(), "motor_mount": build_motor_mount(), "motors": build_motors()})
    parts["bearings"] = build_wheel_bearings()
    parts["frame"] = build_frame()
    parts.update({"tilt": build_tilt_board() + build_tilt_bracket(), "sled": build_sled(), "sled_drive": build_sled_drive()})
    parts.update({"joints": build_frame_joints(), "electronics": build_electronics_box(), "clips": build_cable_clips()})
    parts["fasteners"] = build_fasteners() + build_small_screws()
    return parts


def build() -> dict[str, list[bpy.types.Object]]:
    """Builds every part of the sorter and stands it on the table."""
    parts = build_unlifted()
    feeder.lift([part for group in parts.values() for part in group], LIFT)
    return parts


if __name__ == "__main__":
    build()
    feeder.export_parts(HERE / "print", PRINT_TURNS, NOT_PRINTED, (*feeder.PRINT_DUPLICATES, *PRINT_DUPLICATES))
    for name, count in sorted(bought_part_counts().items()):
        print(f"{count:3d} x {name}")
