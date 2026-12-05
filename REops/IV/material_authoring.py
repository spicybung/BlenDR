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

import copy
import json
import math

import bpy
from bpy.props import EnumProperty, IntProperty
from bpy.types import Menu, Operator, Panel

from ...RELib.IV.shader_metadata import validate_shader_description
from ...RELib.IV.author_shader_defaults import get_shader_layout


#######################################################
# Add editable settings from an imported material to a new material.
#######################################################
def setup_material(material, source):
    if source is None or source == material:
        raise ValueError('Choose a different imported IV material.')
    description = copy.deepcopy(validate_shader_description(source.get('blendr_source_material')))
    if 'shader_flags' not in description:
        raise ValueError('The source material is missing its shader flags. Reimport the model.')
    header = ('shader_name', 'shader_path', 'shader_index', 'shader_hash', 'shader_flags',
              'draw_bucket', 'parameter_count', 'parameter_types')
    groups = {}
    for name, fields in (
        ('parameter_values', ('parameter_index', 'parameter_hash', 'parameter_type', 'values', 'value_bits')),
        ('texture_references', ('parameter_index', 'parameter_hash', 'texture_name', 'texture_source_name')),
        ('unbound_texture_parameters', ('parameter_index', 'parameter_hash')),
    ):
        groups[name] = [{key: item[key] for key in fields if key in item} for item in description.get(name, [])]
    description = {key: description[key] for key in header}
    description.update(groups)
    for key in list(material.keys()):
        if key.startswith('blendr_iv_value_'):
            del material[key]
    prepare_values(material, description)
    material['blendr_iv_layout_confirmed'] = False
    layouts = set()
    for obj in bpy.data.objects:
        if obj.type != 'MESH' or not any(slot.material == source for slot in obj.material_slots):
            continue
        try:
            declaration = json.loads(obj.data.get('blendr_vertex_format', '{}'))
            semantics = {int(item['semantic']) for item in declaration['elements']}
        except (ValueError, TypeError, KeyError):
            continue
        layouts.add((len(semantics.intersection(range(6, 14))), 14 in semantics))
    if len(layouts) == 1:
        material['blendr_iv_uv_count'], material['blendr_iv_has_tangent'] = next(iter(layouts))
        material['blendr_iv_layout_confirmed'] = True


#######################################################
def prepare_values(material, description):
    if 'blendr_iv_uv_count' not in material:
        material['blendr_iv_uv_count'] = 1
        material['blendr_iv_has_tangent'] = False
    for field in ('shader_name', 'shader_path', 'shader_index', 'shader_hash', 'shader_flags', 'draw_bucket'):
        value = description[field]
        if field in ('shader_hash', 'shader_flags') and value >= 0x80000000:
            value -= 0x100000000
        material['blendr_iv_' + field] = value
    for item in description.get('parameter_values', []):
        values = item.get('values')
        if values is None or any(not math.isfinite(float(value)) for value in values):
            continue
        key = 'blendr_iv_value_{}'.format(item['parameter_index'])
        material[key] = list(values) if len(values) <= 4 else ' '.join(repr(float(value)) for value in values)
    for item in description.get('texture_references', []):
        index = item['parameter_index']
        material['blendr_iv_value_{}'.format(index)] = item.get('texture_source_name') or item.get('texture_name', '')
        material['blendr_iv_embed_{}'.format(index)] = False
        material['blendr_iv_image_{}'.format(index)] = ''
        # A new material names its own texture; it does not reuse image bytes.
        item['embedded'] = False
    for item in description.get('unbound_texture_parameters', []):
        index = item['parameter_index']
        material['blendr_iv_value_{}'.format(index)] = ''
        material['blendr_iv_embed_{}'.format(index)] = False
        material['blendr_iv_image_{}'.format(index)] = ''
    for item in description.get('parameter_values', []) + description.get('texture_references', []) + description.get('unbound_texture_parameters', []):
        value = item['parameter_hash']
        material['blendr_iv_hash_{}'.format(item['parameter_index'])] = value - 0x100000000 if value >= 0x80000000 else value
    material['blendr_iv_material_settings'] = json.dumps(description)


#######################################################
# Read values from the material each time it is exported.
#######################################################
def read_authored_material(material):
    try:
        description = validate_shader_description(material['blendr_iv_material_settings'])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError('The IV material settings are invalid: {}'.format(error)) from error
    for field in ('shader_name', 'shader_path', 'shader_index', 'shader_hash', 'shader_flags', 'draw_bucket'):
        key = 'blendr_iv_' + field
        if key in material:
            value = material[key]
            description[field] = (int(value) & 0xFFFFFFFF) if field in ('shader_hash', 'shader_flags') else value
    for item in description.get('parameter_values', []) + description.get('texture_references', []) + description.get('unbound_texture_parameters', []):
        key = 'blendr_iv_hash_{}'.format(item['parameter_index'])
        if key in material:
            item['parameter_hash'] = int(material[key]) & 0xFFFFFFFF
    for item in description.get('parameter_values', []):
        key = 'blendr_iv_value_{}'.format(item['parameter_index'])
        if key not in material:
            continue
        value = material[key]
        try:
            values = [float(part) for part in value.replace(';', ' ').split()] if isinstance(value, str) else [float(part) for part in value]
        except (ValueError, TypeError) as error:
            raise ValueError('Invalid value for shader parameter {}.'.format(item['parameter_index'])) from error
        if len(values) != item['parameter_type'] * 4 or not all(math.isfinite(value) for value in values):
            raise ValueError('Shader parameter {} has an invalid number of values.'.format(item['parameter_index']))
        item['values'] = values
        item['value_bits'] = None
    textures = {item['parameter_index']: item for item in description.get('texture_references', [])}
    unbound = {item['parameter_index']: item for item in description.get('unbound_texture_parameters', [])}
    for index in set(textures) | set(unbound):
        key = 'blendr_iv_value_{}'.format(index)
        if key not in material:
            continue
        name = str(material[key]).strip()
        previous = textures.get(index) or unbound[index]
        if (not name or name.lower() == 'null') and material.get('blendr_iv_embed_{}'.format(index), False):
            raise ValueError('Enter a name for embedded texture {}.'.format(index))
        if name and name.lower() != 'null':
            reference = {'parameter_index': index, 'parameter_hash': previous['parameter_hash'],
                         'texture_name': name, 'texture_source_name': name, 'embedded': False}
            if material.get('blendr_iv_embed_{}'.format(index), False):
                image = bpy.data.images.get(material.get('blendr_iv_image_{}'.format(index), ''))
                if image is None or not image.packed_file:
                    raise ValueError('Choose a packed DDS image for texture {}.'.format(index))
                if image.is_dirty:
                    raise ValueError('Save and pack the edited image before exporting.')
                data = bytes(image.packed_file.data)
                from .openformat_wdr_material import read_openformat_dds
                reference.update(read_openformat_dds(material, index, data=data))
                pixels = data[128:]
                if image.get('blendr_alpha_preview'):
                    if reference['format_code'] != 21 or any(value != 255 for channel in range(3) for value in pixels[channel::4]):
                        raise ValueError('The alpha preview has colour data that cannot be saved in A8.')
                    pixels = pixels[3::4]
                    reference['format_code'] = 28
                    reference['row_stride'] = reference['width']
                reference['embedded'] = True
                reference['pixel_data'] = pixels
            textures[index] = reference
            unbound.pop(index, None)
        else:
            unbound[index] = {'parameter_index': index, 'parameter_hash': previous['parameter_hash']}
            textures.pop(index, None)
    description['texture_references'] = [textures[index] for index in sorted(textures)]
    description['unbound_texture_parameters'] = [unbound[index] for index in sorted(unbound)]
    return validate_shader_description(description)


#######################################################
class MATERIAL_OT_blendr_copy_iv_shader(Operator):
    bl_idname = 'material.blendr_copy_iv_shader'
    bl_label = 'Copy IV Shader Settings'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            material = getattr(context, 'material', None) or (context.object.active_material if context.object else None)
            if material is None:
                raise ValueError('Choose a material first.')
            source = bpy.data.materials.get(material.blendr_wdr_drawable.source_material)
            setup_material(material, source)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


#######################################################
class MATERIAL_OT_blendr_new_iv_shader(Operator):
    bl_idname = 'material.blendr_new_iv_shader'
    bl_label = 'Create IV Shader Settings'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            material = getattr(context, 'material', None) or (context.object.active_material if context.object else None)
            if material is None:
                raise ValueError('Choose a material first.')
            settings = material.blendr_wdr_drawable
            preset = getattr(settings, 'shaders_' + settings.shader_category)
            description = get_shader_layout(preset)
            for key in list(material.keys()):
                if key.startswith(('blendr_iv_hash_', 'blendr_iv_value_')):
                    del material[key]
            material['blendr_iv_uv_count'] = 1
            material['blendr_iv_has_tangent'] = preset in ('gta_normal.sps', 'gta_normal_spec.sps')
            material['blendr_iv_layout_confirmed'] = True
            prepare_values(material, description)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


#######################################################
class MATERIAL_OT_blendr_add_iv_parameter(Operator):
    bl_idname = 'material.blendr_add_iv_parameter'
    bl_label = 'Add Shader Parameter'
    bl_options = {'REGISTER', 'UNDO'}
    kind: EnumProperty(name='Type', items=(('0', 'Texture', ''), ('1', 'Vector', ''), ('4', 'Matrix', ''), ('6', '6 Vectors', ''), ('14', '14 Vectors', ''), ('15', '15 Vectors', ''), ('16', '16 Vectors', '')), default='1')

    def execute(self, context):
        try:
            material = getattr(context, 'material', None) or (context.object.active_material if context.object else None)
            if material is None:
                raise ValueError('Choose a material first.')
            if any(material.get(key) for key in material.keys() if key.startswith('blendr_iv_embed_')):
                raise ValueError('Turn off embedded textures before changing the parameter list.')
            description = read_authored_material(material)
            index = description['parameter_count']
            if index >= 256:
                raise ValueError('A shader can contain at most 256 parameters.')
            kind = int(self.kind)
            description['parameter_count'] += 1
            description['parameter_types'].append(kind)
            if kind:
                description['parameter_values'].append({'parameter_index': index, 'parameter_hash': 0, 'parameter_type': kind, 'values': [0.0] * (kind * 4)})
            else:
                description['unbound_texture_parameters'].append({'parameter_index': index, 'parameter_hash': 0})
            prepare_values(material, description)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


#######################################################
class MATERIAL_OT_blendr_remove_iv_parameter(Operator):
    bl_idname = 'material.blendr_remove_iv_parameter'
    bl_label = 'Remove Shader Parameter'
    bl_options = {'REGISTER', 'UNDO'}
    index: IntProperty(min=0)

    def execute(self, context):
        try:
            material = getattr(context, 'material', None) or (context.object.active_material if context.object else None)
            if material is None:
                raise ValueError('Choose a material first.')
            if any(material.get(key) for key in material.keys() if key.startswith('blendr_iv_embed_')):
                raise ValueError('Turn off embedded textures before changing the parameter list.')
            description = read_authored_material(material)
            index = self.index
            if index >= description['parameter_count']:
                raise ValueError('The shader parameter is missing.')
            description['parameter_count'] -= 1
            del description['parameter_types'][index]
            for name in ('parameter_values', 'texture_references', 'unbound_texture_parameters'):
                items = [item for item in description.get(name, []) if item['parameter_index'] != index]
                for item in items:
                    if item['parameter_index'] > index:
                        item['parameter_index'] -= 1
                description[name] = items
            for key in list(material.keys()):
                if key.startswith(('blendr_iv_hash_', 'blendr_iv_value_')):
                    del material[key]
            prepare_values(material, description)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


#######################################################
class MATERIAL_OT_blendr_move_iv_parameter(Operator):
    bl_idname = 'material.blendr_move_iv_parameter'
    bl_label = 'Move Shader Parameter'
    bl_options = {'REGISTER', 'UNDO'}
    index: IntProperty(min=0)
    direction: IntProperty(default=1, min=-1, max=1)

    def execute(self, context):
        try:
            material = getattr(context, 'material', None) or (context.object.active_material if context.object else None)
            if material is None:
                raise ValueError('Choose a material first.')
            if any(material.get(key) for key in material.keys() if key.startswith('blendr_iv_embed_')):
                raise ValueError('Turn off embedded textures before changing the parameter list.')
            description = read_authored_material(material)
            index, target = self.index, self.index + self.direction
            if index >= description['parameter_count'] or target < 0 or target >= description['parameter_count'] or not self.direction:
                raise ValueError('The shader parameter cannot be moved there.')
            types = description['parameter_types']
            types[index], types[target] = types[target], types[index]
            for name in ('parameter_values', 'texture_references', 'unbound_texture_parameters'):
                for item in description.get(name, []):
                    if item['parameter_index'] == index:
                        item['parameter_index'] = target
                    elif item['parameter_index'] == target:
                        item['parameter_index'] = index
            for key in list(material.keys()):
                if key.startswith(('blendr_iv_hash_', 'blendr_iv_value_')):
                    del material[key]
            prepare_values(material, description)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


#######################################################
class MATERIAL_OT_blendr_odr_flags(Operator):
    bl_idname = 'material.blendr_odr_flags'
    bl_label = 'Edit WDR Shader Flags'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            material = getattr(context, 'material', None) or (context.object.active_material if context.object else None)
            if material is None:
                raise ValueError('Choose a material first.')
            from .openformat_wdr_material import openformat_shader
            description = openformat_shader(material)[0]
            value = description['shader_flags']
            material['blendr_wdr_shader_flags'] = value - 0x100000000 if value >= 0x80000000 else value
        except (KeyError, ValueError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


#######################################################
class MATERIAL_OT_blendr_apply_iv_layout(Operator):
    bl_idname = 'material.blendr_apply_iv_layout'
    bl_label = 'Apply UV and Tangent Settings'
    bl_description = 'Use these UV and tangent settings for the IV shader'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        material = getattr(context, 'material', None) or (context.object.active_material if context.object else None)
        if material is None or 'blendr_iv_material_settings' not in material:
            self.report({'ERROR'}, 'Choose a material with IV shader settings.')
            return {'CANCELLED'}
        count = int(material.get('blendr_iv_uv_count', 0))
        if not 1 <= count <= 8:
            self.report({'ERROR'}, 'Choose between one and eight UV maps.')
            return {'CANCELLED'}
        material['blendr_iv_layout_confirmed'] = True
        return {'FINISHED'}


#######################################################
class MATERIAL_MT_blendr_add_iv_parameter(Menu):
    bl_label = 'Add Parameter'
    bl_idname = 'MATERIAL_MT_blendr_add_iv_parameter'

    def draw(self, context):
        for kind, label in (('0', 'Texture'), ('1', 'Vector'), ('4', 'Matrix'),
                            ('6', '6 Vectors'), ('14', '14 Vectors'),
                            ('15', '15 Vectors'), ('16', '16 Vectors')):
            operator = self.layout.operator(MATERIAL_OT_blendr_add_iv_parameter.bl_idname, text=label)
            operator.kind = kind


#######################################################
class MATERIAL_PT_blendr_iv_shader(Panel):
    bl_label = 'BlenDR'
    bl_idname = 'MATERIAL_PT_blendr_iv_shader'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'material'

    @classmethod
    def poll(cls, context):
        return context.material is not None

    def draw(self, context):
        material = context.material
        layout = self.layout
        settings = material.blendr_wdr_drawable
        layout.label(text='GTA IV Shader')
        if material.get('openiv_shader_line'):
            if 'blendr_wdr_shader_flags' in material:
                layout.prop(material, '["blendr_wdr_shader_flags"]', text='WDR Shader Flags')
            else:
                layout.operator(MATERIAL_OT_blendr_odr_flags.bl_idname)
        layout.prop_search(settings, 'source_material', bpy.data, 'materials', text='Source Material')
        layout.operator(MATERIAL_OT_blendr_copy_iv_shader.bl_idname)
        layout.prop(settings, 'shader_category', text='Category')
        layout.prop(settings, 'shaders_' + settings.shader_category, text='Shader')
        layout.operator(MATERIAL_OT_blendr_new_iv_shader.bl_idname)
        if 'blendr_iv_material_settings' not in material:
            return
        try:
            description = json.loads(material['blendr_iv_material_settings'])
        except (ValueError, TypeError):
            layout.label(text='Check the IV material settings', icon='ERROR')
            return
        for field, label in (('shader_name', 'Shader Name'), ('shader_path', 'Shader File'), ('shader_index', 'Shader Index'), ('shader_hash', 'Shader Hash'), ('shader_flags', 'Shader Flags'), ('draw_bucket', 'Draw Bucket')):
            layout.prop(material, '["blendr_iv_{}"]'.format(field), text=label)
        layout.prop(material, '["blendr_iv_uv_count"]', text='UV Maps')
        layout.prop(material, '["blendr_iv_has_tangent"]', text='Use Tangents')
        if not material.get('blendr_iv_layout_confirmed', False):
            layout.label(text='Choose the UV and tangent settings', icon='ERROR')
            layout.operator(MATERIAL_OT_blendr_apply_iv_layout.bl_idname)
        layout.menu(MATERIAL_MT_blendr_add_iv_parameter.bl_idname, text='Add Parameter', icon='ADD')
        items = description.get('parameter_values', []) + description.get('texture_references', []) + description.get('unbound_texture_parameters', [])
        for item in sorted(items, key=lambda entry: entry['parameter_index']):
            index = item['parameter_index']
            key = 'blendr_iv_value_{}'.format(index)
            row = layout.row(align=True)
            row.prop(material, '["blendr_iv_hash_{}"]'.format(index), text='Parameter Hash')
            operator = row.operator(MATERIAL_OT_blendr_move_iv_parameter.bl_idname, text='', icon='TRIA_UP')
            operator.index, operator.direction = index, -1
            operator = row.operator(MATERIAL_OT_blendr_move_iv_parameter.bl_idname, text='', icon='TRIA_DOWN')
            operator.index, operator.direction = index, 1
            operator = row.operator(MATERIAL_OT_blendr_remove_iv_parameter.bl_idname, text='', icon='X')
            operator.index = index
            if key in material:
                label = 'Texture' if description['parameter_types'][index] == 0 else 'Value'
                layout.prop(material, '["{}"]'.format(key), text='{} {:08X}'.format(label, item['parameter_hash']))
                if description['parameter_types'][index] == 0:
                    embed_key = 'blendr_iv_embed_{}'.format(index)
                    image_key = 'blendr_iv_image_{}'.format(index)
                    layout.prop(material, '["{}"]'.format(embed_key), text='Embed Texture')
                    if material.get(embed_key):
                        layout.prop_search(material, '["{}"]'.format(image_key), bpy.data, 'images', text='Image')
            elif description['parameter_types'][index] != 0:
                layout.label(text='Value {:08X} retained'.format(item['parameter_hash']))


classes = (MATERIAL_OT_blendr_copy_iv_shader, MATERIAL_OT_blendr_new_iv_shader, MATERIAL_OT_blendr_add_iv_parameter, MATERIAL_OT_blendr_remove_iv_parameter, MATERIAL_OT_blendr_move_iv_parameter, MATERIAL_OT_blendr_odr_flags, MATERIAL_OT_blendr_apply_iv_layout, MATERIAL_MT_blendr_add_iv_parameter, MATERIAL_PT_blendr_iv_shader)


#######################################################
def register():
    for cls in classes:
        bpy.utils.register_class(cls)


#######################################################
def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
