# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
#      *     *       *                 *       *       *         *    #
#  *      //   ) )      *        *       //    ) ) //   ) )           #
#        //___/ /  //  ___   *    __ *  //    / / //___/ /     *      #
#   *   / __  (   // //___) ) //   ) ) //    / / / ___ (              #
#      //    ) ) // //       //   / / //    / / //   | |   *      *   #
#     //____/ / // ((____   //   / / //____/ / //    | |              #
# BlenDR - Blender scripts to work with R* RAGE/openFormat file types #
# 2024 - 2027 SpicyBung                                               #
# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.

# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
# BlenDR - GTA IV Model Properties                                  #
# 2024 - 2026 SpicyBung                                                #
# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

import math
import os

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup

from ...oFOps.IV.iv_skeleton_export import make_skeleton


DETAIL_LEVELS = (
    ('0', 'High', 'Use the highest detail model'),
    ('1', 'Medium', 'Use the medium detail model'),
    ('2', 'Low', 'Use the low detail model'),
    ('3', 'Very Low', 'Use the lowest detail model'),
)

DETAIL_NAMES = ('high', 'med', 'low', 'vlow')
DETAIL_VALUES = {'high': 0, 'med': 1, 'medium': 1, 'low': 2, 'vlow': 3,
                 '0': 0, '1': 1, '2': 2, '3': 3}


#######################################################
def getDetailLevel(settings):
    obj = settings.id_data
    value = obj.get('openiv_lod', obj.get('blendr_lod', 0))
    return DETAIL_VALUES.get(str(value).lower(), 0)


#######################################################
def setDetailLevel(settings, value):
    obj = settings.id_data
    value = int(value)
    if value < 0 or value >= len(DETAIL_NAMES):
        return
    obj['blendr_lod'] = value
    if 'openiv_lod' in obj:
        obj['openiv_lod'] = DETAIL_NAMES[value]


#######################################################
def getDrawDistance(settings):
    obj = settings.id_data
    value = obj.get('blendr_lod_distance', obj.get('openiv_lod_distance', 9999.0))
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 9999.0
    return value if math.isfinite(value) and value >= 0 else 9999.0


#######################################################
def setDrawDistance(settings, value):
    obj = settings.id_data
    obj['blendr_lod_distance'] = float(value)
    if 'openiv_lod_distance' in obj:
        obj['openiv_lod_distance'] = float(value)


#######################################################
def getModelNumber(settings):
    return int(settings.id_data.get('blendr_model_index', 0))


#######################################################
def setModelNumber(settings, value):
    settings.id_data['blendr_model_index'] = int(value)


#######################################################
def getPartNumber(settings):
    return int(settings.id_data.get('blendr_geometry_index', 0))


#######################################################
def setPartNumber(settings, value):
    settings.id_data['blendr_geometry_index'] = int(value)


#######################################################
def getSeparatePart(settings):
    return 'blendr_geometry_index' in settings.id_data


#######################################################
def setSeparatePart(settings, value):
    obj = settings.id_data
    if value and 'blendr_geometry_index' not in obj:
        obj['blendr_geometry_index'] = 0
    elif not value and 'blendr_geometry_index' in obj:
        del obj['blendr_geometry_index']


#######################################################
def getBoneNumber(settings):
    return int(settings.id_data.get('blendr_model_bone_index', 0))


#######################################################
def setBoneNumber(settings, value):
    settings.id_data['blendr_model_bone_index'] = int(value)


#######################################################
def findArmature(obj):
    if obj.parent and obj.parent.type == 'ARMATURE':
        return obj.parent
    return next((modifier.object for modifier in obj.modifiers
                 if modifier.type == 'ARMATURE' and modifier.object and
                 modifier.object.type == 'ARMATURE'), None)


#######################################################
def isArmature(settings, obj):
    return obj is not None and obj.type == 'ARMATURE'


#######################################################
def getRigidBone(settings):
    obj = settings.id_data
    rig = findArmature(obj)
    if rig is None:
        return ''
    try:
        indices = make_skeleton(rig)['index_by_name']
        index = int(obj.get('blendr_model_bone_index', 0))
    except (ValueError, TypeError, IndexError):
        return ''
    return next((name for name, number in indices.items() if number == index), '')


#######################################################
def setRigidBone(settings, name):
    obj = settings.id_data
    rig = findArmature(obj)
    if rig is None or not name:
        return
    try:
        indices = make_skeleton(rig)['index_by_name']
    except (ValueError, TypeError, IndexError):
        return
    if name in indices:
        # The name may change later, so keep the bone's actual index.
        obj['blendr_model_bone_index'] = indices[name]


#######################################################
class BLENDR_PG_wdr_object(PropertyGroup):
    detail_level: EnumProperty(
        name='Detail Level', items=DETAIL_LEVELS, get=getDetailLevel, set=setDetailLevel,
        description='Choose which detail level contains this mesh')
    draw_distance: FloatProperty(
        name='Draw Distance', min=0.0, default=9999.0, get=getDrawDistance, set=setDrawDistance,
        description='Distance at which this detail level is shown')
    model_number: IntProperty(
        name='Model Number', min=0, get=getModelNumber, set=setModelNumber,
        description='Meshes from the same source and model number belong to the same model')
    part_number: IntProperty(
        name='Part Number', min=0, get=getPartNumber, set=setPartNumber,
        description='Order of this mesh within its model')
    separate_part: BoolProperty(
        name='Keep as Separate Part', get=getSeparatePart, set=setSeparatePart,
        description='Keep this mesh separate from other meshes using the same material')
    bone_number: IntProperty(
        name='Bone Number', min=0, max=255, get=getBoneNumber, set=setBoneNumber,
        description='Bone number used by a rigid model attached to an armature')
    rigid_bone: StringProperty(
        name='Bone', get=getRigidBone, set=setRigidBone,
        description='Choose the bone that this rigid mesh follows')
    skeleton_source: PointerProperty(
        name='Skeleton Source', type=bpy.types.Object, poll=isArmature,
        description='Choose an imported IV armature with the same bone IDs, order and parents')


#######################################################
class BLENDR_PG_wdr_scene(PropertyGroup):
    import_detail: EnumProperty(
        name='Detail Level', items=DETAIL_LEVELS, default='0',
        description='Choose which detail level to import')
    flip_uv: BoolProperty(
        name='Flip UV Vertically', default=False,
        description='Flip the vertical UV coordinate while importing')
    change_detail: BoolProperty(name='Detail Level', default=True)
    detail_level: EnumProperty(name='Detail Level', items=DETAIL_LEVELS, default='0')
    change_distance: BoolProperty(name='Draw Distance', default=False)
    draw_distance: FloatProperty(name='Draw Distance', min=0.0, default=9999.0)
    change_model: BoolProperty(name='Model Number', default=False)
    model_number: IntProperty(name='Model Number', min=0, default=0)


#######################################################
class BLENDR_OT_apply_wdr_settings(Operator):
    bl_idname = 'blendr.apply_wdr_settings'
    bl_label = 'Apply to Selected Meshes'
    bl_description = 'Apply the checked settings to the selected mesh objects'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.blendr_wdr_scene
        objects = [obj for obj in context.selected_objects if obj.type == 'MESH']
        if not objects:
            self.report({'ERROR'}, 'Select at least one mesh')
            return {'CANCELLED'}
        if not (settings.change_detail or settings.change_distance or settings.change_model):
            self.report({'ERROR'}, 'Choose at least one setting to apply')
            return {'CANCELLED'}

        # Change only the settings that were checked.
        for obj in objects:
            target = obj.blendr_wdr_object
            if settings.change_detail:
                target.detail_level = settings.detail_level
            if settings.change_distance:
                target.draw_distance = settings.draw_distance
            if settings.change_model:
                target.model_number = settings.model_number
        self.report({'INFO'}, 'Updated {} meshes'.format(len(objects)))
        return {'FINISHED'}


#######################################################
class BLENDR_PT_scene_wdr(Panel):
    bl_label = 'BlenDR'
    bl_idname = 'BLENDR_PT_scene_wdr'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'scene'

    def draw(self, context):
        layout = self.layout
        settings = context.scene.blendr_wdr_scene

        # Keep the import settings next to the import button.
        box = layout.box()
        box.label(text='GTA IV Models')
        box.prop(settings, 'import_detail')
        box.prop(settings, 'flip_uv')
        row = box.row(align=True)
        operator = row.operator('import_scene.wdr_reader', text='Import WDR')
        operator.lod = settings.import_detail
        operator.flip_v = settings.flip_uv
        row.operator('export_scene.blendr_wdr', text='Export WDR')

        box = layout.box()
        box.label(text='Selected Meshes')
        row = box.row(align=True)
        row.prop(settings, 'change_detail', text='')
        options = row.row(align=True)
        options.enabled = settings.change_detail
        options.prop(settings, 'detail_level')
        row = box.row(align=True)
        row.prop(settings, 'change_distance', text='')
        options = row.row(align=True)
        options.enabled = settings.change_distance
        options.prop(settings, 'draw_distance')
        row = box.row(align=True)
        row.prop(settings, 'change_model', text='')
        options = row.row(align=True)
        options.enabled = settings.change_model
        options.prop(settings, 'model_number')
        box.operator(BLENDR_OT_apply_wdr_settings.bl_idname, text='Apply to Selected')


#######################################################
class BLENDR_PT_object_wdr(Panel):
    bl_label = 'BlenDR'
    bl_idname = 'BLENDR_PT_object_wdr'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'object'

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == 'MESH'

    def draw(self, context):
        obj = context.object
        settings = obj.blendr_wdr_object
        layout = self.layout
        layout.label(text='GTA IV Model')
        layout.prop(settings, 'detail_level')
        layout.prop(settings, 'draw_distance')
        layout.prop(settings, 'model_number')
        layout.prop(settings, 'separate_part')
        if settings.separate_part:
            layout.prop(settings, 'part_number')

        rig = findArmature(obj)
        if rig:
            layout.label(text='Armature: ' + rig.name, icon='ARMATURE_DATA')
            weighted = bool(obj.get('blendr_model_skinned') or obj.get('blendr_has_skin_data') or
                            (obj.vertex_groups and any(modifier.type == 'ARMATURE' for modifier in obj.modifiers)))
            layout.label(text='Skin: Weighted' if weighted else 'Skin: Rigid')
            if not weighted:
                layout.prop_search(settings, 'rigid_bone', rig.data, 'bones', text='Bone')
                if not settings.rigid_bone:
                    layout.label(text='Check the armature and bone number', icon='ERROR')
        elif obj.get('blendr_missing_skeleton'):
            layout.label(text='Armature could not be imported', icon='ERROR')

        box = layout.box()
        box.label(text='Mesh Details')
        row = box.row(align=True)
        row.label(text='Vertices: {}'.format(len(obj.data.vertices)))
        row.label(text='Faces: {}'.format(len(obj.data.polygons)))
        source = obj.get('blendr_source', '')
        if source:
            # Show the source name without changing the stored path.
            source_name = os.path.basename(str(source).replace('\\', '/'))
            box.label(text='Source: ' + source_name, icon='FILE')
        if 'blendr_source_vertex_count' in obj:
            box.label(text='Original vertices: {}'.format(obj['blendr_source_vertex_count']))


#######################################################
class BLENDR_PT_armature_wdr(Panel):
    bl_label = 'BlenDR'
    bl_idname = 'BLENDR_PT_armature_wdr'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'object'

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == 'ARMATURE'

    def draw(self, context):
        layout = self.layout
        layout.label(text='GTA IV Skeleton')
        layout.prop(context.object.blendr_wdr_object, 'skeleton_source')
        layout.label(text='Bone IDs, order and parents must match')


#######################################################
class BLENDR_PT_bone_wdr(Panel):
    bl_label = 'BlenDR'
    bl_idname = 'BLENDR_PT_bone_wdr'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'bone'

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == 'ARMATURE' and context.bone is not None

    def draw(self, context):
        bone = context.bone
        settings = bone.blendr_wdr_bone
        layout = self.layout
        layout.label(text='GTA IV Bone')
        automatic = False
        for name, key, label in (('id', 'blendr_bone_id', 'Bone ID'),
                                 ('index', 'blendr_bone_index', 'Bone Number'),
                                 ('mirror', 'blendr_bone_mirror_index', 'Mirror Bone Number')):
            if key in bone and not settings.is_property_set(name):
                layout.prop(bone, '["{}"]'.format(key), text=label)
            else:
                layout.prop(settings, name, text=label)
                automatic = True
        if automatic:
            layout.label(text='-1 uses the original or automatic value')
        if context.object.get('blendr_skeleton_structure'):
            layout.label(text='Changing IDs or bone order can prevent export', icon='INFO')


#######################################################
class BLENDR_OT_mark_iv_light(Operator):
    bl_idname = 'blendr.mark_iv_light'
    bl_label = 'Use as GTA IV Light'
    bl_description = 'Add the GTA IV light settings to this light'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj is not None and obj.type == 'LIGHT' and obj.data.type in {'POINT', 'SPOT'}

    def execute(self, context):
        from .effects import mark_light
        mark_light(context.object)
        return {'FINISHED'}


#######################################################
class BLENDR_PT_object_effect(Panel):
    bl_label = 'BlenDR'
    bl_idname = 'BLENDR_PT_object_effect'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'object'

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj is not None and obj.type == 'EMPTY' and bool(obj.get('blendr_iv_2dfx'))

    def draw(self, context):
        obj = context.object
        layout = self.layout
        layout.label(text='GTA IV 2DFX')
        layout.prop(obj, '["blendr_2dfx_model"]', text='Model')
        layout.prop(obj, '["blendr_2dfx_type"]', text='Type')
        for key in sorted(obj.keys()):
            if key.startswith('blendr_2dfx_'):
                number, separator, field = key[len('blendr_2dfx_'):].partition('_')
                if not number.isdigit() or not separator:
                    continue
                label = 'Value ' + number if field == 'value' else field.replace('_', ' ').title()
                layout.prop(obj, '["{}"]'.format(key), text=label)


#######################################################
class BLENDR_PT_light_wdr(Panel):
    bl_label = 'BlenDR'
    bl_idname = 'BLENDR_PT_light_wdr'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'data'

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj is not None and obj.type == 'LIGHT' and obj.data.type in {'POINT', 'SPOT'}

    def draw(self, context):
        obj = context.object
        layout = self.layout
        layout.label(text='GTA IV Light')
        if not obj.get('blendr_iv_light'):
            layout.operator(BLENDR_OT_mark_iv_light.bl_idname)
            return

        # Show the original light values without changing their units.
        fields = (
            ('blendr_iv_light_distance', 'Distance'),
            ('blendr_iv_light_range', 'Range'),
            ('blendr_iv_light_hotspot', 'Hotspot'),
            ('blendr_iv_light_falloff', 'Falloff'),
            ('blendr_iv_light_corona_size', 'Corona Size'),
            ('blendr_iv_light_corona_power', 'Corona Power'),
            ('blendr_iv_light_alpha', 'Alpha'),
            ('blendr_iv_light_draw_distance_div4', 'Draw Distance / 4'),
            ('blendr_iv_light_corona_hash', 'Corona Hash'),
            ('blendr_iv_light_luminescence_hash', 'Luminescence Hash'),
            ('blendr_iv_light_bone_id', 'Bone ID'),
            ('blendr_iv_light_flags', 'Flags'),
        )
        for key, label in fields:
            if key in obj:
                layout.prop(obj, '["{}"]'.format(key), text=label)


classes = (
    BLENDR_PG_wdr_object,
    BLENDR_PG_wdr_scene,
    BLENDR_OT_apply_wdr_settings,
    BLENDR_OT_mark_iv_light,
    BLENDR_PT_scene_wdr,
    BLENDR_PT_object_wdr,
    BLENDR_PT_armature_wdr,
    BLENDR_PT_bone_wdr,
    BLENDR_PT_object_effect,
    BLENDR_PT_light_wdr,
)


#######################################################
def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.blendr_wdr_scene = PointerProperty(type=BLENDR_PG_wdr_scene)
    bpy.types.Object.blendr_wdr_object = PointerProperty(type=BLENDR_PG_wdr_object)


#######################################################
def unregister():
    del bpy.types.Object.blendr_wdr_object
    del bpy.types.Scene.blendr_wdr_scene
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
