"""Local cinematic 3D Shorts renderer inspired by the supplied reference."""
import json, math, random, re, sys, textwrap
from pathlib import Path
import bpy
from mathutils import Vector, Matrix


def mat(name, color, rough=0.3, metal=0.0, glow=0.0):
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*color, 1)
    m.use_nodes = True
    p = m.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value = (*color, 1)
    p.inputs["Roughness"].default_value = rough
    p.inputs["Metallic"].default_value = metal
    if glow:
        p.inputs["Emission Color"].default_value = (*color, 1)
        p.inputs["Emission Strength"].default_value = glow
    return m


def parent_to(obj, parent):
    obj.parent = parent
    return obj


def ball(name, loc, scale, material, parent):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=20, location=loc)
    o = bpy.context.object
    o.name = name
    o.scale = scale
    o.data.materials.append(material)
    bpy.ops.object.shade_smooth()
    return parent_to(o, parent)


def box(name, loc, dims, material, parent, bevel=0.06):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.object
    o.name = name
    o.dimensions = dims
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    o.data.materials.append(material)
    if bevel:
        b = o.modifiers.new("Soft manufactured edges", "BEVEL")
        b.width, b.segments = bevel, 3
        o.modifiers.new("Weighted normals", "WEIGHTED_NORMAL")
    return parent_to(o, parent)


def cyl(name, loc, radius, depth, material, parent, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=radius, depth=depth, location=loc, rotation=rot)
    o = bpy.context.object
    o.name = name
    o.data.materials.append(material)
    b = o.modifiers.new("Edge glints", "BEVEL")
    b.width, b.segments = min(radius * .16, .06), 3
    o.modifiers.new("Weighted normals", "WEIGHTED_NORMAL")
    return parent_to(o, parent)


def torus(name, radius, material, parent, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_torus_add(major_radius=radius, minor_radius=.045, location=(0, 0, 0), rotation=rot)
    o = bpy.context.object
    o.name = name
    o.data.materials.append(material)
    bpy.ops.object.shade_smooth()
    return parent_to(o, parent)


def text(body, name, camera, local, size, material, align="CENTER"):
    c = bpy.data.curves.new(name, "FONT")
    c.body, c.size, c.align_x, c.align_y = body, size, align, "CENTER"
    c.extrude = .001
    o = bpy.data.objects.new(name, c)
    bpy.context.collection.objects.link(o)
    o.parent, o.location = camera, local
    o.data.materials.append(material)
    return o


def visible(o, start, end):
    o.hide_render = True
    o.keyframe_insert(data_path="hide_render", frame=max(1, start-1))
    o.hide_render = False
    o.keyframe_insert(data_path="hide_render", frame=start)
    o.keyframe_insert(data_path="hide_render", frame=end-1)
    o.hide_render = True
    o.keyframe_insert(data_path="hide_render", frame=end)


def mentions(text_value, *terms):
    text_value=text_value.lower()
    return any(re.search(r"\b"+re.escape(term)+r"\b", text_value) for term in terms)


def make_axe(root, steel, wood):
    cyl("Walnut axe handle", (0, 0, 0), .13, 2.5, wood, root)
    verts=[(-.05,-.12,.6),(.35,-.12,1.05),(1.05,-.12,1.3),(.85,-.12,.55),(.5,-.12,.08),(.1,-.12,-.08),
           (-.05,.12,.6),(.35,.12,1.05),(1.05,.12,1.3),(.85,.12,.55),(.5,.12,.08),(.1,.12,-.08)]
    faces=[(0,1,2,3,4,5),(11,10,9,8,7,6),(0,6,7,1),(1,7,8,2),(2,8,9,3),(3,9,10,4),(4,10,11,5),(5,11,6,0)]
    mesh=bpy.data.meshes.new("Forged blade")
    mesh.from_pydata(verts,[],faces)
    mesh.materials.append(steel)
    o=bpy.data.objects.new("Forged steel axe head",mesh)
    bpy.context.collection.objects.link(o)
    o.parent=root
    b=o.modifiers.new("Machined edges","BEVEL"); b.width=.03; b.segments=2
    o.modifiers.new("Weighted normals","WEIGHTED_NORMAL")


def ellipsoid_between(name, a, b, radius, material, parent):
    a, b = Vector(a), Vector(b)
    o = ball(name, (a+b)*.5, (radius, (b-a).length*.62, radius), material, parent)
    o.rotation_euler = (b-a).to_track_quat("Y", "Z").to_euler()
    return o


def make_wielder(root, skin, cloth):
    """Close-cropped arm and torso add context to a handheld action prop."""
    ball("Wielder shoulder and chest", (-1.18,.42,-1.05), (1.08,.48,1.05), cloth, root)
    ellipsoid_between("Wielder upper arm", (-1.45,.02,-.82), (-.42,-.12,.42), .37, skin, root)
    ellipsoid_between("Wielder forearm", (-.48,-.15,.42), (-.08,-.36,.08), .30, skin, root)
    ball("Wielder gripping hand", (-.025,-.36,.11), (.31,.20,.31), skin, root)
    for i in range(4):
        z=.30-i*.13
        ellipsoid_between(f"Grip finger {i+1}", (.13,-.48,z), (.13,-.31,z-.11), .075, skin, root)
    ellipsoid_between("Grip thumb", (-.22,-.50,.16), (-.06,-.50,.34), .09, skin, root)


def import_hero_asset(path, root):
    if not path:
        return
    if path.lower().endswith(".blend"):
        with bpy.data.libraries.load(path, link=False) as (data_from, data_to):
            data_to.objects = list(data_from.objects)
        imported = [obj for obj in data_to.objects if obj is not None]
        for obj in imported:
            bpy.context.collection.objects.link(obj)
            world = obj.matrix_world.copy()
            obj.parent = root
            obj.matrix_parent_inverse = Matrix.Identity(4)
            obj.matrix_world = world
        if not imported:
            raise RuntimeError("The selected BLEND file contains no importable objects.")
        return
    if not hasattr(bpy.ops.import_scene, "gltf"):
        raise RuntimeError("This Blender install has no glTF importer enabled. Enable Blender's glTF 2.0 importer or remove the optional asset path.")
    before=set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    imported=[obj for obj in bpy.data.objects if obj not in before]
    if not imported:
        raise RuntimeError("Blender could not find any objects inside the selected GLB/GLTF file.")
    for obj in imported:
        world=obj.matrix_world.copy()
        obj.parent=root
        obj.matrix_parent_inverse=Matrix.Identity(4)
        obj.matrix_world=world


def build_prop(item, root, m):
    s=" ".join(str(item.get(k,"")) for k in ("visual","headline","narration")).lower()
    if "axe" in s or "hatchet" in s:
        make_axe(root,m["steel"],m["wood"])
    elif any(k in s for k in ("bullet","projectile")):
        cyl("Copper projectile",(-.3,0,0),.22,1.0,m["copper"],root,(0,math.pi/2,0))
        bpy.ops.mesh.primitive_cone_add(vertices=48,radius1=.22,radius2=0,depth=.42,location=(.41,0,0),rotation=(0,math.pi/2,0))
        o=bpy.context.object; o.name="Projectile tip"; o.data.materials.append(m["copper"]); o.parent=root
        cyl("Projectile base",(-.85,0,0),.225,.12,m["steel"],root,(0,math.pi/2,0))
    elif any(k in s for k in ("atom","electron","molecule")):
        ball("Glowing nucleus",(0,0,0),(.38,.38,.38),m["gold"],root)
        torus("Electron orbit A",1.05,m["cyan"],root,(math.radians(55),0,0))
        torus("Electron orbit B",1.05,m["copper"],root,(0,math.radians(55),math.radians(35)))
        ball("Electron",(.2,-.9,.25),(.14,.14,.14),m["white"],root)
    elif any(k in s for k in ("planet","earth","moon","mars")):
        ball("Planet",(0,0,0),(1.1,1.1,1.1),m["blue"],root)
        torus("Planet orbit",1.48,m["gold"],root,(math.radians(65),0,0))
        ball("Moon",(1.5,0,.2),(.2,.2,.2),m["white"],root)
    elif any(k in s for k in ("phone","smartphone","device","screen")):
        box("Device shell",(0,0,0),(1.2,.18,2.15),m["steel"],root,.13)
        box("Glass screen",(0,-.105,.05),(1.02,.025,1.78),m["blue"],root,.08)
        ball("Camera lens",(.3,-.14,.83),(.06,.02,.06),m["black"],root)
    elif any(k in s for k in ("ice","crystal","diamond","mineral")):
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2,radius=1,location=(0,0,0))
        o=bpy.context.object; o.name="Faceted crystal"; o.scale=(.8,.65,1.2); o.data.materials.append(m["cyan"]); o.parent=root
    elif any(k in s for k in ("coin","medal")):
        cyl("Machined gold coin",(0,0,0),.9,.2,m["gold"],root,(math.pi/2,0,0))
        bpy.ops.mesh.primitive_torus_add(major_radius=.72,minor_radius=.035,location=(0,-.12,0),rotation=(math.pi/2,0,0))
        o=bpy.context.object; o.name="Coin rim"; o.data.materials.append(m["copper"]); o.parent=root
    elif any(k in s for k in ("ball","sphere","bubble","water","drop")):
        ball("Polished sphere",(0,0,0),(1.05,1.05,1.05),m["blue"],root)
    else:
        ball("Concept core",(0,0,0),(.82,.82,.82),m["copper"],root)
        torus("Energy loop",1.22,m["cyan"],root,(math.radians(55),0,0))
        box("Floating concept tile",(1.35,0,.3),(.42,.32,.42),m["gold"],root)
        ball("Satellite element",(-1.25,0,-.2),(.28,.28,.28),m["white"],root)


def setup(cfg):
    bpy.ops.object.select_all(action="SELECT"); bpy.ops.object.delete(use_global=False)
    scene=bpy.context.scene
    engines=bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items.keys()
    scene.render.engine="BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engines else "BLENDER_EEVEE"
    width=int(cfg.get("resolution",720))
    if width not in (540,720,1080): width=720
    scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage=width,width*16//9,100
    scene.render.fps=int(cfg.get("fps",30))
    scene.render.image_settings.file_format="PNG"
    scene.render.image_settings.color_mode="RGB"
    scene.render.image_settings.color_depth="8"
    frame_dir=Path(cfg.get("frames",str(Path(cfg["output"]).with_suffix(""))+"_frames"))
    frame_dir.mkdir(parents=True,exist_ok=True)
    scene.render.filepath=str(frame_dir/"frame_")
    scene.view_settings.view_transform="AgX"
    if hasattr(scene,"eevee") and hasattr(scene.eevee,"taa_render_samples"): scene.eevee.taa_render_samples=int(cfg.get("samples",16))

    w=bpy.data.worlds.new("Cinematic blue studio") if not bpy.data.worlds else bpy.data.worlds[0]
    scene.world=w; w.use_nodes=True
    w.node_tree.nodes["Background"].inputs["Color"].default_value=(.19,.43,.73,1)
    w.node_tree.nodes["Background"].inputs["Strength"].default_value=.65

    bpy.ops.mesh.primitive_plane_add(size=200,location=(0,0,-1.92))
    floor=bpy.context.object; floor.name="Satin blue floor"; floor.data.materials.append(mat("Blue stage",(.075,.19,.43),.43,.12))
    grid=mat("Cyan grid",(.36,.78,.92),.28,.05,.20)
    def grid_line(name, a, b, z):
        curve=bpy.data.curves.new(name,"CURVE")
        curve.dimensions="3D"; curve.bevel_depth=.006; curve.bevel_resolution=1
        spline=curve.splines.new("POLY"); spline.points.add(1)
        spline.points[0].co=(a[0],a[1],0,1); spline.points[1].co=(b[0],b[1],0,1)
        curve.materials.append(grid)
        obj=bpy.data.objects.new(name,curve); bpy.context.collection.objects.link(obj); obj.location.z=z
    for x in range(-10,11): grid_line("Perspective grid",(x*.75,-2.5),(x*.75,13),-1.89)
    for i in range(18):
        y=-2.5+i*.9
        grid_line("Perspective grid",(-8,y),(8,y),-1.88)

    bpy.ops.object.camera_add(location=(0,-13.8,2.65)); cam=bpy.context.object
    cam.name="Vertical cinematic camera"; cam.rotation_euler=(Vector((0,0,0))-cam.location).to_track_quat("-Z","Y").to_euler()
    cam.data.type="PERSP"; cam.data.lens=68; scene.camera=cam
    cam.data.dof.use_dof=bool(cfg.get("dof",True))
    cam.data.dof.aperture_fstop=3.2

    def light(name,loc,power,color,size):
        bpy.ops.object.light_add(type="AREA",location=loc); o=bpy.context.object; o.name=name; o.data.energy=power; o.data.color=color; o.data.shape="DISK"; o.data.size=size
        o.rotation_euler=(Vector((0,0,0))-o.location).to_track_quat("-Z","Y").to_euler()
    light("Cool softbox",(-4,-6,6),1050,(.62,.82,1),5)
    light("Warm metal kicker",(4,-2,3),1350,(1,.52,.26),3)
    light("Blue rim",(0,3,5),1700,(.3,.62,1),3)

    m={"steel":mat("Brushed steel",(.18,.22,.29),.24,.82),"wood":mat("Walnut",(.28,.11,.045),.32,.05),
       "copper":mat("Polished copper",(.78,.25,.075),.22,.78),"gold":mat("Warm gold",(.95,.55,.12),.23,.72),
       "blue":mat("Deep enamel",(.055,.26,.74),.19,.35),"cyan":mat("Cyan glass",(.1,.72,.95),.18,.28,.16),
       "white":mat("Porcelain",(.86,.93,1),.23,.2),"black":mat("Lens black",(.008,.015,.027),.12,.35),
       "skin":mat("Warm skin",(.42,.20,.12),.42,.02),"cloth":mat("Dark leather clothing",(.045,.075,.12),.62,.02),
       "type":mat("White type",(.97,.985,1),.32,0,.45),"accent":mat("Orange accent",(1,.54,.19),.3,.08,.55),"panel":mat("Deep blue title plate",(.018,.055,.14),.36,.12),"brand_panel":mat("Muted rose watermark plate",(.31,.12,.19),.55,.02)}
    scenes=cfg.get("scenes",[])[:8]
    if not scenes: raise RuntimeError("No storyboard scenes were supplied.")
    topic_text=str(cfg.get("topic", "")).lower()
    fps=int(cfg.get("fps",30)); current=1; brand=str(cfg.get("brand","")).strip()[:28]
    hero_asset=str(cfg.get("assetPath", "")).strip()
    scene_assets=cfg.get("assetPaths", [])
    fragment_count=int(cfg.get("fragments",20))
    for i,item in enumerate(scenes):
        seconds=max(3,min(15,int(item.get("duration",5)))); start=current; end=start+seconds*fps
        root=bpy.data.objects.new(f"Scene {i+1} hero",None); bpy.context.collection.objects.link(root)
        scene_asset=str(scene_assets[i]).strip() if i < len(scene_assets) else ""
        active_asset=scene_asset or hero_asset
        if active_asset:
            import_hero_asset(active_asset,root)
        else:
            build_prop(item,root,m)
        words=topic_text+" "+" ".join(str(item.get(k,"")) for k in ("visual","narration","headline")).lower()
        if not active_asset and ("axe" in words or "hatchet" in words):
            make_wielder(root,m["skin"],m["cloth"])
        if ("axe" in words or "hatchet" in words) and any(k in words for k in ("bullet","projectile")):
            role=str(item.get("story_role","HOOK" if i==0 else "MECHANISM" if i==2 else "ANSWER" if i==3 else "SETUP")).upper()
            shot=bpy.data.objects.new(f"Scene {i+1} projectile",None); bpy.context.collection.objects.link(shot)
            cyl("Copper projectile",(-.3,0,0),.22,1.0,m["copper"],shot,(0,math.pi/2,0))
            bpy.ops.mesh.primitive_cone_add(vertices=48,radius1=.22,radius2=0,depth=.42,location=(.41,0,0),rotation=(0,math.pi/2,0))
            nose=bpy.context.object; nose.name="Projectile tip"; nose.data.materials.append(m["copper"]); nose.parent=shot
            cyl("Projectile base",(-.85,0,0),.225,.12,m["steel"],shot,(0,math.pi/2,0))
            if role in ("HOOK","MECHANISM"):
                hit=min(end-1,start+fps*2); shot.location=(-3.5,0,1.05); shot.keyframe_insert(data_path="location",frame=start)
                shot.location=(-2.7,0,1.05); shot.keyframe_insert(data_path="location",frame=start+fps)
                shot.location=(-.72,0,1.05); shot.keyframe_insert(data_path="location",frame=hit)
            else:
                shot.location=(-.72 if role=="ANSWER" else -2.7,0,1.05); shot.keyframe_insert(data_path="location",frame=start)
            for prop in [shot,*shot.children_recursive]: visible(prop,start,end)
        for prop in [root, *root.children_recursive]: visible(prop,start,end)
        animation_text=str(item.get("animation","" )).lower()
        action_text=words+" "+animation_text
        impact=(str(item.get("story_role","")).upper()=="MECHANISM" and any(k in action_text for k in ("axe","hatchet","bullet","projectile"))) or mentions(action_text,"impact","hit","break","shatter","smash","collision","crash","explode")
        root.rotation_euler=(0,0,-.08); root.keyframe_insert(data_path="rotation_euler",frame=start)
        root.rotation_euler=(0,0,-.12); root.keyframe_insert(data_path="rotation_euler",frame=min(end-1,start+fps//2))
        recoil=min(end-1,start+fps*2) if impact else start+max(2,seconds*fps//2)
        root.rotation_euler=(.20 if impact else .12,0,.11); root.keyframe_insert(data_path="rotation_euler",frame=recoil)
        final_turn=math.tau if mentions(action_text,"spin","full rotation") else .2 if mentions(action_text,"orbit","rotate") else .04
        root.rotation_euler=(0,0,final_turn); root.keyframe_insert(data_path="rotation_euler",frame=end-1)
        root.location=(0,0,.05); root.keyframe_insert(data_path="location",frame=start)
        lift=.45 if mentions(action_text,"rise","lift","float","launch") else -.38 if mentions(action_text,"drop","fall","descend") else -.08
        root.location=(0,0,lift); root.keyframe_insert(data_path="location",frame=end-1)
        words=topic_text+" "+" ".join(str(item.get(k,"")) for k in ("visual","narration","headline")).lower()
        if impact:
            rng=random.Random(410+i)
            fragment_material=m["steel"] if "axe" in words or "metal" in words else m["copper"]
            for j in range(fragment_count):
                x,z=rng.uniform(-.7,.7),rng.uniform(-.4,.6); impact_frame=min(end-2,start+fps*2)
                frag=box(f"Impact fragment {i+1}-{j+1}",(x,-.05,z),(.1,.12,.1),fragment_material,None,.012)
                frag.location=(x,-.05,z); frag.keyframe_insert(data_path="location",frame=impact_frame)
                frag.location=(x+rng.uniform(-2,2),-.05,z+rng.uniform(-1.4,1.7)); frag.rotation_euler=tuple(rng.uniform(-3,3) for _ in range(3))
                frag.keyframe_insert(data_path="location",frame=min(end-1,impact_frame+fps)); frag.keyframe_insert(data_path="rotation_euler",frame=min(end-1,impact_frame+fps))
                visible(frag,impact_frame,end)
        header=box(f"Header plate {i+1}",(0,1.22,-6.12),(4.05,.54,.05),m["panel"],cam,.04)
        title=text(textwrap.fill(str(item.get("headline","THE KEY IDEA")).upper()[:36],width=18),f"Headline {i+1}",cam,(0,1.20,-6.06),.12,m["type"])
        caption_text=textwrap.fill(str(item.get("caption") or item.get("narration",""))[:88],width=40)
        caption_plate=box(f"Caption plate {i+1}",(0,-1.40,-6.12),(4.05,.72,.05),m["panel"],cam,.04)
        cap=text(caption_text,f"Caption {i+1}",cam,(0,-1.38,-6.06),.105,m["type"])
        for o in (header,title,caption_plate,cap): visible(o,start,end)
        if brand:
            mark_plate=box(f"Brand plate {i+1}",(-.92,1.44,-6.12),(2.72,.48,.045),m["brand_panel"],cam,.02)
            mark=text(brand.upper(),f"Channel brand {i+1}",cam,(-2.20,1.44,-6.05),.075,m["type"],"LEFT")
            visible(mark_plate,start,end); visible(mark,start,end)
        camera_text=(str(item.get("camera",""))+" "+str(item.get("visual",""))).lower()
        move_text=str(item.get("camera_move","slow push-in")).lower()
        distance=5.8 if any(k in camera_text for k in ("extreme macro","extreme close","macro")) else 7.7 if any(k in camera_text for k in ("close-up","close up","tight close")) else 10.3 if "medium" in camera_text else 14.0 if "wide" in camera_text else 8.5
        height=-.5 if "low angle" in camera_text or "worm's-eye" in camera_text else 2.4 if any(k in camera_text for k in ("high angle","overhead","top-down")) else 1.0
        side=-distance*.58 if "left side" in camera_text or "profile" in camera_text else distance*.58 if "right side" in camera_text else .28
        base=Vector((side,-distance,height)); target=Vector((0,0,.05))
        cam.data.lens=68
        cam.data.dof.focus_object=root
        cam.location=base; cam.rotation_euler=(target-cam.location).to_track_quat("-Z","Y").to_euler()
        cam.keyframe_insert(data_path="location",frame=start); cam.keyframe_insert(data_path="rotation_euler",frame=start); cam.data.keyframe_insert(data_path="lens",frame=start)
        direction=(target-base).normalized()
        if "locked" in move_text or "static" in move_text: end_cam=base
        elif "orbit" in move_text or "arc" in move_text: end_cam=base+Vector((.65,.1,.08))
        elif "lateral" in move_text or "track" in move_text or "slide" in move_text: end_cam=base+Vector((.48,0,.03))
        else: end_cam=base-direction*.55
        cam.location=end_cam; cam.rotation_euler=(target-cam.location).to_track_quat("-Z","Y").to_euler()
        cam.keyframe_insert(data_path="location",frame=end-1); cam.keyframe_insert(data_path="rotation_euler",frame=end-1); cam.data.keyframe_insert(data_path="lens",frame=end-1)
        current=end
    scene.frame_start=1; scene.frame_end=current-1; scene.frame_set(1)


def main():
    args=sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
    if len(args)!=1: raise SystemExit("Expected JSON config after --")
    cfg=json.loads(Path(args[0]).read_text(encoding="utf-8"))
    setup(cfg)
    bpy.ops.render.render(animation=True)


if __name__=="__main__": main()
