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

LIFT = 115.0
PROFILE = 20.0
FRAME_X = (-40.0, 390.0)
FRAME_Y = (-8.0, 256.0)
BEAMS_X = ((-2.0, 18.0), (218.3, 238.3))
BEAM_Z = (-PROFILE, 0.0)
RAIL_Z = (-2 * PROFILE, -PROFILE)
FOOT_Z = (-LIFT, -LIFT + PROFILE)

CRADLE_WALL = 4.0
CRADLE_CLEARANCE = 0.3
CRADLE_TOP = 10.0
CRADLE_SCREW = 5.5
CRADLE_PLATE = 4.0
CRADLE_TAB = 9.3

MOTOR = {"size": 42.3, "length": 40.0, "pattern": 31.0, "boss": 22.0, "boss_height": 2.0, "shaft": 5.0,
         "shaft_length": 24.0, "screw": 3.4}
COUPLER = {"diameter": 19.0, "length": 25.0}
MOUNT_PLATE = 5.0
MOUNT_ARM = 4.0
MOUNT_GAP = 2.0
MOUNT_MARGIN = 3.0
COUPLER_Y = feeder.BASE_Y[1] + MOUNT_PLATE + MOUNT_GAP + COUPLER["length"] / 2
MOTOR_FACE_Y = COUPLER_Y + MOTOR["shaft_length"]
ROD_INNER_END = {"feed": feeder.FEED_BLOCK_Y[0] - 6.0, "field": feeder.FIELD_BLOCK_Y[0] - 6.0}

GLOSS_LED = {"diameter": 5.0, "hole": 6.0, "stop": 5.2, "stop_length": 1.0, "boss": 9.0, "length": 10.0}

BOUGHT_MATERIALS = {
    "aluminium": {"colour": (0.6, 0.62, 0.65, 1.0), "roughness": 0.35},
    "steel": {"colour": (0.25, 0.25, 0.27, 1.0), "roughness": 0.3},
}
NOT_PRINTED = ("o_ring", "profile", "nema", "coupler", "rod_", "led_")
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
    The aluminium frame under the deck: two feet across the machine at its ends, four posts, a rail
    along each side at the top and two beams across the rails. The base's left wall stands on the
    left beam; the right beam runs outside the base, so nothing crosses the strip below the output
    bay where cards drop, and the right cradle carries that side. The space between the rails and
    below the beams stays free for the bin sled, which runs under the whole deck.
    """
    back, front = (FRAME_Y[0], FRAME_Y[0] + PROFILE), (FRAME_Y[1] - PROFILE, FRAME_Y[1])
    ends = ((FRAME_X[0], FRAME_X[0] + PROFILE), (FRAME_X[1] - PROFILE, FRAME_X[1]))
    parts = []
    for index, x in enumerate(ends):
        parts.append(profile(f"foot_{index}", x, FRAME_Y, FOOT_Z))
        for side, y in (("back", back), ("front", front)):
            parts.append(profile(f"post_{index}_{side}", x, y, (FOOT_Z[1], RAIL_Z[0])))
    for side, y in (("back", back), ("front", front)):
        parts.append(profile(f"rail_{side}", FRAME_X, y, RAIL_Z))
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
        feeder.cut(left, feeder.mesh_object("_cut_cradle_screw", feeder.extrude_yz(
            feeder.circle_outline((y, (BEAM_Z[0] + BEAM_Z[1]) / 2), CRADLE_SCREW / 2, 32), (left_x[0] - 1, left_x[1] + 1))))
    wall_x = (feeder.BASE_X[1] + CRADLE_CLEARANCE, feeder.BASE_X[1] + CRADLE_CLEARANCE + CRADLE_WALL)
    right = feeder.mesh_object("cradle_right", feeder.box(wall_x, ends, (-CRADLE_PLATE, CRADLE_TOP)))
    feeder.join(right, feeder.mesh_object("_cradle_plate", feeder.box((wall_x[1] - 0.1, BEAMS_X[1][1]), ends,
                                                                      (BEAM_Z[1], BEAM_Z[1] + CRADLE_PLATE))))
    corner_hooks(right, (feeder.BASE_X[1] - 8.0, wall_x[0] + 0.1), low_y, high_y)
    tab_x = (feeder.BASE_X[1] - CRADLE_TAB, wall_x[0] + 0.1)
    bay = feeder.OUTPUT_Y
    for name, corners in (("low", [(tab_x[0], ends[0]), (tab_x[1], ends[0]), (tab_x[1], bay[0]), (tab_x[0], bay[0] - CRADLE_TAB)]),
                          ("high", [(tab_x[0], bay[1]), (tab_x[1], bay[1]), (tab_x[1], ends[1]), (tab_x[0], ends[1])])):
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
        feeder.cut(mount, feeder.cutter(f"rod_pass_{kind}", feeder.extrude_xz(
            feeder.teardrop_outline(centre, (feeder.SPACER_DIAMETER + 1) / 2), (back_plate[0] - 1, back_plate[1] + 1))))
        feeder.cut(mount, feeder.cutter(f"boss_{kind}", feeder.extrude_xz(
            feeder.teardrop_outline(centre, MOTOR["boss"] / 2 + 0.25), (front_plate[0] - 1, front_plate[1] + 1))))
        for hole, at in enumerate(motor_holes(centre)):
            feeder.cut(mount, feeder.axle_hole(f"motor_screw_{kind}_{hole}", at, (front_plate[0] - 1, front_plate[1] + 1),
                                               MOTOR["screw"]))
    for index, at in enumerate(feeder.BRACKET_SCREWS):
        feeder.cut(mount, feeder.axle_hole(f"mount_screw_{index}", at, (back_plate[0] - 1, back_plate[1] + 1),
                                           feeder.ROD_CLEARANCE))
        feeder.cut(mount, feeder.axle_hole(f"mount_access_{index}", at, (front_plate[0] - 1, front_plate[1] + 1), 6.5))
    weld(mount)
    return [mount]


def build_motors() -> list[bpy.types.Object]:
    """The two NEMA 17 motors, their couplers and the threaded rods from the inner bearing to the coupler."""
    parts = []
    half = MOTOR["size"] / 2
    for kind in ("feed", "field"):
        centre = feeder.axle(kind)
        body = feeder.box((centre[0] - half, centre[0] + half), (MOTOR_FACE_Y, MOTOR_FACE_Y + MOTOR["length"]),
                          (centre[1] - half, centre[1] + half))
        parts.append(bought(f"nema_{kind}", body, "steel"))
        parts.append(bought(f"coupler_{kind}", feeder.extrude_xz(feeder.circle_outline(centre, COUPLER["diameter"] / 2, 48),
                                                                 (COUPLER_Y - COUPLER["length"] / 2, COUPLER_Y + COUPLER["length"] / 2)),
                            "aluminium"))
        parts.append(bought(f"rod_{kind}", feeder.extrude_xz(feeder.circle_outline(centre, 1.5, 24),
                                                             (ROD_INNER_END[kind], COUPLER_Y)), "steel"))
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
    top, and its rim rests on a step just above the boss's face. The boss is flattened where it would reach into the translucent lip next to it. Returns
    the LED itself, shown in the scene.
    """
    led, aim = gloss_led_point()
    placement = (mathutils.Matrix.Translation((led.x, -led.y, led.z))
                 @ mathutils.Vector((aim.x, -aim.y, aim.z)).to_track_quat("-Z", "Y").to_matrix().to_4x4())

    def tube(name: str, diameter: float, length: float, start: float) -> bpy.types.Object:
        """A cylinder along the LED's axis, from `start` to `start + length` millimetres behind the LED's tip."""
        mesh = feeder.cylinder(0.0, 0.0, (start, start + length), diameter, 32)
        made = feeder.mesh_object(name, mesh)
        made.data.transform(placement)
        return made

    boss = tube("_gloss_boss", GLOSS_LED["boss"], GLOSS_LED["length"] + feeder.HOOD_PLATE / 2, 0.0)
    lip_face = feeder.HOOD_X[0] + feeder.HOOD_WALL + feeder.LIGHT_CHANNEL + feeder.LIGHT_LIP + 0.1
    feeder.cut(boss, feeder.cutter("gloss_lip_side", feeder.box((lip_face - 20, lip_face), feeder.HOOD_Y,
                                                                (feeder.DECK_TOP, feeder.hood_top() + 1))))
    feeder.join(hood, boss)
    feeder.cut(hood, tube("_cut_gloss_bore", GLOSS_LED["hole"], GLOSS_LED["length"] + feeder.HOOD_PLATE + 2,
                          GLOSS_LED["stop_length"]))
    feeder.cut(hood, tube("_cut_gloss_stop", GLOSS_LED["stop"], GLOSS_LED["stop_length"] + 1.1, -1.0))
    led_part = tube("led_gloss", GLOSS_LED["diameter"], 8.6, 0.0)
    led_part.data.materials[0] = feeder.material("translucent")
    return led_part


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
    return parts


def build() -> dict[str, list[bpy.types.Object]]:
    """Builds every part of the sorter and stands it on the table."""
    parts = build_unlifted()
    feeder.lift([part for group in parts.values() for part in group], LIFT)
    return parts


if __name__ == "__main__":
    build()
    feeder.export_parts(HERE / "print", PRINT_TURNS, NOT_PRINTED)
