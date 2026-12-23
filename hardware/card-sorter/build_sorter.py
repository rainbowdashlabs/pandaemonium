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
    "length": 40.0,
    "pattern": 31.0,
    "boss": 22.0,
    "boss_height": 2.0,
    "shaft": 5.0,
    "shaft_length": 24.0,
    "screw": 3.4,
}
COUPLER = {"diameter": 19.0, "length": 25.0}
MOUNT_PLATE = 5.0
MOUNT_ARM = 4.0
MOUNT_GAP = 2.0
MOUNT_MARGIN = 3.0
COUPLER_Y = feeder.BASE_Y[1] + MOUNT_PLATE + MOUNT_GAP + COUPLER["length"] / 2
MOTOR_FACE_Y = COUPLER_Y + MOTOR["shaft_length"]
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
HORN = {"diameter": 20.0, "thickness": 2.0, "screw_circle": 7.0}
HORN_SCREW_ANGLES = (200.0, 250.0, 290.0, 340.0)
SERVO = {
    "length": 22.8,
    "width": 12.2,
    "height": 22.5,
    "output": 5.5,
    "tab_span": 32.5,
    "tab_height": 2.5,
    "tab_from_top": 4.5,
    "shaft_from_end": 6.0,
}
PIN = {"diameter": 3.0, "bore": 2.5, "depth": 8.0}
PIVOT_POST_X = (TILT_X[1] + 0.5, 214.0)
SPINE_Y = (118.0, 130.0)
SPINE_Z = (-26.0, -20.0)
BRACKET_FOOT_Y = (104.0, 144.0)
BRACKET_PLATE = 4.0
BRACKET_SCREW = 5.5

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
SLED_LIP = 2.0
SLED_MARGIN = 1.0
SLED_X_LENGTH = BIN_COLUMNS * BIN_PITCH + 2 * SLED_MARGIN

ROD_DIAMETER = 8.0
ROD_Y = (30.0, 218.0)
LINEAR_BEARING = {"diameter": 15.0, "length": 24.0}
BEARING_WALL = 2.5
SLED_PLATE = 3.0
ROD_ABOVE_FOOT = 11.0
BELT_THICKNESS = 1.6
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


SLED_TOP = full_stack_top() - BIN_FILL - BIN_FLOOR
ROD_Z = SLED_TOP - SLED_PLATE - LINEAR_BEARING["diameter"] / 2 - BEARING_WALL
FOOT_Z = (ROD_Z - ROD_ABOVE_FOOT - PROFILE, ROD_Z - ROD_ABOVE_FOOT)
LIFT = -FOOT_Z[0]
SLED_MOTOR_X = FRAME_X[1] + 1.0 + 42.3 / 2

GLOSS_LED = {"diameter": 5.0, "hole": 6.0, "stop": 5.2, "stop_length": 1.0, "boss": 9.0, "length": 10.0}

BOUGHT_MATERIALS = {
    "aluminium": {"colour": (0.6, 0.62, 0.65, 1.0), "roughness": 0.35},
    "steel": {"colour": (0.25, 0.25, 0.27, 1.0), "roughness": 0.3},
}
NOT_PRINTED = (
    "o_ring",
    "profile",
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
)
PRINT_TURNS = {"cradle_left": (0.0, -90.0, 0.0), "cradle_right": (90.0, 0.0, 0.0), "motor_mount": (180.0, 0.0, 0.0)}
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


def profile(name: str, x: tuple[float, float], y: tuple[float, float], z: tuple[float, float]) -> bpy.types.Object:
    """A 2020 aluminium profile, cut to length, as a plain bar."""
    return bought(f"profile_{name}", feeder.box(x, y, z), "aluminium")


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
            feeder.cut(
                mount,
                feeder.axle_hole(f"motor_screw_{kind}_{hole}", at, (front_plate[0] - 1, front_plate[1] + 1), MOTOR["screw"]),
            )
    for index, at in enumerate(feeder.BRACKET_SCREWS):
        feeder.cut(
            mount, feeder.axle_hole(f"mount_screw_{index}", at, (back_plate[0] - 1, back_plate[1] + 1), feeder.ROD_CLEARANCE)
        )
        feeder.cut(mount, feeder.axle_hole(f"mount_access_{index}", at, (front_plate[0] - 1, front_plate[1] + 1), 6.5))
    weld(mount)
    return [mount]


def build_motors() -> list[bpy.types.Object]:
    """The two NEMA 17 motors, their couplers and the threaded rods from the inner bearing to the coupler."""
    parts = []
    half = MOTOR["size"] / 2
    for kind in ("feed", "field"):
        centre = feeder.axle(kind)
        body = feeder.box(
            (centre[0] - half, centre[0] + half),
            (MOTOR_FACE_Y, MOTOR_FACE_Y + MOTOR["length"]),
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
    never overhangs onto the bracket. A hub along x around the pivot carries it: it reaches left
    under the deck, where its flange, no higher than the plate's top, is screwed to the servo's horn
    below the pivot, so neither stands where a card lands; at the other end a bore takes the pin
    screw in the bracket's post.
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
    feeder.cut(board, feeder.cutter("tilt_pin", x_cylinder(PIN["bore"] / 2, (TILT_X[1] - PIN["depth"], TILT_X[1] + 1.0), (y, z))))
    for index, (hole_y, hole_z) in enumerate(horn_screws()):
        feeder.cut(
            board,
            feeder.cutter(f"horn_screw_{index}", x_cylinder(1.0, (TILT_HUB_X[0] - 1.0, TILT_HUB_X[0] + 6.0), (hole_y, hole_z))),
        )
    return [board]


def horn_screws() -> list[tuple[float, float]]:
    """The horn's screw holes (sheet y, z) that join it to the board's flange, all below the pivot."""
    y, z = TILT_PIVOT
    return [
        (y + HORN["screw_circle"] * math.cos(math.radians(angle)), z + HORN["screw_circle"] * math.sin(math.radians(angle)))
        for angle in HORN_SCREW_ANGLES
    ]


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
        feeder.cut(
            bracket, feeder.cutter(f"servo_screw_{index}", x_cylinder(1.0, (tab_x[0] - 5.0, tab_x[0] + 1.0), (screw_y, z)))
        )
    beam_middle = (beam[0] + beam[1]) / 2
    for index, screw_y in enumerate((BRACKET_FOOT_Y[0] + 8.0, BRACKET_FOOT_Y[1] - 8.0)):
        feeder.cut(
            bracket,
            feeder.cutter(
                f"bracket_screw_{index}",
                feeder.cylinder(beam_middle, screw_y, (BEAM_Z[0] - BRACKET_PLATE - 1.0, BEAM_Z[0] + 1.0), BRACKET_SCREW),
            ),
        )
    weld(bracket)
    servo = bought("servo_tilt", feeder.box(servo_x, servo_y, servo_z), "steel")
    output = bought("servo_tilt_output", x_cylinder(2.5, (servo_x[1], servo_x[1] + SERVO["output"]), (y, z)), "steel")
    horn = bought(
        "servo_tilt_horn", x_cylinder(HORN["diameter"] / 2, (TILT_HUB_X[0] - HORN["thickness"], TILT_HUB_X[0]), (y, z)), "black"
    )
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
    The bin sled, built at column 1 under the board: a plate on four linear-bearing clamps that
    run on the two rods, with a low lip along its back and front edge and ribs between the columns,
    over which the bins are lifted a little to pull them out as drawers; in the middle underneath
    a clamp around the belt's upper run, whose two ends are pressed into its slot; and the six
    bins, open on top, each with a grip slot down to the floor in its outer wall. A bin holds BIN_FILL of cards: up to
    `full_stack_top`, above which a card would no longer fall clear of the tipped board.
    """
    sled = sled_x(1)
    plate_z = (SLED_TOP - SLED_PLATE, SLED_TOP)
    plate_y = (BIN_ROWS_Y[0][0], BIN_ROWS_Y[1][1])
    plate = feeder.mesh_object("sled", feeder.box(sled, plate_y, plate_z))
    for side, y in (("back", (plate_y[0], plate_y[0] + 1.5)), ("front", (plate_y[1] - 1.5, plate_y[1]))):
        feeder.join(plate, feeder.mesh_object(f"_lip_{side}", feeder.box(sled, y, (plate_z[1] - 0.1, plate_z[1] + SLED_LIP))))
    for column in range(1, BIN_COLUMNS):
        rib = sled[0] + SLED_MARGIN + column * BIN_PITCH
        feeder.join(
            plate,
            feeder.mesh_object(
                f"_rib_{column}", feeder.box((rib - 0.4, rib + 0.4), plate_y, (plate_z[1] - 0.1, plate_z[1] + 1.0))
            ),
        )
    radius = LINEAR_BEARING["diameter"] / 2
    for rod_index, rod_y in enumerate(ROD_Y):
        for end, x in (("left", sled[0] + 4.0), ("right", sled[1] - 4.0 - LINEAR_BEARING["length"])):
            span = (x, x + LINEAR_BEARING["length"])
            clamp = feeder.box(
                span, (rod_y - radius - BEARING_WALL, rod_y + radius + BEARING_WALL), (ROD_Z - 2.0, plate_z[0] + 0.1)
            )
            feeder.join(plate, feeder.mesh_object(f"_clamp_{rod_index}_{end}", clamp))
            feeder.cut(
                plate,
                feeder.cutter(f"bearing_{rod_index}_{end}", x_cylinder(radius + 0.1, (span[0] - 1, span[1] + 1), (rod_y, ROD_Z))),
            )
            feeder.cut(
                plate,
                feeder.cutter(
                    f"bearing_slot_{rod_index}_{end}",
                    feeder.box((span[0] - 1, span[1] + 1), (rod_y - radius + 1.5, rod_y + radius - 1.5), (ROD_Z - 3.0, ROD_Z)),
                ),
            )
    middle = (sled[0] + sled[1]) / 2
    upper_run = belt_runs()[1]
    feeder.join(
        plate,
        feeder.mesh_object(
            "_belt_clamp",
            feeder.box((middle - 15, middle + 15), (BELT_Y[0] - 4, BELT_Y[1] + 4), (upper_run - 3.0, plate_z[0] + 0.1)),
        ),
    )
    feeder.cut(
        plate,
        feeder.cutter(
            "belt_slot",
            feeder.box((middle - 16, middle + 16), (BELT_Y[0] - 0.3, BELT_Y[1] + 0.3), (upper_run - 1.5, upper_run + 1.5)),
        ),
    )
    weld(plate)
    parts = [plate]
    for row, row_y in enumerate(BIN_ROWS_Y):
        for column in range(BIN_COLUMNS):
            x = bin_x(column, sled)
            y = (row_y[0] + BIN_GAP / 2 + BIN_SIDE_INSET, row_y[1] - BIN_GAP / 2 - BIN_SIDE_INSET)
            parts.append(build_bin(f"bin_{row}_{column}", x, y, "back" if row == 0 else "front"))
    return parts


def build_bin(name: str, x: tuple[float, float], y: tuple[float, float], side: str) -> bpy.types.Object:
    """
    One bin, open on top, standing on the sled. The wall that faces outward has a grip slot
    BIN_GRIP_WIDTH wide from the rim down to the floor, so a finger reaches under the bottom card
    and the stack comes out without turning the bin over; the slot is narrower than a card, so
    none slips through it.
    """
    bottom = SLED_TOP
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


def build_sled_drive() -> list[bpy.types.Object]:
    """
    The sled's drive and the rods: the two 8 mm rods in printed holders on the feet; a NEMA 17
    with a GT2 pulley on a mount screwed to the right foot's outer face, an L with a floor on the
    table and two gussets beyond the pulley, clear of the belt, shaft along y; an idler between two
    holders on the left foot; the belt between them, clamped to the sled; and the homing switch on
    the left rod holder, whose lever the sled plate's left edge presses at HOME_X, a little beyond
    its leftmost column position.
    """
    parts = []
    for index, y in enumerate(ROD_Y):
        parts.append(bought(f"rod_sled_{index}", x_cylinder(ROD_DIAMETER / 2, (FRAME_X[0], FRAME_X[1]), (y, ROD_Z)), "steel"))
        for end, foot in (("left", (FRAME_X[0], FRAME_X[0] + PROFILE)), ("right", (FRAME_X[1] - PROFILE, FRAME_X[1]))):
            holder = feeder.mesh_object(
                f"rod_holder_{index}_{end}", feeder.box(foot, (y - 8.0, y + 8.0), (FOOT_Z[1], ROD_Z + 7.0))
            )
            feeder.cut(
                holder, feeder.cutter("rod_seat", x_cylinder(ROD_DIAMETER / 2 + 0.1, (foot[0] - 1, foot[1] + 1), (y, ROD_Z)))
            )
            feeder.cut(
                holder,
                feeder.cutter(
                    "rod_holder_screw",
                    feeder.cylinder(
                        (foot[0] + foot[1]) / 2, y + 5.0 if index == 0 else y - 5.0, (FOOT_Z[1] - 1, ROD_Z + 8.0), BRACKET_SCREW
                    ),
                ),
            )
            parts.append(holder)
    half = MOTOR["size"] / 2
    belt_y = (BELT_Y[0] + BELT_Y[1]) / 2
    motor_x = (SLED_MOTOR_X - half, SLED_MOTOR_X + half)
    motor_y = (belt_y + PULLEY["width"] / 2 + 6.0, belt_y + PULLEY["width"] / 2 + 6.0 + MOTOR["length"])
    pulley_x = motor_x[0] + half
    parts.append(bought("nema_sled", feeder.box(motor_x, motor_y, (ROD_Z - half, ROD_Z + half)), "steel"))
    plate_y = (motor_y[0] - 5.0, motor_y[0])
    reach = (motor_y[0] - 30.0, motor_y[0])
    mount = feeder.mesh_object("sled_motor_mount", feeder.box((FRAME_X[1], motor_x[1]), plate_y, (FOOT_Z[0], ROD_Z + half)))
    feeder.join(mount, feeder.mesh_object("_mount_foot", feeder.box((FRAME_X[1], FRAME_X[1] + 5.0), reach, FOOT_Z)))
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
        feeder.cut(mount, feeder.axle_hole(f"sled_motor_screw_{hole}", at, (motor_y[0] - 6.0, motor_y[0] + 1.0), MOTOR["screw"]))
    for hole, y in enumerate((motor_y[0] - 24.0, motor_y[0] - 12.0)):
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
        outer = y[0] + 4.0 if side == "back" else y[1] - 4.0
        feeder.cut(
            idler, feeder.cutter("idler_screw", feeder.cylinder(IDLER_X, outer, (FOOT_Z[1] - 1, FOOT_Z[1] + 12.0), BRACKET_SCREW))
        )
        parts.append(idler)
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
            bpy.data.objects["rod_holder_0_left"],
            feeder.cutter(f"switch_screw_{hole}", feeder.cylinder(x, ROD_Y[0], (holder_top - 5.0, holder_top + 1.0), 1.8)),
        )
    return parts


def sorter_base_additions() -> tuple:
    """What the sorter needs inside the base: the deck's pin holes, the drive's bearings and bosses, the hood's bosses."""
    return feeder.pin_holes, feeder.drive_base_additions, feeder.hood_base_additions


def build_unlifted() -> dict[str, list[bpy.types.Object]]:
    """Builds every part in the lever feeder's coordinates, before the lift."""
    feeder.clear_scene()
    feeder.setup_units()
    parts = {"base": feeder.build_base(additions=sorter_base_additions()), **feeder.build_shared()}
    hood = bpy.data.objects["hood"]
    parts["gloss_led"] = [add_gloss_led_holder(hood)]
    parts.update({"cradles": build_cradles(), "motor_mount": build_motor_mount(), "motors": build_motors()})
    parts["frame"] = build_frame()
    parts.update({"tilt": build_tilt_board() + build_tilt_bracket(), "sled": build_sled(), "sled_drive": build_sled_drive()})
    return parts


def build() -> dict[str, list[bpy.types.Object]]:
    """Builds every part of the sorter and stands it on the table."""
    parts = build_unlifted()
    feeder.lift([part for group in parts.values() for part in group], LIFT)
    return parts


if __name__ == "__main__":
    build()
    feeder.export_parts(HERE / "print", PRINT_TURNS, NOT_PRINTED)
