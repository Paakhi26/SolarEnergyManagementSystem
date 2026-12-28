
import bpy
import math
from mathutils import Vector

# ============================================================
# SOLAR HOUSE DIGITAL TWIN - BLENDER 5.2
# Real editable 3D geometry, not an imported render image
# ============================================================

# -------------------- RESET SCENE ----------------------------

bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)

for datablocks in (
    bpy.data.materials,
    bpy.data.curves,
    bpy.data.cameras,
    bpy.data.lights,
):
    pass

# -------------------- MATERIALS ------------------------------

def make_material(name, color, metallic=0.0,
                  roughness=0.55, emission=0.0):

    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1.0)
    mat.use_nodes = True

    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness

    if emission > 0:
        bsdf.inputs["Emission Color"].default_value = (*color, 1.0)
        bsdf.inputs["Emission Strength"].default_value = emission

    return mat


white = make_material("Bright Ivory Walls", (0.93, 0.91, 0.83))
trim = make_material("Clean White Roof Trim", (1.0, 0.98, 0.92))
floor_mat = make_material("Honey Oak Floor", (0.72, 0.40, 0.17))
wood = make_material("Warm Natural Wood", (0.48, 0.22, 0.08))
light_wood = make_material("Light Oak Furniture", (0.72, 0.46, 0.23))
roof_mat = make_material("Silver Grey Roof", (0.60, 0.66, 0.69), 0.35)
solar_mat = make_material("Dark Blue Solar Cells", (0.012, 0.055, 0.12), 0.65, 0.25)
solar_line = make_material("Solar Cell Grid", (0.28, 0.48, 0.62), 0.45)
black = make_material("TV Black", (0.008, 0.012, 0.018), 0.25, 0.16)
metal = make_material("Brushed Silver Metal", (0.48, 0.52, 0.55), 0.65)
cream = make_material("Cream Sofa Fabric", (0.93, 0.83, 0.68))
cushion_mat = make_material("Sage Green Cushions", (0.22, 0.38, 0.20))
glass = make_material("Blue Window Glass", (0.22, 0.60, 0.78), 0.1, 0.2)
grass = make_material("Bright Green Grass", (0.12, 0.42, 0.10))
soil = make_material("Garden Soil Edge", (0.16, 0.12, 0.08))
leaf_mat = make_material("Plant Leaves", (0.08, 0.38, 0.10))
pot_mat = make_material("Terracotta Pots", (0.65, 0.25, 0.10))
door_mat = make_material("Natural Wooden Door", (0.40, 0.20, 0.08))
white_metal = make_material("AC White Plastic", (0.96, 0.96, 0.91))
lamp_glow = make_material("Warm Glowing Lights", (1.0, 0.65, 0.20), emission=5.0)
ceiling_white = make_material("Ceiling Fan White", (0.92, 0.92, 0.86))
rug_mat = make_material("Warm Beige Rug", (0.80, 0.68, 0.49))

# -------------------- OBJECT HELPERS -------------------------

def cube(name, loc, scale, mat, rotation=(0, 0, 0), bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = scale

    bpy.ops.object.transform_apply(
        location=False, rotation=False, scale=True
    )

    obj.rotation_euler = rotation

    if mat:
        obj.data.materials.append(mat)

    if bevel > 0:
        mod = obj.modifiers.new("Soft Rounded Edges", "BEVEL")
        mod.width = bevel
        mod.segments = 3

        obj.modifiers.new("Weighted Corner Normals", "WEIGHTED_NORMAL")

    return obj


def uv_sphere(name, loc, scale, mat):
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=20, ring_count=12, location=loc
    )
    obj = bpy.context.object
    obj.name = name
    obj.scale = scale
    bpy.ops.object.transform_apply(
        location=False, rotation=False, scale=True
    )
    obj.data.materials.append(mat)
    bpy.ops.object.shade_smooth()
    return obj


def cylinder(name, loc, radius, depth, mat, rotation=(0, 0, 0)):
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=32, radius=radius, depth=depth,
        location=loc, rotation=rotation
    )
    obj = bpy.context.object
    obj.name = name
    obj.data.materials.append(mat)
    bevel = obj.modifiers.new("Smooth Edges", "BEVEL")
    bevel.width = 0.025
    bevel.segments = 2
    obj.modifiers.new("Weighted Normals", "WEIGHTED_NORMAL")
    return obj


def make_light(name, loc, color, power, size=3.0):
    data = bpy.data.lights.new(name, "AREA")
    data.energy = power
    data.color = color
    data.shape = "DISK"
    data.size = size

    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = loc
    return obj


# -------------------- GARDEN BASE ----------------------------

cube("Garden Soil Platform", (0, 0, -0.25), (11, 9, 0.30), soil)
cube("Bright Green Lawn", (0, 0, -0.075), (10.8, 8.8, 0.08), grass)

# -------------------- HOUSE FLOOR -----------------------------

cube("White Foundation", (0, 0, 0.12), (8.0, 6.5, 0.24), trim)
cube("Warm Wooden Interior Floor", (0, 0, 0.28), (7.7, 6.2, 0.12), floor_mat)

# House dimensions:
# Width: 7.7; depth: 6.2; wall height: 3.25
# Front is Y = -3.1 and intentionally open for inspection.

# -------------------- HOUSE WALLS -----------------------------

cube("Back Wall", (0, 3.02, 1.95), (7.7, 0.18, 3.35), white)
cube("Left Wall", (-3.76, 0, 1.95), (0.18, 6.1, 3.35), white)
cube("Right Wall", (3.76, 0, 1.95), (0.18, 6.1, 3.35), white)

# Front side pillars preserve the open cutaway view
cube("Front Left Pillar", (-3.76, -3.0, 1.90), (0.18, 0.20, 3.3), trim)
cube("Front Right Pillar", (3.76, -3.0, 1.90), (0.18, 0.20, 3.3), trim)

# -------------------- PITCHED ROOF ----------------------------

ridge_z = 5.05
eave_z = 3.62
half_width = 4.15
roof_depth = 6.8

roof_angle = math.atan2(ridge_z - eave_z, half_width)
roof_length = math.sqrt(half_width**2 + (ridge_z - eave_z)**2)

# The left and right roof panels rotate around Y
left_roof = cube(
    "Left Sloping Roof",
    (-half_width / 2, 0, (ridge_z + eave_z) / 2),
    (roof_length, roof_depth, 0.16),
    roof_mat,
    rotation=(0, -roof_angle, 0)
)

right_roof = cube(
    "Right Sloping Roof",
    (half_width / 2, 0, (ridge_z + eave_z) / 2),
    (roof_length, roof_depth, 0.16),
    roof_mat,
    rotation=(0, roof_angle, 0)
)

# Bright roof edge trims
cube(
    "Left Roof Edge Trim",
    (-half_width / 2, -3.43, (ridge_z + eave_z) / 2),
    (roof_length + 0.12, 0.10, 0.13),
    trim, rotation=(0, -roof_angle, 0)
)

cube(
    "Right Roof Edge Trim",
    (half_width / 2, -3.43, (ridge_z + eave_z) / 2),
    (roof_length + 0.12, 0.10, 0.13),
    trim, rotation=(0, roof_angle, 0)
)

# Roof ridge
cube("Roof Ridge Cap", (0, 0, ridge_z + 0.08),
     (0.16, 6.85, 0.16), trim)

# -------------------- ROOFTOP SOLAR PANELS --------------------

# Four solar panels arranged on the right slope
for i in range(4):
    x = 0.45 + i * 0.82
    y = -0.30

    panel = cube(
        f"Solar Panel {i+1}",
        (x, y, 4.56 + (x / half_width) * 0.68),
        (0.78, 2.75, 0.075),
        solar_mat,
        rotation=(0, roof_angle, 0),
        bevel=0.025
    )

    # Fine visible cell lines
    for row in range(1, 5):
        yy = y - 1.375 + row * 0.55
        cube(
            f"Panel {i+1} Cell Row {row}",
            (x, yy, 4.56 + (x / half_width) * 0.68 + 0.045),
            (0.74, 0.012, 0.009),
            solar_line,
            rotation=(0, roof_angle, 0)
        )

    for col in range(1, 3):
        xx = x - 0.39 + col * 0.26
        cube(
            f"Panel {i+1} Cell Column {col}",
            (xx, y, 4.56 + (x / half_width) * 0.68 + 0.05),
            (0.012, 2.70, 0.009),
            solar_line,
            rotation=(0, roof_angle, 0)
        )

# -------------------- ROOFTOP BATTERY AND ESP MODULE ---------
# These are visible 3D demonstration components, not electrical simulations.
battery_mat = make_material("Rooftop Battery Blue", (0.12, 0.34, 0.72), 0.25, 0.32)
esp_mat = make_material("ESP32 Controller Green", (0.08, 0.55, 0.28), 0.15, 0.38)
label_white = make_material("Component Label White", (0.96, 0.98, 1.0), emission=0.3)
left_slope_angle = roof_angle
# Place components on the otherwise open left roof slope.
battery_x = -2.55
battery_z = ridge_z - abs(battery_x) * math.tan(left_slope_angle) + 0.22
cube("Rooftop Solar Battery", (battery_x, -0.25, battery_z),
     (0.95, 0.72, 0.38), battery_mat,
     rotation=(0, -left_slope_angle, 0), bevel=0.08)
cube("Battery Terminal", (battery_x, -0.25, battery_z + 0.22),
     (0.24, 0.20, 0.06), metal, bevel=0.02)
esp_x = -3.45
esp_z = ridge_z - abs(esp_x) * math.tan(left_slope_angle) + 0.18
cube("Rooftop ESP32 Data Module", (esp_x, 0.80, esp_z),
     (0.62, 0.42, 0.14), esp_mat,
     rotation=(0, -left_slope_angle, 0), bevel=0.035)
# Small antenna makes the communications module easier to identify.
cylinder("ESP32 Antenna", (esp_x + 0.18, 0.80, esp_z + 0.22),
         0.025, 0.34, metal)

# -------------------- WINDOW ON LEFT WALL --------------------

# Window faces outward on the left wall, with blue glass
cube("Left Window Glass", (-3.65, -0.70, 2.15),
     (0.035, 1.65, 1.45), glass)

# Window frame
for z in (1.40, 2.90):
    cube("Window Horizontal Frame", (-3.61, -0.70, z),
         (0.10, 1.82, 0.09), trim)

for y in (-1.58, 0.18):
    cube("Window Vertical Frame", (-3.61, y, 2.15),
         (0.10, 0.09, 1.60), trim)

cube("Window Centre Divider", (-3.59, -0.70, 2.15),
     (0.10, 0.055, 1.45), trim)

# -------------------- BACK WINDOW -----------------------------

cube("Back Window Glass", (-2.25, 2.91, 2.35),
     (1.35, 0.035, 1.30), glass)

for z in (1.68, 3.02):
    cube("Back Window Frame", (-2.25, 2.87, z),
         (1.55, 0.09, 0.08), trim)

for x in (-3.03, -1.47):
    cube("Back Window Frame", (x, 2.87, 2.35),
         (0.08, 0.09, 1.42), trim)

cube("Back Window Divider", (-2.25, 2.85, 2.35),
     (0.055, 0.08, 1.30), trim)

# -------------------- WOODEN DOOR ----------------------------

cube("Wooden Entrance Door", (2.55, 2.88, 1.65),
     (1.10, 0.10, 2.70), door_mat, bevel=0.025)

cube("Door Frame Left", (1.96, 2.80, 1.65),
     (0.09, 0.12, 2.85), trim)

cube("Door Frame Right", (3.14, 2.80, 1.65),
     (0.09, 0.12, 2.85), trim)

cube("Door Frame Top", (2.55, 2.80, 3.08),
     (1.27, 0.12, 0.10), trim)

uv_sphere("Door Handle", (2.92, 2.78, 1.55),
          (0.065, 0.055, 0.065), metal)

# -------------------- LIVING ROOM RUG ------------------------

cube("Beige Living Room Rug", (0.0, -0.65, 0.37),
     (4.4, 2.8, 0.035), rug_mat, bevel=0.04)

# -------------------- SOFA ------------------------------------

cube("Sofa Base", (-1.45, 1.05, 0.68),
     (2.65, 0.95, 0.35), cream, bevel=0.12)

cube("Sofa Backrest", (-1.45, 1.48, 1.15),
     (2.65, 0.23, 0.92), cream, bevel=0.12)

for x in (-2.68, -0.22):
    cube("Sofa Armrest", (x, 1.02, 0.95),
         (0.25, 1.0, 0.70), cream, bevel=0.12)

# Separate sofa seat cushions
for x in (-2.15, -1.45, -0.75):
    cube("Sofa Seat Cushion", (x, 0.82, 0.89),
         (0.67, 0.68, 0.17), cream, bevel=0.09)

# Decorative pillows
for x in (-2.30, -0.60):
    cube("Green Sofa Pillow", (x, 1.29, 1.28),
         (0.42, 0.20, 0.42), cushion_mat,
         rotation=(0.10, 0.12, 0.12), bevel=0.07)

# -------------------- COFFEE TABLE ----------------------------

cylinder("Coffee Table Top", (0.0, -0.65, 0.83),
         0.76, 0.12, light_wood)

for x, y in ((-0.48, -0.95), (0.48, -0.95),
             (-0.48, -0.35), (0.48, -0.35)):
    cube("Coffee Table Leg", (x, y, 0.60),
         (0.09, 0.09, 0.45), wood,
         rotation=(0, 0.10, 0.10))

# Small table plant
cylinder("Coffee Table Plant Pot", (0, -0.65, 0.96),
         0.12, 0.18, pot_mat)

for i in range(5):
    a = i * 2 * math.pi / 5
    uv_sphere("Table Plant Leaf",
              (0.10 * math.cos(a), -0.65 + 0.10 * math.sin(a), 1.12),
              (0.09, 0.07, 0.17), leaf_mat)

# -------------------- ARMCHAIR -------------------------------

cube("Armchair Seat", (1.55, -0.45, 0.82),
     (1.0, 0.88, 0.22), cream, bevel=0.12)

cube("Armchair Back", (1.55, -0.02, 1.20),
     (1.0, 0.20, 0.88), cream, bevel=0.12)

for x in (1.07, 2.03):
    cube("Armchair Arm", (x, -0.43, 1.02),
         (0.12, 0.80, 0.30), light_wood, bevel=0.05)

for x in (1.18, 1.92):
    for y in (-0.72, -0.17):
        cube("Armchair Leg", (x, y, 0.57),
             (0.065, 0.065, 0.40), wood)

# -------------------- TV CABINET AND TV ----------------------

cube("TV Cabinet Top", (2.0, 2.15, 0.95),
     (2.30, 0.62, 0.13), light_wood, bevel=0.04)

cube("TV Cabinet Body", (2.0, 2.20, 0.68),
     (2.25, 0.52, 0.43), wood, bevel=0.035)

cube("TV Cabinet White Drawer", (1.55, 1.925, 0.68),
     (0.75, 0.035, 0.32), trim, bevel=0.02)

cube("TV Screen", (1.92, 2.48, 1.72),
     (1.65, 0.12, 1.03), black, bevel=0.035)

cube("TV Stand", (1.92, 2.48, 1.17),
     (0.50, 0.30, 0.07), metal)

# -------------------- WALL-MOUNTED AIR CONDITIONER ------------

cube("Air Conditioner Body", (2.55, 2.70, 3.05),
     (1.50, 0.35, 0.45), white_metal, bevel=0.10)

cube("AC Front Vent", (2.55, 2.50, 2.91),
     (1.20, 0.035, 0.07), metal)

cube("AC Status Light", (3.08, 2.47, 3.09),
     (0.12, 0.02, 0.025), lamp_glow)

# -------------------- CEILING FAN -----------------------------

# Fan centre below the roof ridge
cylinder("Fan Ceiling Mount", (0.0, -0.15, 3.65),
         0.12, 0.18, metal)

cylinder("Fan Motor", (0.0, -0.15, 3.48),
         0.19, 0.25, black)

# Four visible fan blades
for i in range(4):
    a = i * math.pi / 2
    blade = cube(
        f"Ceiling Fan Blade {i+1}",
        (0.48 * math.cos(a), -0.15 + 0.48 * math.sin(a), 3.48),
        (0.88, 0.18, 0.055),
        black,
        rotation=(0, 0, a),
        bevel=0.045
    )

# Fan can be animated later by adding rotation keyframes.

# -------------------- CEILING LIGHTS -------------------------

for x, y in ((-2.0, -1.65), (0.0, 1.0), (2.0, -1.3)):
    cylinder("Ceiling Light Trim", (x, y, 3.48),
             0.22, 0.08, trim)

    uv_sphere("Glowing Ceiling Light", (x, y, 3.40),
              (0.20, 0.20, 0.08), lamp_glow)

# Warm light illuminating the actual interior
make_light("Warm Ceiling Light", (0.0, -0.1, 3.20),
           (1.0, 0.72, 0.43), 450, 4.0)

make_light("Living Room Fill Light", (-2.0, 0.0, 2.8),
           (1.0, 0.76, 0.53), 220, 3.0)

make_light("Interior Front Light", (1.0, -2.0, 2.5),
           (1.0, 0.82, 0.62), 180, 3.0)

# -------------------- FLOOR LAMP ------------------------------

cylinder("Floor Lamp Base", (-3.0, 0.25, 0.47),
         0.20, 0.08, metal)

cylinder("Floor Lamp Stand", (-3.0, 0.25, 1.15),
         0.035, 1.35, wood)

uv_sphere("Floor Lamp Shade", (-3.0, 0.25, 1.88),
          (0.30, 0.30, 0.27), lamp_glow)

make_light("Floor Lamp Warm Glow", (-3.0, 0.25, 1.90),
           (1.0, 0.65, 0.32), 110, 1.5)

# -------------------- WALL ART -------------------------------

cube("Wall Art Frame", (-1.1, 2.84, 2.65),
     (0.68, 0.08, 0.82), wood)

cube("Wall Art Canvas", (-1.1, 2.79, 2.65),
     (0.56, 0.025, 0.70), trim)

# Simple decorative plant shape on the canvas
for i in range(3):
    uv_sphere("Wall Art Leaf",
              (-1.1 + (i - 1) * 0.12, 2.76, 2.70 + i * 0.08),
              (0.08, 0.025, 0.15), leaf_mat)

# -------------------- GARDEN PLANTS ---------------------------

for px, py in ((-4.4, -2.8), (-4.25, 2.5),
               (4.3, -2.8), (4.35, 2.4),
               (-3.8, -3.7), (3.8, -3.7)):

    cylinder("Garden Plant Pot", (px, py, 0.13),
             0.22, 0.30, pot_mat)

    cylinder("Plant Stem", (px, py, 0.55),
             0.035, 0.60, leaf_mat)

    for i in range(6):
        a = i * 2 * math.pi / 6

        uv_sphere(
            "Garden Plant Leaf",
            (px + 0.22 * math.cos(a),
             py + 0.22 * math.sin(a),
             0.65 + 0.08 * math.sin(a * 2)),
            (0.14, 0.12, 0.22), leaf_mat
        )

# -------------------- STUDIO WORLD ----------------------------

world = bpy.data.worlds.new("Bright Teal Studio Background")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (
    0.025, 0.16, 0.19, 1.0
)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.55
bpy.context.scene.world = world

# -------------------- EXTERIOR LIGHTING -----------------------

make_light("Large Softbox", (1.0, -6.0, 9.0),
           (1.0, 0.88, 0.74), 1300, 7.0)

make_light("Cool Roof Fill", (-6.0, 1.0, 7.0),
           (0.63, 0.82, 1.0), 900, 6.0)

make_light("Front Fill", (5.0, -5.0, 5.0),
           (1.0, 0.93, 0.80), 650, 5.0)

# -------------------- CAMERA ----------------------------------

bpy.ops.object.camera_add(location=(11.5, -15.5, 9.0))
camera = bpy.context.object
camera.name = "Digital Twin Inspection Camera"

target = Vector((0.0, 0.0, 2.1))
direction = target - camera.location
camera.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
camera.data.lens = 48
bpy.context.scene.camera = camera

# -------------------- RENDER SETTINGS ------------------------

scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.samples = 32

# Denoising for a cleaner preview
scene.cycles.use_denoising = True

scene.render.resolution_x = 1400
scene.render.resolution_y = 1050
scene.render.resolution_percentage = 100

scene.view_settings.view_transform = 'AgX'
scene.view_settings.look = 'AgX - Medium High Contrast'
scene.view_settings.exposure = 0.4
scene.view_settings.gamma = 1.0

# -------------------- SELECT HOUSE AND FINISH -----------------

bpy.ops.object.select_all(action='DESELECT')

# Start the viewport in material preview mode
for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type == 'VIEW_3D':
            area.spaces.active.shading.type = 'MATERIAL'

print("SOLAR HOUSE DIGITAL TWIN CREATED SUCCESSFULLY")
print("All house components are editable 3D objects.")
print("Rotate, zoom, select, and inspect the house in the viewport.")

# -------------------- OPTIONAL WEB EXPORT --------------------
# Save the Blender project (.blend) in the SolarSure_Full_Starter root folder
# before running this export. It writes a GLB that the dashboard can load.
# To use the newly generated house in the dashboard, replace frontend/interior.glb.
try:
    bpy.ops.export_scene.gltf(
        filepath="//frontend/interior.glb",
        export_format="GLB",
        export_apply=True,
    )
    print("Exported web model to frontend/interior.glb")
except Exception as exc:
    print("GLB export skipped. Save the .blend in project root and export manually:", exc)
