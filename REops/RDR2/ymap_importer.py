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

import os

import bpy
from bpy.props import BoolProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper
from mathutils import Quaternion

from ...RELib.RDR2.ymap_xml import read_ymap_xml


#######################################################
# Find imported drawables by their original names.
#######################################################
def find_drawables():
    drawables = {}
    for collection in bpy.data.collections:
        if collection.get('blendr_game') != 'RDR2':
            continue
        name = str(collection.get('blendr_rdr2_drawable_name', '')).strip()
        if name:
            drawables.setdefault(name.casefold(), []).append(collection)
    return drawables


#######################################################
def import_map(context, document, link_models=True, invert_rotations=False):
    drawables = find_drawables() if link_models else {}
    collection = bpy.data.collections.new(os.path.basename(document['source_path']))
    collection['blendr_game'] = 'RDR2'
    collection['blendr_rdr2_map_source'] = document['source_path']
    for name, value in document['fields'].items():
        collection['blendr_rdr2_map_' + name] = value
    context.scene.collection.children.link(collection)
    created = []
    missing = 0
    ambiguous = 0
    try:
        for entity in document['entities']:
            name = entity['name']
            obj = bpy.data.objects.new(name, None)
            created.append(obj)
            collection.objects.link(obj)
            obj.location = entity['position']
            x, y, z, w = entity['rotation']
            obj.rotation_mode = 'QUATERNION'
            rotation = Quaternion((w, x, y, z))
            rotation.normalize()
            obj.rotation_quaternion = rotation.inverted() if invert_rotations else rotation
            obj.scale = entity['scale']
            obj['blendr_game'] = 'RDR2'
            obj['blendr_rdr2_archetype'] = name
            obj['blendr_rdr2_entity_type'] = entity['kind']
            obj['blendr_rdr2_entity_index'] = entity['index']
            for key, value in entity['fields'].items():
                obj['blendr_rdr2_' + key] = value
            choices = drawables.get(name.casefold(), [])
            if len(choices) == 1:
                obj.instance_type = 'COLLECTION'
                obj.instance_collection = choices[0]
                obj['blendr_rdr2_model_status'] = 'Linked'
            else:
                obj.empty_display_type = 'PLAIN_AXES'
                obj.empty_display_size = 0.5
                if not link_models:
                    obj['blendr_rdr2_model_status'] = 'Not linked'
                elif len(choices) > 1:
                    obj['blendr_rdr2_model_status'] = 'Ambiguous'
                    ambiguous += 1
                else:
                    obj['blendr_rdr2_model_status'] = 'Missing'
                    missing += 1
        context.view_layer.update()
    except Exception:
        for obj in created:
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.collections.remove(collection)
        raise
    return {'collection': collection, 'objects': created, 'missing': missing, 'ambiguous': ambiguous}


#######################################################
class IMPORT_OT_rdr2_ymap_xml(Operator, ImportHelper):
    """Import map placements from RDR2 CMapData XML"""
    bl_idname = 'import_scene.blendr_rdr2_ymap_xml'
    bl_label = 'Import RDR2 Map XML'
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.xml'

    filter_glob: StringProperty(default='*.xml;*.ymap', options={'HIDDEN'})
    link_models: BoolProperty(name='Link Imported Models', default=True,
                              description='Use imported RDR2 drawable collections with matching names')
    invert_rotations: BoolProperty(name='Invert Rotations', default=False,
                                   description='Invert map rotations when required by the XML source')

    def execute(self, context):
        try:
            document = read_ymap_xml(self.filepath)
            result = import_map(context, document, self.link_models, self.invert_rotations)
        except (ValueError, OSError, RuntimeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        count = len(result['objects'])
        missing = result['missing']
        ambiguous = result['ambiguous']
        skipped = len(document['skipped']) + len(document['other_sections'])
        skipped += sum(len(item['other_fields']) for item in document['entities'])
        if missing or ambiguous or skipped:
            self.report({'WARNING'}, 'Imported {} placements; {} missing models, {} ambiguous names, {} unsupported entries'.format(
                count, missing, ambiguous, skipped))
        else:
            self.report({'INFO'}, 'Imported {} placements'.format(count))
        return {'FINISHED'}


classes = (IMPORT_OT_rdr2_ymap_xml,)


#######################################################
def register():
    for cls in classes:
        bpy.utils.register_class(cls)


#######################################################
def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
