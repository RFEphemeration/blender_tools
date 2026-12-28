import bpy
from mathutils import Vector
from .face_slide import FaceSlide
from .interactive import FaceLocalFit, PlaneDrag
from ..geometry.constraints import plane


class TranslationDrag(PlaneDrag):

    distance: bpy.props.FloatProperty(name="Distance", default=0.1, subtype='DISTANCE')

    hint = "Move left/right   "
    amount_property = "distance"

    def begin_drag(self, context):
        self.units_per_pixel = sum(e.calc_length() for e in self.face.edges) / (
            200 * len(self.face.edges))
        if isinstance(self, FaceSlide):
            self.track_normal(context, self.face.calc_center_median(), Vector(plane(self.face).normal))

    def set_amount(self, pixels):
        self.distance = pixels * self.units_per_pixel

    def readout(self):
        return f"Normal offset {self.distance:+.5g}"

    def target(self, face):
        return plane(face).translated(self.distance)


class FaceTranslate(FaceSlide, FaceLocalFit, TranslationDrag, bpy.types.Operator):
    bl_idname = "mesh.ngon_translate"
    bl_label = "Translate Face Along Normal"

    hint = "Drag along normal   Alt: adjacent edge or face   "

    def apply_normal(self, bm):
        self.bm = bm
        self.face = self.reference_face(bm)
        self.capture_geometry()
        if not self.try_amount(self.distance):
            self.restore()
            raise ValueError("Translation exceeds the available travel")
