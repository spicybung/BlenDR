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
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper

from ...RELib.IV.imports import read_model_file
from .scene import LOD_ITEMS, import_drawables


#######################################################
class IMPORT_OT_wdd_importer(Operator, ImportHelper):
    """Import the drawables in an IV drawable dictionary"""
    bl_idname = "import_scene.wdd"
    bl_label = "Import RAGE IV Drawable Dictionary"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".wdd"

    filter_glob: StringProperty(default="*.wdd", options={'HIDDEN'})
    lod: EnumProperty(name="Detail Level", items=LOD_ITEMS, default='0')
    flip_v: BoolProperty(name="Flip UV V", default=False)

    def draw(self, context):
        self.layout.prop(self, 'lod')
        self.layout.prop(self, 'flip_v')

    def execute(self, context):
        try:
            drawables = read_model_file(self.filepath, lod=int(self.lod))
            result = import_drawables(context, drawables, title=os.path.basename(self.filepath), flip_v=self.flip_v)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if result.get('skeleton_warnings'):
            self.report({'WARNING'}, 'Geometry imported, but a skeleton was not reconstructed: ' + result['skeleton_warnings'][0])
        else:
            self.report({'INFO'}, f"Imported {result['model_count']} drawables ({result['geometry_count']} geometries)")
        return {'FINISHED'}


#######################################################
def register():
    bpy.utils.register_class(IMPORT_OT_wdd_importer)


#######################################################
def unregister():
    bpy.utils.unregister_class(IMPORT_OT_wdd_importer)
