"""Procedural static source assets and geometric acceptance checks."""
from math import sin, cos, tau
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import bpy
import bmesh


def mesh(name, vertices, faces, color):
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, [], faces)
    bm = bmesh.new()
    bm.from_mesh(data)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    if bm.calc_volume(signed=True) < 0:
        bmesh.ops.reverse_faces(bm, faces=list(bm.faces))
    bm.to_mesh(data)
    bm.free()
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    mat = bpy.data.materials.get(color[0]) or bpy.data.materials.new(color[0])
    mat.diffuse_color = (*color[1], 1)
    mat.roughness = .57
    mat.use_nodes = True
    shader = mat.node_tree.nodes.get("Principled BSDF")
    shader.inputs['Base Color'].default_value = mat.diffuse_color
    shader.inputs['Roughness'].default_value = .57
    data.materials.append(mat)
    return obj


def rings(name, rows, color, closed=False):
    n = len(rows[0])
    faces = []
    for i in range(len(rows) if closed else len(rows)-1):
        for j in range(n):
            k = (j+1)%n
            a, b = i*n, ((i+1)%len(rows))*n
            faces.append((a+j, a+k, b+k, b+j))
    if not closed:
        faces += [tuple(reversed(range(n))), tuple(range((len(rows)-1)*n,len(rows)*n))]
    return mesh(name, [v for row in rows for v in row], faces, color)


def torus():
    rows = []
    for i in range(18):
        u = tau*i/18
        row = []
        for j in range(12):
            v = tau*j/12
            r = 2.05 + .77*cos(v)
            row.append((r*cos(u), r*sin(u), .77*sin(v)))
        rows.append(row)
    rings("Torus", rows, ("Malachite", (.042,.36,.31)), True)


def torii():
    red = "Vermilion", (.77,.071,.023)
    ink = "Lacquer", (.018,.027,.046)
    gold = "Brass", (.94,.48,.092)
    stone = "Granite", (.24,.26,.29)

    def beam(name, span, z, h, depth, rise, color, cuts=16):
        sections = []
        for i in range(cuts+1):
            t = 2*i/cuts-1
            center = z + rise*t**4
            sections.append([(span*t, y*depth/2, center+s*h/2)
                             for y,s in ((-1,-1),(1,-1),(1,1),(-1,1))])
        rings(name, sections, color)

    for sign, side in [(-1,'West'),(1,'East')]:
        def column(label, low, high, r, color, cuts=1, sides=12):
            rows = []
            for i in range(cuts+1):
                z = low+(high-low)*i/cuts
                x = sign*(1.96-.049*z)
                radius = r*(1-.016*z)
                rows.append([(x+radius*cos(tau*j/sides), radius*sin(tau*j/sides), z)
                             for j in range(sides)])
            rings(side+' '+label, rows, color)
        column('foot',0,.23,.46,stone,sides=8)
        column('sleeve',.18,1.07,.335,ink,4)
        column('ring',1.025,1.135,.364,gold)
        column('post',.2,4.58,.287,red,15)
        column('collar',4.26,4.43,.38,ink)
        column('capital',4.4,4.57,.422,red)
    beam('Tie',2.65,3.42,.29,.26,0,red)
    beam('Lintel',3.08,4.64,.29,.59,.36,red)
    beam('Crown',3.25,4.89,.27,.8,.41,ink)
    beam('Ridge',3.29,5.045,.062,.84,.42,ink)
    beam('Strut',.16,4.02,1.16,.21,0,red,1)
    for name,w,h,depth,y,color in [('Frame',.28,.82,.115,-.155,gold),
                                     ('Tablet',.236,.73,.08,-.225,ink)]:
        beam(name,w,4.025,h,depth,0,color,1)
        bpy.data.objects[name].location.y = y
    beam('Seal',.09,4.025,.18,.04,0,gold,1)
    obj = bpy.data.objects['Seal']
    for v in obj.data.vertices:
        x,z = v.co.x, v.co.z-4.025
        v.co.x = (x-z)*.707107
        v.co.z = 4.025+(x+z)*.707107
    obj.location.y = -.275


def verify(name, objects):
    """Check the reopened sample against design landmarks in world space."""
    trees = {}
    for obj in objects:
        m = obj.data
        trees[obj.name] = BVHTree.FromPolygons([obj.matrix_world @ v.co for v in m.vertices],
                                                [p.vertices[:] for p in m.polygons])
    def ray(part, start, direction):
        return trees[part].ray_cast(start,direction)[0] is not None

    if name == 'torus':
        assert set(trees) == {'Torus'}
        for j in range(24):
            u = tau*j/24
            for r in (0,1,2.05):
                assert ray('Torus',(r*cos(u),r*sin(u),3),(0,0,-1)) == (r>1)
    else:
        assert len(trees) == 20, len(trees)
        for x in (-1.24,0,1.24):
            for z in (.35,1.6,3.12):
                assert not any(ray(p,(x,-2,z),(0,1,0)) for p in trees)
        for side in ('West','East'):
            for a,b in [('post','Tie'),('post','capital'),('capital','Lintel'),
                        ('post','sleeve'),('foot','sleeve')]:
                other = b if b[0].isupper() else side+' '+b
                assert trees[side+' '+a].overlap(trees[other]), (side,a,b)
        for a,b in [('Lintel','Crown'),('Strut','Tie'),('Strut','Lintel')]:
            assert trees[a].overlap(trees[b]), (a,b)
