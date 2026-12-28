"""
Export the Blender digital twin to frontend/interior.glb for the dashboard.

    blender -b assets/solarsunlive.blend --python tools/export_house_glb.py -- frontend/interior.glb

Needs Blender 4.x or newer (the supplied .blend was saved in Blender 5.2). What it does:
  * removes 3D text objects (they contain fixed demo numbers; the dashboard draws LIVE values instead)
  * adds a blank "Live display" plane in front of the 'Energy metrics panel' board - the dashboard paints
    the live readings onto it
  * exports a GLB (modifiers applied, no camera/lights)

The dashboard animates these objects/materials BY NAME - keep them if you edit the model:
    material 'Solar panel blue'              -> solar panels glow with generation
    material 'Lamp shade'                    -> living-room lamp (Living Room channel r1)
    material 'TV screen and dark details'    -> living-room TV    (Living Room channel r1)
    object   'Energy metrics panel'          -> board; plane 'Live display' is placed at its front face
To move the live display, change the board / W, H, cx, cz, y values below.
"""
import bpy, bmesh, sys
D = bpy.data

for o in [o for o in D.objects if o.type == 'FONT']:
    D.objects.remove(o, do_unlink=True)

W, H = 2.45, 2.55                 # display size (m)
cx, cz, y = 5.55, 2.20, -0.004    # centre x, centre height, distance in front of the board face (Blender -Y)
if "Live display" not in D.objects:
    me = D.meshes.new("Live display mesh")
    bm = bmesh.new()
    v = [bm.verts.new(p) for p in ((-W/2, -H/2, 0), (W/2, -H/2, 0), (W/2, H/2, 0), (-W/2, H/2, 0))]
    f = bm.faces.new(v)
    uv = bm.loops.layers.uv.new("UVMap")
    for loop, uvc in zip(f.loops, ((0, 0), (1, 0), (1, 1), (0, 1))):
        loop[uv].uv = uvc
    bm.to_mesh(me); bm.free()
    disp = D.objects.new("Live display", me)
    bpy.context.scene.collection.objects.link(disp)
    disp.location = (cx, y, cz)
    disp.rotation_euler = (1.5707963, 0, 0)
    mat = D.materials.new("Live display")
    mat.use_nodes = True
    b = mat.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (0.02, 0.05, 0.08, 1)
    b.inputs["Roughness"].default_value = 0.4
    me.materials.append(mat)

for o in bpy.context.scene.objects: o.select_set(False)
out = sys.argv[-1]
bpy.ops.export_scene.gltf(filepath=out, export_format='GLB', export_apply=True, export_cameras=False,
                          export_lights=False, export_yup=True, export_texcoords=True, export_normals=True,
                          export_materials='EXPORT', export_extras=False)
print("EXPORTED", out)
