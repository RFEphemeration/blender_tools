bl_info = {
    "name": "N-Gon Planar Modeling",
    "author": "Robinson Farrar",
    "version": (0, 1, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Edit Mode > Planar Modeling",
    "category": "Mesh",
}


def register():
    import bpy
    from .operators.repair import RepairIsland
    from .operators.face_translate import FaceTranslate
    from .operators.face_rotate import FaceRotate
    from .operators.face_rotate_topology import FaceRotateTopology, FaceTranslateTopology
    from .operators.edge_transform import EdgeMove, EdgeRotate, EdgeMoveTopology, EdgeRotateTopology
    from .operators.face_merge import FaceMerge
    from .operators.transfer_normal import TransferNormal
    from .operators.dissolve import DissolveVertex, DissolveEdge
    from .operators.planarize import MakePlanar, ConnectCorners
    from .operators.slide_cut import SlideCut
    from .operators.vertex_slide import VertexSlide
    from .operators.vertex_grab import VertexMove, VertexMoveTopology
    from .operators.vertex_rip_merge import VertexRipMerge, VertexMerge
    from .operators.simplify import Simplify, SimplifySettings, CleanPlanes
    from .operators.brush import BrushSettings, PlanarBrush
    from .ui.menus import NGON_MT_tools, menu
    from .ui.panels import NGON_PT_tools, NGON_PT_native, NGON_PT_brush
    from .ui import shortcuts, status

    global classes
    classes = (RepairIsland, FaceTranslate, FaceTranslateTopology, FaceRotate, FaceRotateTopology,
               EdgeMove, EdgeMoveTopology, EdgeRotate, EdgeRotateTopology, FaceMerge, TransferNormal, MakePlanar, ConnectCorners,
               DissolveVertex, DissolveEdge, SlideCut, VertexSlide,
               VertexMove, VertexMoveTopology,
               VertexRipMerge, VertexMerge, Simplify, SimplifySettings, CleanPlanes, BrushSettings, PlanarBrush, NGON_MT_tools, NGON_PT_tools,
               NGON_PT_brush, NGON_PT_native,
               shortcuts.PlanarShortcut)
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.ngon_brush = bpy.props.PointerProperty(type=BrushSettings)
    bpy.types.VIEW3D_MT_edit_mesh.append(menu)
    shortcuts.register()
    status.register()


def unregister():
    import bpy
    import importlib
    import sys
    from .ui.menus import menu
    from .ui import shortcuts, status
    status.unregister()
    shortcuts.unregister()
    del bpy.types.WindowManager.ngon_brush
    bpy.types.VIEW3D_MT_edit_mesh.remove(menu)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

    # Blender reloads the entry point. Drop only our children so register()
    # imports a fresh dependency tree, including any new nested modules.
    prefix = __name__ + "."
    for name in tuple(sys.modules):
        if name.startswith(prefix):
            del sys.modules[name]
            child = name[len(prefix):]
            if "." not in child:
                globals().pop(child, None)
    importlib.invalidate_caches()
